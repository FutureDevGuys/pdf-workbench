"""Page-spec parsing.

Grammar (1-based page numbers):
    all / *         every page
    odd / even      odd or even pages
    5               a single page
    2-6             a range (forward)
    6-2             a range (reverse order)
    last / end      the last page
    last-1          last page down to page 1 (reverse the document)
    !TOKEN          remove TOKEN's pages from what is selected so far

Tokens are comma separated and applied left to right, so
``all,!2,!5-7`` means "everything except page 2 and pages 5-7".
"""
from __future__ import annotations

from typing import List

from .errors import WorkbenchError


def parse_page_ref(text: str, total: int) -> int:
    t = text.strip().lower()
    if t in {"last", "end"}:
        return total
    if not t.isdigit():
        raise WorkbenchError(f"Invalid page reference: {text}")
    page = int(t)
    if page < 1 or page > total:
        raise WorkbenchError(f"Page {page} is outside range 1-{total}")
    return page


def expand_page_token(token: str, total: int) -> List[int]:
    t = token.strip().lower()
    if t in {"all", "*"}:
        return list(range(1, total + 1))
    if t == "odd":
        return list(range(1, total + 1, 2))
    if t == "even":
        return list(range(2, total + 1, 2))
    if "-" in t:
        a, b = t.split("-", 1)
        start, end = parse_page_ref(a, total), parse_page_ref(b, total)
        step = 1 if start <= end else -1
        return list(range(start, end + step, step))
    return [parse_page_ref(t, total)]


def parse_page_spec(spec: str, total: int) -> List[int]:
    spec = str(spec).strip().replace(" ", "")
    if not spec:
        raise WorkbenchError("Page spec cannot be blank.")
    selected: List[int] = []
    for token in spec.split(","):
        if not token:
            continue
        if token.startswith("!"):
            remove = set(expand_page_token(token[1:], total))
            selected = [p for p in selected if p not in remove]
        else:
            selected.extend(expand_page_token(token, total))
    if not selected:
        raise WorkbenchError("No pages selected.")
    return selected


def describe_spec_help(total: int) -> str:
    return (f"Document has {total} pages. Examples: all | 1-3,7,last | "
            f"last-1 (reverse) | odd | even | all,!2,!5-7 (all except)")
