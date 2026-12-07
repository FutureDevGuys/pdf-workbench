"""Shared helpers: paths, sorting, discovery, small parsers."""
from __future__ import annotations

import os
import re
import subprocess
import sys
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Dict, Iterator, List, Tuple

from .errors import WorkbenchError

PDF_EXTS = {".pdf"}
IMAGE_EXTS = {".jpg", ".jpeg", ".jfif", ".png", ".webp", ".bmp", ".tif", ".tiff", ".gif"}
SUPPORTED_EXTS = PDF_EXTS | IMAGE_EXTS

# Page sizes in PDF points (1 pt = 1/72 inch), portrait orientation.
PAGE_SIZES: Dict[str, Tuple[float, float]] = {
    "letter": (612.0, 792.0),
    "legal": (612.0, 1008.0),
    "tabloid": (792.0, 1224.0),
    "a3": (841.89, 1190.55),
    "a4": (595.276, 841.89),
    "a5": (419.528, 595.276),
}

# Output-file stem suffixes this tool generates; used to keep fresh runs
# from re-combining yesterday's outputs.
GENERATED_SUFFIXES = (
    "_combined", "_merged", "_built", "_reordered", "_deleted_pages",
    "_rotated", "_optimized", "_watermarked", "_numbered", "_stamped",
    "_encrypted", "_decrypted", "_cropped", "_scaled", "_nup",
    "_interleaved", "_inserted", "_flattened", "_filled", "_with_meta",
    "_bookmarked", "_attached", "_repaired", "_no_blanks", "_searchable",
)

# Shared by the output-name generator and the PDF discovery filter.
_OUTPUT_COPY_NUMBERS = range(2, 10_000)


def clean_path_text(value: str) -> str:
    """Strip whitespace and surrounding quotes from a pasted path."""
    return value.strip().strip('"').strip("'").strip()


def natural_sort_key(path: Path):
    """Sort so 002_x comes before 010_y (numeric runs compare as numbers)."""
    parts = re.split(r"(\d+)", path.name.casefold())
    return [(0, int(p), len(p), p) if p.isdigit() else (1, p, 0, "") for p in parts]


def is_supported_file(path: Path) -> bool:
    return path.is_file() and not path.name.startswith("~$") and path.suffix.lower() in SUPPORTED_EXTS


def looks_like_generated_output(path: Path) -> bool:
    stem = path.stem.casefold()
    if path.suffix.lower() in PDF_EXTS:
        base, _, copy_suffix = stem.rpartition("_")
        if len(copy_suffix) <= len(str(_OUTPUT_COPY_NUMBERS[-1])) and copy_suffix.isdecimal():
            number = int(copy_suffix)
            if number in _OUTPUT_COPY_NUMBERS and copy_suffix == str(number):
                stem = base
    if stem.endswith(GENERATED_SUFFIXES):
        return True
    if re.search(r"_part\d{2,}$", stem):
        return True
    return path.with_name(f"{path.stem}_audit.csv").exists()


def discover_supported_files(folder: Path, recursive: bool = False,
                             include_generated: bool = False) -> List[Path]:
    if not folder.exists() or not folder.is_dir():
        raise WorkbenchError(f"Folder not found: {folder}")
    it = folder.rglob("*") if recursive else folder.iterdir()
    files = [p for p in it if is_supported_file(p)]
    if not include_generated:
        files = [p for p in files if not looks_like_generated_output(p)]
    return sorted(files, key=natural_sort_key)


def numbered_output_paths(path: Path) -> Iterator[Path]:
    """Yield the normal output name, then its _2, _3, ... alternatives."""
    yield path
    for i in _OUTPUT_COPY_NUMBERS:
        yield path.with_name(f"{path.stem}_{i}{path.suffix}")


def safe_path(path: Path, suffix: str, overwrite: bool = False) -> Path:
    """Return path with the right suffix; auto-number instead of clobbering."""
    if path.suffix.lower() != suffix:
        path = path.with_suffix(suffix)
    path.parent.mkdir(parents=True, exist_ok=True)
    if overwrite:
        return path
    for candidate in numbered_output_paths(path):
        if not candidate.exists():
            return candidate
    raise WorkbenchError(f"Could not find an unused output name for {path}")


