"""Cover sheet generation: a clean labeled-fields title page for any
packet (invoice bundles, case files, project submissions...)."""
from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import List, Sequence, Tuple

from reportlab.pdfgen import canvas as rl_canvas

from . import TOOL_NAME
from .utils import PAGE_SIZES, safe_pdf

DEFAULT_TITLE = "Document Cover Sheet"
DEFAULT_FOOTER = f"Generated locally by {TOOL_NAME}. Verify the final document before sharing."


def wrap_text(text: str, max_chars: int = 80) -> List[str]:
    words = str(text or "").replace("\n", " ").strip().split()
    lines: List[str] = []
    current = ""
    for word in words:
        if not current:
            current = word
        elif len(current) + 1 + len(word) <= max_chars:
            current += " " + word
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines


# Table-of-contents layout constants. toc_page_count() must agree exactly
# with create_toc_pdf(), because combine computes final page numbers from
# the predicted TOC length before the TOC is rendered.
TOC_LINES_FIRST_PAGE = 34
TOC_LINES_PER_PAGE = 42


def toc_page_count(n_entries: int) -> int:
    if n_entries <= TOC_LINES_FIRST_PAGE:
        return 1
    remaining = n_entries - TOC_LINES_FIRST_PAGE
    return 1 + (remaining + TOC_LINES_PER_PAGE - 1) // TOC_LINES_PER_PAGE


def create_toc_pdf(output: Path, entries: Sequence[Tuple[str, int]],
                   title: str = "Contents", page_size: str = "letter",
                   overwrite: bool = True) -> Path:
    """A table-of-contents PDF: one dotted-leader line per (label, page).

    Page numbers in ``entries`` should already refer to the *final*
    combined document (use toc_page_count() to compute the offset)."""
    output = safe_pdf(output, overwrite)
    page_w, page_h = PAGE_SIZES.get(page_size.lower(), PAGE_SIZES["letter"])
    c = rl_canvas.Canvas(str(output), pagesize=(page_w, page_h))
    margin = 54
    line_height = 16

    def start_page(first: bool) -> float:
        y = page_h - margin
        if first:
            c.setFont("Helvetica-Bold", 18)
            c.drawString(margin, y, title)
            y -= 40
        else:
            y -= 10
        c.setFont("Helvetica", 10)
        return y

    y = start_page(first=True)
    capacity = TOC_LINES_FIRST_PAGE
    written_on_page = 0
    for label, page in entries:
        if written_on_page >= capacity:
            c.showPage()
            y = start_page(first=False)
            capacity = TOC_LINES_PER_PAGE
            written_on_page = 0
        shown = str(label)[:70]
        page_label = str(page)
        c.drawString(margin, y, shown)
        c.drawRightString(page_w - margin, y, page_label)
        dots_start = margin + c.stringWidth(shown, "Helvetica", 10) + 6
        dots_end = page_w - margin - c.stringWidth(page_label, "Helvetica", 10) - 6
        if dots_end > dots_start:
            c.setDash(1, 3)
            c.line(dots_start, y + 2, dots_end, y + 2)
            c.setDash()
        y -= line_height
        written_on_page += 1
    c.save()
    return output


def create_cover_sheet(output: Path, title: str = DEFAULT_TITLE,
                       fields: Sequence[Tuple[str, str]] = (),
                       footer: str = DEFAULT_FOOTER, page_size: str = "letter",
                       overwrite: bool = False) -> Path:
    """Create a one-page (or more, if fields overflow) cover sheet PDF.

    ``fields`` is an ordered list of (label, value) pairs, so callers
    decide their own vocabulary - vendor/invoice, case/exhibit,
    project/revision, anything.
    """
    output = safe_pdf(output, overwrite)
    page_w, page_h = PAGE_SIZES.get(page_size.lower(), PAGE_SIZES["letter"])
    c = rl_canvas.Canvas(str(output), pagesize=(page_w, page_h))
    margin = 54
    y = page_h - margin
    c.setFont("Helvetica-Bold", 18)
    c.drawString(margin, y, title or DEFAULT_TITLE)
    y -= 28
    c.setFont("Helvetica", 9)
    c.drawString(margin, y, "Created: " + dt.datetime.now().strftime("%Y-%m-%d %I:%M %p"))
    y -= 24
    c.line(margin, y, page_w - margin, y)
    y -= 30
    label_col = 130
    for label, value in fields:
        c.setFont("Helvetica-Bold", 10)
        c.drawString(margin, y, f"{label}:")
        c.setFont("Helvetica", 10)
        for line in wrap_text(value) or [""]:
            c.drawString(margin + label_col, y, line)
            y -= 16
        y -= 8
        if y < margin + 80:
            c.showPage()
            y = page_h - margin
    if footer:
        c.setFont("Helvetica", 8)
        c.drawString(margin, margin, footer)
    c.save()
    return output
