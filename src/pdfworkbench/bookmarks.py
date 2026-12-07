"""Bookmarks (PDF outline): list and add from CSV."""
from __future__ import annotations

import csv
from pathlib import Path
from typing import List, Optional, Tuple

from .errors import WorkbenchError
from .pdfio import clone_writer, get_pdf_reader, write_pdf
from .utils import parse_whole_number

# (level, title, 1-based page or None)
BookmarkEntry = Tuple[int, str, Optional[int]]


def list_bookmarks(path: Path, password: Optional[str] = None) -> List[BookmarkEntry]:
    reader = get_pdf_reader(path, ask_password=True, password=password)
    return _list_bookmarks_from_reader(reader)


def _list_bookmarks_from_reader(reader) -> List[BookmarkEntry]:
    """Collect outline entries from an already-open reader."""
    def walk(items, level: int) -> List[BookmarkEntry]:
        found: List[BookmarkEntry] = []
        for item in items or []:
            if isinstance(item, list):
                found.extend(walk(item, level + 1))
                continue
            try:
                page = reader.get_destination_page_number(item) + 1
            except Exception:
                page = None
            found.append((level, str(item.title), page))
        return found

    try:
        outline = reader.outline
    except Exception:
        return []
    return walk(outline, 0)


def read_bookmarks_csv(csv_path: Path) -> List[BookmarkEntry]:
    """CSV columns: title, whole-number page, and optional whole-number level (0 = top)."""
    if not csv_path.exists():
        raise WorkbenchError(f"Bookmark CSV not found: {csv_path}")
    with csv_path.open("r", newline="", encoding="utf-8-sig") as fh:
        rows = list(csv.DictReader(fh))
    if not rows:
        raise WorkbenchError("Bookmark CSV is empty.")
    required = {"title", "page"}
    missing = required - set(rows[0].keys())
    if missing:
        raise WorkbenchError("Bookmark CSV missing column(s): " + ", ".join(sorted(missing)))
    entries: List[BookmarkEntry] = []
    for i, row in enumerate(rows, 1):
        title = (row.get("title") or "").strip()
        if not title:
            raise WorkbenchError(f"Bookmark CSV row {i}: title is blank.")
        try:
            page = parse_whole_number(row.get("page") or "")
        except ValueError as exc:
            raise WorkbenchError(f"Bookmark CSV row {i}: page {exc}.") from exc
        level_text = (row.get("level") or "").strip()
        try:
            level = parse_whole_number(level_text) if level_text else 0
        except ValueError as exc:
            raise WorkbenchError(f"Bookmark CSV row {i}: level {exc}.") from exc
        entries.append((max(0, level), title, page))
    return entries


def add_bookmarks(input_pdf: Path, output: Path, entries: List[BookmarkEntry],
                  password: Optional[str] = None) -> Path:
    """Append bookmarks to a PDF, keeping any existing ones. Levels nest
    under the most recent shallower entry."""
    reader = get_pdf_reader(input_pdf, ask_password=True, password=password)
    total = len(reader.pages)
    writer = clone_writer(reader)
    parents: List = []  # outline refs by depth
    for level, title, page in entries:
        if page is None or page < 1 or page > total:
            raise WorkbenchError(f"Bookmark '{title}': page {page} is outside 1-{total}.")
        parent = parents[level - 1] if 0 < level <= len(parents) else None
        ref = writer.add_outline_item(title=title, page_number=page - 1, parent=parent)
        del parents[level:]
        parents.append(ref)
    return write_pdf(writer, output)
