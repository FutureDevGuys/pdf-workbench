"""Tiny assertions helpers used across test modules."""
from pathlib import Path

from pypdf import PdfReader


def npages(path: Path) -> int:
    return len(PdfReader(str(path)).pages)


def page_text(path: Path, index: int) -> str:
    return PdfReader(str(path)).pages[index].extract_text() or ""


def all_text(path: Path) -> str:
    reader = PdfReader(str(path))
    return "\n".join(p.extract_text() or "" for p in reader.pages)


def page_size(path: Path, index: int):
    box = PdfReader(str(path)).pages[index].mediabox
    return float(box.width), float(box.height)