def safe_pdf(path: Path, overwrite: bool = False) -> Path:
    return safe_path(path, ".pdf", overwrite)


def safe_csv(path: Path, overwrite: bool = False) -> Path:
    return safe_path(path, ".csv", overwrite)


def rel_or_abs(path: Path, base: Path) -> str:
    try:
        return str(path.resolve().relative_to(base.resolve()))
    except Exception:
        return str(path.resolve())


def open_default(path: Path) -> None:
    """Open a file with the OS default application."""
    path = path.resolve()
    if not path.exists():
        raise WorkbenchError(f"Cannot open missing file: {path}")
    if sys.platform.startswith("win"):
        os.startfile(str(path))  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(path)])
    else:
        subprocess.Popen(["xdg-open", str(path)])


def parse_whole_number(text: str) -> int:
    """Read an exact integer, including decimal spreadsheet forms like '2.0'."""
    text = text.strip()
    try:
        # Check existing numeric syntax only: Decimal accepts malformed
        # underscore placement. Its exact value is used for all decisions.
        float(text)
        number = Decimal(text)
    except (InvalidOperation, ValueError) as exc:
        raise ValueError("must be a finite whole number") from exc
    if not number.is_finite() or number != number.to_integral_value():
        raise ValueError("must be a finite whole number")
    # Keep the useful magnitude of the previous float-based parser without
    # expanding huge exponents into unbounded integers.
    if number and number.adjusted() > 308:
        raise ValueError("is too large")
    return int(number)


def normalize_rotation(value) -> int:
    try:
        deg = int(float(str(value).strip())) % 360
    except Exception as exc:
        raise WorkbenchError(f"Rotation must be 0, 90, 180, or 270. Got: {value}") from exc
    if deg not in {0, 90, 180, 270}:
        raise WorkbenchError(f"Rotation must be 0, 90, 180, or 270. Got: {value}")
    return deg


def is_yes_value(value) -> bool:
    """Excel-friendly truthiness: empty/no/false/0/skip/x all mean 'no'."""
    return str(value).strip().lower() not in {"", "no", "n", "false", "0", "skip", "exclude", "x"}


def parse_kv_pairs(pairs, what: str = "value") -> Dict[str, str]:
    """Parse repeated KEY=VALUE arguments into a dict."""
    out: Dict[str, str] = {}
    for raw in pairs or []:
        if "=" not in raw:
            raise WorkbenchError(f"Expected NAME=VALUE for {what}, got: {raw}")
        key, _, val = raw.partition("=")
        if not key.strip():
            raise WorkbenchError(f"Empty name in {what}: {raw}")
        out[key.strip()] = val
    return out


def human_size(num_bytes: int) -> str:
    size = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.1f} {unit}" if unit != "B" else f"{int(size)} B"
        size /= 1024
    return f"{size:.1f} GB"


def resolve_page_size(name: str) -> Tuple[float, float]:
    key = name.strip().lower()
    if key not in PAGE_SIZES:
        raise WorkbenchError(
            f"Unknown page size '{name}'. Choose from: " + ", ".join(sorted(PAGE_SIZES)))
    return PAGE_SIZES[key]


def parse_margins(text: str) -> Tuple[float, float, float, float]:
    """Parse crop margins in inches: '0.5' or 'top,right,bottom,left'."""
    parts = [p.strip() for p in str(text).split(",") if p.strip()]
    try:
        vals = [float(p) for p in parts]
    except ValueError as exc:
        raise WorkbenchError(f"Margins must be numbers (inches): {text}") from exc
    if len(vals) == 1:
        vals = vals * 4
    if len(vals) != 4:
        raise WorkbenchError("Margins need 1 value or 4 (top,right,bottom,left).")
    if any(v < 0 for v in vals):
        raise WorkbenchError("Margins cannot be negative.")
    return tuple(v * 72.0 for v in vals)  # type: ignore[return-value]
