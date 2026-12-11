"""Text extraction from PDFs (digitally-born text only; scans need OCR)."""
from __future__ import annotations

from pathlib import Path
from typing import List, Optional, Tuple

from .errors import WorkbenchError
from .pagespec import parse_page_spec
from .pdfio import get_pdf_reader


def _extract_page_text(reader, path: Path, page: int) -> str:
    try:
        return reader.pages[page - 1].extract_text() or ""
    except Exception as exc:
        raise WorkbenchError(f"Could not extract text from {path} (page {page}).") from exc


def extract_text(input_pdf: Path, spec: str = "all",
                 password: Optional[str] = None) -> List[Tuple[int, str]]:
    """Return selected page numbers and text; raise WorkbenchError on extraction failure."""
    reader = get_pdf_reader(input_pdf, ask_password=True, password=password)
    pages = parse_page_spec(spec, len(reader.pages))
    return [(p, _extract_page_text(reader, input_pdf, p)) for p in pages]


def format_text(pages: List[Tuple[int, str]], headers: bool = True) -> str:
    if headers:
        blocks = [f"----- Page {n} -----\n{text}".rstrip() for n, text in pages]
        return "\n\n".join(blocks) + "\n"
    return "\f".join(text for _n, text in pages)


def write_text(pages: List[Tuple[int, str]], output: Path, headers: bool = True) -> Path:
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(format_text(pages, headers), encoding="utf-8")
    return output
