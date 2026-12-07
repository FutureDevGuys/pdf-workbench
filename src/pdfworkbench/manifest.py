"""The manifest workflow: a page-level CSV you edit in any spreadsheet
app (reorder rows, set include=no, set rotation), then build into a PDF.

This is the power feature for assembling packets from many sources
without a GUI: Excel becomes the page organizer.
"""
from __future__ import annotations

import csv
import os
import stat
import tempfile
from contextlib import suppress
from pathlib import Path
from typing import BinaryIO, Dict, List, Optional, Sequence, Tuple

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
    numbered_output_paths,
    parse_whole_number,
    rel_or_abs,
    safe_csv,
)

MANIFEST_FIELDS = ["order", "include", "source_file", "source_type",
                   "source_page", "rotation", "note"]
DEFAULT_MANIFEST_NAME = "pdf_manifest.csv"


def create_manifest(folder: Path, manifest_csv: Path, recursive: bool = False,
                    include_generated: bool = False, overwrite: bool = False) -> Path:
    """Generate the next CSV without changing any manifest until all rows are written."""
    files = discover_supported_files(folder, recursive, include_generated)
    if not files:
        raise WorkbenchError(f"No supported files found in {folder}")
    # Normalize the requested name without picking a numbered path yet.
    requested = safe_csv(manifest_csv, overwrite=True)
    target = requested.resolve() if overwrite else requested
    with tempfile.TemporaryDirectory(prefix=".pdfworkbench-", dir=target.parent) as scratch:
        staged = Path(scratch) / "manifest.csv"
        _write_manifest_rows(staged, requested.parent, files)
        if not overwrite:
            return _publish_numbered_manifest(staged, requested)
        _replace_manifest(staged, target)
    return requested


