"""Embedded file attachments: list, extract, add."""
from __future__ import annotations

from pathlib import Path
from typing import List, Optional, Tuple

from .errors import WorkbenchError
from .pdfio import clone_writer, get_pdf_reader, write_pdf
from .utils import safe_path


def list_attachments(path: Path, password: Optional[str] = None) -> List[Tuple[str, int]]:
    """Return [(name, total_bytes), ...] for each embedded file."""
    reader = get_pdf_reader(path, ask_password=True, password=password)
    result: List[Tuple[str, int]] = []
    try:
        attachments = reader.attachments
    except Exception:
        return result
    for name in attachments:
        try:
            blobs = attachments[name]
            size = sum(len(b) for b in blobs)
        except Exception:
            size = 0
        result.append((str(name), size))
    return result


def extract_attachments(path: Path, output_folder: Path,
                        password: Optional[str] = None) -> List[Path]:
    reader = get_pdf_reader(path, ask_password=True, password=password)
    try:
        attachments = reader.attachments
        names = list(attachments)
    except Exception:
        attachments, names = {}, []
    if not names:
        raise WorkbenchError(f"No attachments found in {path}")
    output_folder.mkdir(parents=True, exist_ok=True)
    outputs: List[Path] = []
    for name in names:
        blobs = attachments[name]
        for i, blob in enumerate(blobs):
            base = Path(str(name)).name or "attachment"
            target = output_folder / (base if i == 0 else f"{i}_{base}")
            target = safe_path(target, target.suffix or ".bin")
            target.write_bytes(blob)
            outputs.append(target)
    return outputs


def add_attachments(input_pdf: Path, output: Path, files: List[Path],
                    password: Optional[str] = None) -> Path:
    """Embed files inside a PDF (travels with the document)."""
    missing = [str(f) for f in files if not Path(f).exists()]
    if missing:
        raise WorkbenchError("Attachment file(s) not found: " + ", ".join(missing))
    if not files:
        raise WorkbenchError("No attachment files given.")
    reader = get_pdf_reader(input_pdf, ask_password=True, password=password)
    writer = clone_writer(reader)
    for f in files:
        writer.add_attachment(Path(f).name, Path(f).read_bytes())
    return write_pdf(writer, output)
