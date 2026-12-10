"""Compare two PDFs: page counts, per-page text differences, and
(optionally, with pypdfium2) rendered visual difference images."""
from __future__ import annotations

import difflib
from pathlib import Path
from typing import Dict, List, Optional

from .errors import WorkbenchError
from .pdfio import get_pdf_reader


def _extract_page_text(reader, path: Path, page: int) -> str:
    try:
        return reader.pages[page - 1].extract_text() or ""
    except Exception as exc:
        raise WorkbenchError(f"Could not extract text from {path} (page {page}).") from exc


def compare_pdfs(first: Path, second: Path, password: Optional[str] = None) -> Dict:
    """Text-level comparison. Returns counts, differing page numbers, and
    a unified diff per differing page. ``identical`` is True only when
    page counts match and no page's text differs. Raises WorkbenchError
    if text extraction fails on either side of a paired page."""
    reader_a = get_pdf_reader(first, ask_password=True, password=password)
    reader_b = get_pdf_reader(second, ask_password=True, password=password)
    pages_a, pages_b = len(reader_a.pages), len(reader_b.pages)
    diffs: Dict[int, str] = {}
    for p in range(1, min(pages_a, pages_b) + 1):
        text_a = _extract_page_text(reader_a, first, p)
        text_b = _extract_page_text(reader_b, second, p)
        if text_a != text_b:
            diff = "\n".join(difflib.unified_diff(
                text_a.splitlines(), text_b.splitlines(),
                fromfile=f"{Path(first).name} p.{p}",
                tofile=f"{Path(second).name} p.{p}", lineterm=""))
            diffs[p] = diff
    return {
        "first": str(Path(first).resolve()),
        "second": str(Path(second).resolve()),
        "pages_first": pages_a,
        "pages_second": pages_b,
        "differing_pages": sorted(diffs),
        "diffs": diffs,
        "identical": pages_a == pages_b and not diffs,
    }


def format_compare(result: Dict, show_diffs: bool = True) -> str:
    lines = [
        f"A: {result['first']}  ({result['pages_first']} pages)",
        f"B: {result['second']}  ({result['pages_second']} pages)",
    ]
    if result["identical"]:
        lines.append("Documents are identical at the text level.")
        return "\n".join(lines)
    if result["pages_first"] != result["pages_second"]:
        lines.append("Page counts differ.")
    if result["differing_pages"]:
        lines.append("Pages with text differences: "
                     + ", ".join(str(p) for p in result["differing_pages"]))
        if show_diffs:
            for p in result["differing_pages"]:
                lines.append("")
                lines.append(result["diffs"][p])
    return "\n".join(lines)


def render_visual_diffs(first: Path, second: Path, output_folder: Path,
                        pages: List[int], dpi: float = 72.0,
                        password: Optional[str] = None) -> List[Path]:
    """Render the given pages of both PDFs and write difference images:
    unchanged areas dimmed, changed pixels highlighted in red.
    Occupied output names are numbered. Requires the optional pypdfium2 package."""
    from PIL import Image, ImageChops

    from .render import _pdfium, _save_image
    pdfium = _pdfium()
    if not pages:
        return []
    output_folder.mkdir(parents=True, exist_ok=True)
    doc_a = pdfium.PdfDocument(str(first), password=password)
    doc_b = pdfium.PdfDocument(str(second), password=password)
    outputs: List[Path] = []
    try:
        for p in pages:
            if p > len(doc_a) or p > len(doc_b):
                continue
            img_a = doc_a[p - 1].render(scale=dpi / 72.0).to_pil().convert("RGB")
            img_b = doc_b[p - 1].render(scale=dpi / 72.0).to_pil().convert("RGB")
            if img_b.size != img_a.size:
                img_b = img_b.resize(img_a.size)
            mask = ImageChops.difference(img_a, img_b).convert("L").point(
                lambda v: 255 if v > 16 else 0)
            base = img_a.convert("L").convert("RGB").point(
                lambda v: 128 + v // 2)  # dim the unchanged content
            red = Image.new("RGB", img_a.size, (220, 30, 30))
            base.paste(red, mask=mask)
            out = output_folder / f"diff_page{p:03d}.png"
            outputs.append(_save_image(base, out, "PNG", overwrite=False))
    finally:
        for doc in (doc_a, doc_b):
            try:
                doc.close()
            except Exception:
                pass
    return outputs
