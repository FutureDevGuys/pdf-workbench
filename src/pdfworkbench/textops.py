"""Text extraction from PDFs (digitally-born text only; scans need OCR)."""
from __future__ import annotations

from pathlib import Path
from typing import List, Optional, Tuple

from .pagespec import parse_page_spec
from .pdfio import get_pdf_reader


def extract_text(input_pdf: Path, spec: str = "all",
                 password: Optional[str] = None) -> List[Tuple[int, str]]:
    """Return [(page_number, text), ...] for the selected pages."""
    reader = get_pdf_reader(input_pdf, ask_password=True, password=password)
    pages = parse_page_spec(spec, len(reader.pages))
    results: List[Tuple[int, str]] = []
    for p in pages:
        try:
            text = reader.pages[p - 1].extract_text() or ""
        except Exception:
            text = ""
        results.append((p, text))
    return results


def format_text(pages: List[Tuple[int, str]], headers: bool = True) -> str:
    if headers:
        blocks = [f"----- Page {n} -----\n{text}".rstrip() for n, text in pages]
        return "\n\n".join(blocks) + "\n"
    return "\f".join(text for _n, text in pages)


def write_text(pages: List[Tuple[int, str]], output: Path, headers: bool = True) -> Path:
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(format_text(pages, headers), encoding="utf-8")
    return output