def _write_manifest_rows(staged: Path, manifest_folder: Path, files: Sequence[Path]) -> None:
    pw_cache: Dict[str, str] = {}
    order = 1
    with staged.open("w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.DictWriter(fh, fieldnames=MANIFEST_FIELDS)
        writer.writeheader()
        for path in files:
            stype = "pdf" if path.suffix.lower() in PDF_EXTS else "image"
            rel = rel_or_abs(path, manifest_folder)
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


def _publish_numbered_manifest(staged: Path, requested: Path) -> Path:
    for candidate in numbered_output_paths(requested):
        try:
            stream = candidate.open("xb")
        except FileExistsError:
            continue
        except PermissionError:
            # Windows can report an occupied directory as permission denied.
            try:
                candidate.lstat()
            except OSError:
                pass
            else:
                continue
            raise
        _replace_reserved_manifest(staged, candidate, stream)
        return candidate
    raise WorkbenchError(f"Could not find an unused output name for {requested}")


def _replace_reserved_manifest(staged: Path, target: Path, stream: BinaryIO) -> None:
    owned = None
    try:
        with stream:
            owned = os.fstat(stream.fileno())
        if not os.path.samestat(owned, target.lstat()):
            raise WorkbenchError(f"Output was replaced during manifest export: {target}")
        staged.replace(target)
    except BaseException:
        with suppress(OSError):
            if owned is not None and os.path.samestat(owned, target.lstat()):
                target.unlink()
        raise


def _replace_manifest(staged: Path, target: Path) -> None:
    try:
        previous = target.lstat()
    except FileNotFoundError:
        # The name was free when checked; only publish if we can reserve it.
        try:
            stream = target.open("xb")
        except FileExistsError as exc:
            raise WorkbenchError(f"Output appeared during manifest export: {target}") from exc
        _replace_reserved_manifest(staged, target, stream)
        return

    if not stat.S_ISREG(previous.st_mode) or previous.st_nlink != 1:
        raise WorkbenchError(f"Cannot atomically replace {target}: choose a regular file "
                             "without additional hard links, or a new output name.")
    # Do not grant overwrite just because the containing directory is writable.
    os.close(os.open(target, os.O_WRONLY))
    if os.name == "posix":
        created = staged.stat()
        if (created.st_uid, created.st_gid) != (previous.st_uid, previous.st_gid):
            raise WorkbenchError("Cannot preserve output ownership; choose a new output name.")
        if hasattr(os, "listxattr") and any(
            "system.posix_acl_access" in os.listxattr(path) for path in (target, staged)
        ):
            raise WorkbenchError("Cannot preserve a custom access ACL; choose a new output name.")
    staged.chmod(previous.st_mode & 0o777)
    if not os.path.samestat(previous, target.lstat()):
        raise WorkbenchError(f"Output was replaced during manifest export: {target}")
    staged.replace(target)


def _indexed_manifest_rows(
    manifest_csv: Path, sort_by_order: bool
) -> List[Tuple[int, dict]]:
    if not manifest_csv.exists():
        raise WorkbenchError(f"Manifest not found: {manifest_csv}")
    with manifest_csv.open("r", newline="", encoding="utf-8-sig") as fh:
        reader = csv.DictReader(fh)
        # Diagnostics use the raw CSV line before filtering or sorting:
        # for a quoted multiline field this is the record's ending line.
        rows = [(reader.line_num, row) for row in reader]
        fields = reader.fieldnames or []
    if not rows:
        raise WorkbenchError("Manifest is empty.")
    required = {"include", "source_file", "source_type", "source_page", "rotation"}
    missing = required - set(fields)
    if missing:
        raise WorkbenchError("Manifest missing required column(s): " + ", ".join(sorted(missing)))
    included = [(index, row) for index, row in rows if is_yes_value(row.get("include"))]
    if sort_by_order:
        def key(pair):
            index, row = pair
            try:
                return (float(str(row.get("order", "")).strip()), index)
            except (TypeError, ValueError):
                return (float("inf"), index)
        included.sort(key=key)
    return included


def load_manifest_rows(manifest_csv: Path, sort_by_order: bool = False) -> List[dict]:
    return [row for _, row in _indexed_manifest_rows(manifest_csv, sort_by_order)]


def resolve_manifest_source(source_file: str, manifest_csv: Path) -> Path:
    path = Path(clean_path_text(source_file))
    if not path.is_absolute():
        path = manifest_csv.parent / path
    return path.expanduser().resolve()


def _manifest_cell(row: dict, index: int, column: str) -> str:
    value = row.get(column)
    if value is None:
        raise WorkbenchError(f"Manifest row {index}: {column} is missing.")
    return value


def _whole_manifest_cell(row: dict, index: int, column: str) -> int:
    value = _manifest_cell(row, index, column)
    try:
        return parse_whole_number(value)
    except ValueError as exc:
        raise WorkbenchError(f"Manifest row {index}: {column} {exc}.") from exc


def build_from_manifest(manifest_csv: Path, output: Path,
                        opts: Optional[ImageOptions] = None, sort_by_order: bool = False,
                        audit: bool = True) -> Tuple[Path, Optional[Path]]:
    opts = opts or ImageOptions()
    rows = _indexed_manifest_rows(manifest_csv, sort_by_order)
    if not rows:
        raise WorkbenchError("Manifest has no included rows.")
    writer = PdfWriter()
    audit_rows: List[AuditRow] = []
    pw_cache: Dict[str, str] = {}
    reader_cache: Dict[str, PdfReader] = {}
    out_page = 0
    for idx, row in rows:
        _manifest_cell(row, idx, "include")
        source_file = _manifest_cell(row, idx, "source_file")
        if not clean_path_text(source_file):
            raise WorkbenchError(f"Manifest row {idx}: source_file is missing.")
        src = resolve_manifest_source(source_file, manifest_csv)
        if not src.exists():
            raise WorkbenchError(f"Manifest row {idx}: source not found: {src}")
        src_page = _whole_manifest_cell(row, idx, "source_page")
        if src_page < 1:
            raise WorkbenchError(f"Manifest row {idx}: source_page must be a positive whole number.")
        angle = _whole_manifest_cell(row, idx, "rotation")
        try:
            # Reduce while still exact, before calling the general rotation parser.
            rotation = normalize_rotation(angle % 360)
        except WorkbenchError as exc:
            raise WorkbenchError(
                f"Manifest row {idx}: rotation must be a multiple of 90 degrees."
            ) from exc
        stype = _manifest_cell(row, idx, "source_type").strip().lower()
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
                                   rotation, row.get("note") or ""))
    write_pdf(writer, output)
    audit_path = write_audit_csv(output, audit_rows, "build-from-manifest") if audit else None
    return output, audit_path
