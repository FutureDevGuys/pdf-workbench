"""The manifest workflow: a page-level CSV you edit in any spreadsheet
app (reorder rows, set include=no, set rotation), then build into a PDF.

This is the power feature for assembling packets from many sources
without a GUI: Excel becomes the page organizer.
"""
from __future__ import annotations

import csv
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from pypdf import PdfReader, PdfWriter

from .audit import AuditRow, write_audit_csv
from .errors import WorkbenchError
from .imaging import ImageOptions, add_image_pages
from .operations import add_pdf_page
from .pdfio import count_source_pages, get_pdf_reader, write_pdf
from .utils import (
    PDF_EXTS,
    clean_path_text,
    discover_supported_files,
    is_yes_value,
    normalize_rotation,
    rel_or_abs,
    safe_csv,
)

MANIFEST_FIELDS = ["order", "include", "source_file", "source_type",
                   "source_page", "rotation", "note"]
DEFAULT_MANIFEST_NAME = "pdf_manifest.csv"


def create_manifest(folder: Path, manifest_csv: Path, recursive: bool = False,
                    include_generated: bool = False, overwrite: bool = False) -> Path:
    files = discover_supported_files(folder, recursive, include_generated)
    if not files:
        raise WorkbenchError(f"No supported files found in {folder}")
    manifest_csv = safe_csv(manifest_csv, overwrite)
    pw_cache: Dict[str, str] = {}
    order = 1
    with manifest_csv.open("w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.DictWriter(fh, fieldnames=MANIFEST_FIELDS)
        writer.writeheader()
        for path in files:
            stype = "pdf" if path.suffix.lower() in PDF_EXTS else "image"
            rel = rel_or_abs(path, manifest_csv.parent)
            try:
                pages = count_source_pages(path, pw_cache, ask_password=True)
            except WorkbenchError as exc:
                writer.writerow({"order": order, "include": "no", "source_file": rel,
                                 "source_type": stype, "source_page": "", "rotation": 0,
                                 "note": f"ERROR reading source: {exc}"})
                order += 1
                continue
            for page in range(1, pages + 1):
                writer.writerow({"order": order, "include": "yes", "source_file": rel,
                                 "source_type": stype, "source_page": page,
                                 "rotation": 0, "note": ""})
                order += 1
    return manifest_csv


def load_manifest_rows(manifest_csv: Path, sort_by_order: bool = False) -> List[dict]:
    if not manifest_csv.exists():
        raise WorkbenchError(f"Manifest not found: {manifest_csv}")
    with manifest_csv.open("r", newline="", encoding="utf-8-sig") as fh:
        rows = list(csv.DictReader(fh))
    if not rows:
        raise WorkbenchError("Manifest is empty.")
    required = {"include", "source_file", "source_type", "source_page", "rotation"}
    missing = required - set(rows[0].keys())
    if missing:
        raise WorkbenchError("Manifest missing required column(s): " + ", ".join(sorted(missing)))
    rows = [r for r in rows if is_yes_value(r.get("include"))]
    if sort_by_order:
        def key(pair):
            index, row = pair
            try:
                return (float(str(row.get("order", "")).strip()), index)
            except (TypeError, ValueError):
                return (float("inf"), index)
        rows = [row for _, row in sorted(enumerate(rows), key=key)]
    return rows


def resolve_manifest_source(source_file: str, manifest_csv: Path) -> Path:
    path = Path(clean_path_text(source_file))
    if not path.is_absolute():
        path = manifest_csv.parent / path
    return path.expanduser().resolve()


def build_from_manifest(manifest_csv: Path, output: Path,
                        opts: Optional[ImageOptions] = None, sort_by_order: bool = False,
                        audit: bool = True) -> Tuple[Path, Optional[Path]]:
    opts = opts or ImageOptions()
    rows = load_manifest_rows(manifest_csv, sort_by_order)
    if not rows:
        raise WorkbenchError("Manifest has no included rows.")
    writer = PdfWriter()
    audit_rows: List[AuditRow] = []
    pw_cache: Dict[str, str] = {}
    reader_cache: Dict[str, PdfReader] = {}
    out_page = 0
    for idx, row in enumerate(rows, start=1):
        src = resolve_manifest_source(row.get("source_file", ""), manifest_csv)
        if not src.exists():
            raise WorkbenchError(f"Manifest row {idx}: source not found: {src}")
        try:
            src_page = int(float(str(row.get("source_page", "")).strip()))
        except (TypeError, ValueError) as exc:
            raise WorkbenchError(f"Manifest row {idx}: source_page must be a number") from exc
        rotation = normalize_rotation(row.get("rotation", 0))
        stype = str(row.get("source_type", "")).strip().lower()
        if stype not in {"pdf", "image"}:
            stype = "pdf" if src.suffix.lower() in PDF_EXTS else "image"
        if stype == "pdf":
            key = str(src)
            if key not in reader_cache:
                reader_cache[key] = get_pdf_reader(src, pw_cache, True)
            add_pdf_page(writer, reader_cache[key], src_page, rotation)
        else:
            add_image_pages(writer, src, opts, frame_number=src_page, rotation=rotation)
        out_page += 1
        audit_rows.append(AuditRow(out_page, str(src), str(src_page), stype,
                                   rotation, str(row.get("note", ""))))
    write_pdf(writer, output)
    audit_path = write_audit_csv(output, audit_rows, "build-from-manifest") if audit else None
    return output, audit_path
