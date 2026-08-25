"""OCR integration: make scanned PDFs searchable.

PDF Workbench does not implement OCR itself - it drives the excellent
``ocrmypdf`` tool when it is installed, and explains how to get it when
it is not. This keeps the core dependency-light while still covering
the most-requested "Acrobat can do this" feature."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from .errors import WorkbenchError

INSTALL_HINT = (
    "OCR needs the ocrmypdf tool, which is not installed.\n"
    "Install it with one of:\n"
    "    pip install ocrmypdf      (also needs the tesseract binary)\n"
    "    sudo pacman -S ocrmypdf | sudo apt install ocrmypdf | brew install ocrmypdf")


def ocrmypdf_available() -> bool:
    return shutil.which("ocrmypdf") is not None


def ocr_pdf(input_pdf: Path, output: Path, language: str = "eng",
            force: bool = False) -> Path:
    """Add a searchable text layer to a scanned PDF.

    By default pages that already contain text are skipped; ``force``
    rasterizes and re-OCRs everything."""
    exe = shutil.which("ocrmypdf")
    if not exe:
        raise WorkbenchError(INSTALL_HINT)
    input_pdf = Path(input_pdf)
    if not input_pdf.exists():
        raise WorkbenchError(f"PDF not found: {input_pdf}")
    output.parent.mkdir(parents=True, exist_ok=True)
    cmd = [exe, "--language", language,
           "--force-ocr" if force else "--skip-text",
           str(input_pdf), str(output)]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=3600)
    except subprocess.TimeoutExpired as exc:
        raise WorkbenchError("ocrmypdf timed out after an hour.") from exc
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout or "").strip()[-800:]
        raise WorkbenchError(f"ocrmypdf failed (exit {proc.returncode}):\n{tail}")
    return output
