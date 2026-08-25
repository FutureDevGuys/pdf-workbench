"""Stamping: text watermarks, page numbers / Bates numbering, image stamps.

All three share the same mechanism: clone the whole document (which
preserves bookmarks, attachments, and metadata), draw an overlay PDF
page with reportlab sized to each target page, then merge it over (or
under) the page content in place.
"""
from __future__ import annotations

import io
from pathlib import Path
from typing import Optional, Tuple

from PIL import Image
from pypdf import PdfReader, PdfWriter
from reportlab.lib.colors import Color
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen import canvas as rl_canvas

from .errors import WorkbenchError
from .pagespec import parse_page_spec
from .pdfio import clone_writer, get_pdf_reader, write_pdf

POSITIONS = {f"{v}-{h}" for v in ("top", "middle", "bottom")
             for h in ("left", "center", "right")}


def _expand_static_tokens(text: str, input_pdf: Path) -> str:
    """Fill {date}, {time}, and {file} placeholders in stamp text."""
    import datetime as dt
    now = dt.datetime.now()
    return (str(text)
            .replace("{date}", now.strftime("%Y-%m-%d"))
            .replace("{time}", now.strftime("%H:%M"))
            .replace("{file}", Path(input_pdf).stem))


def _overlay_page(width: float, height: float, draw):
    buf = io.BytesIO()
    c = rl_canvas.Canvas(buf, pagesize=(width, height))
    draw(c)
    c.save()
    return PdfReader(io.BytesIO(buf.getvalue()), strict=False).pages[0]


def _prepare_page(writer: PdfWriter, page_index: int):
    """The writer's own page with /Rotate baked into the content, so
    overlays land upright regardless of page rotation."""
    page = writer.pages[page_index]
    try:
        if page.rotation % 360 != 0:
            page.transfer_rotation_to_content()
    except Exception:
        pass
    return page


def _anchor(position: str, w: float, h: float, margin: float) -> Tuple[float, float, str]:
    """Return (x, y, h_align) for a named position on a w x h page."""
    if position not in POSITIONS:
        raise WorkbenchError(
            f"Position must be one of: {', '.join(sorted(POSITIONS))} (got {position})")
    vert, horiz = position.split("-")
    x = {"left": margin, "center": w / 2, "right": w - margin}[horiz]
    y = {"bottom": margin, "middle": h / 2, "top": h - margin}[vert]
    return x, y, horiz


def watermark_pdf(input_pdf: Path, output: Path, text: str, spec: str = "all",
                  opacity: float = 0.15, angle: float = 45.0,
                  font: str = "Helvetica-Bold", font_size: Optional[float] = None,
                  color: Tuple[float, float, float] = (0.5, 0.5, 0.5),
                  over: bool = True, password: Optional[str] = None) -> Path:
    """Stamp diagonal (or any-angle) text across the selected pages.

    Font size auto-fits the text to ~70% of the page diagonal when not
    given. ``over=False`` places the watermark beneath the page content.
    """
    if not str(text).strip():
        raise WorkbenchError("Watermark text cannot be blank.")
    if not 0.0 < opacity <= 1.0:
        raise WorkbenchError("Opacity must be between 0 and 1.")
    text = _expand_static_tokens(text, input_pdf)
    reader = get_pdf_reader(input_pdf, ask_password=True, password=password)
    targets = sorted(set(parse_page_spec(spec, len(reader.pages))))
    writer = clone_writer(reader)
    overlay_cache = {}
    for p in targets:
        page = _prepare_page(writer, p - 1)
        box = page.mediabox
        w, h = float(box.width), float(box.height)
        cache_key = (round(w, 1), round(h, 1))
        if cache_key not in overlay_cache:
            size = font_size
            if size is None:
                diagonal = (w * w + h * h) ** 0.5
                base_width = max(1.0, stringWidth(text, font, 100))
                size = max(12.0, min(144.0, 100.0 * (0.7 * diagonal) / base_width))

            def draw(c, w=w, h=h, size=size):
                c.saveState()
                c.translate(w / 2, h / 2)
                c.rotate(angle)
                c.setFont(font, size)
                c.setFillColor(Color(*color, alpha=opacity))
                c.drawCentredString(0, -size / 3, text)
                c.restoreState()

            overlay_cache[cache_key] = _overlay_page(w, h, draw)
        page.merge_page(overlay_cache[cache_key], over=over)
    return write_pdf(writer, output)


def number_pages(input_pdf: Path, output: Path, template: str = "Page {n} of {total}",
                 position: str = "bottom-center", spec: str = "all", start: int = 1,
                 font: str = "Helvetica", font_size: float = 9.0,
                 margin_pts: float = 36.0, bates_prefix: str = "",
                 bates_start: int = 1, bates_width: int = 6,
                 color: Tuple[float, float, float] = (0, 0, 0),
                 password: Optional[str] = None) -> Path:
    """Add page numbers (or Bates stamps) to the selected pages.

    Template placeholders: {n} sequential number (offset by ``start``),
    {total} count of stamped pages, {bates} zero-padded Bates number
    built from bates_prefix/start/width.
    """
    template = _expand_static_tokens(template, input_pdf)
    reader = get_pdf_reader(input_pdf, ask_password=True, password=password)
    targets = sorted(set(parse_page_spec(spec, len(reader.pages))))
    total = len(targets)
    writer = clone_writer(reader)
    counter = 0
    for p in targets:
        page = _prepare_page(writer, p - 1)
        box = page.mediabox
        w, h = float(box.width), float(box.height)
        bates = f"{bates_prefix}{bates_start + counter:0{bates_width}d}"
        try:
            label = template.format(n=start + counter, total=total, bates=bates)
        except (KeyError, IndexError, ValueError) as exc:
            raise WorkbenchError(
                f"Bad template {template!r}. Use placeholders {{n}}, {{total}}, {{bates}}."
            ) from exc
        counter += 1
        x, y, align = _anchor(position, w, h, margin_pts)

        def draw(c, label=label, x=x, y=y, align=align):
            c.setFont(font, font_size)
            c.setFillColor(Color(*color))
            if align == "center":
                c.drawCentredString(x, y, label)
            elif align == "right":
                c.drawRightString(x, y, label)
            else:
                c.drawString(x, y, label)

        page.merge_page(_overlay_page(w, h, draw), over=True)
    return write_pdf(writer, output)


def stamp_image_pdf(input_pdf: Path, output: Path, image_path: Path,
                    position: str = "bottom-right", width_in: float = 1.5,
                    margin_pts: float = 18.0, opacity: float = 1.0,
                    spec: str = "all", password: Optional[str] = None) -> Path:
    """Stamp an image (e.g. a logo or signature) onto the selected pages."""
    image_path = Path(image_path)
    if not image_path.exists():
        raise WorkbenchError(f"Stamp image not found: {image_path}")
    if not 0.0 < opacity <= 1.0:
        raise WorkbenchError("Opacity must be between 0 and 1.")
    try:
        with Image.open(image_path) as raw:
            img = raw.convert("RGBA")
    except Exception as exc:
        raise WorkbenchError(f"Could not read stamp image: {image_path}\n{exc}") from exc
    if opacity < 1.0:
        alpha = img.getchannel("A").point(lambda a: int(a * opacity))
        img.putalpha(alpha)
    stamp_w = max(7.2, width_in * 72.0)
    stamp_h = stamp_w * img.size[1] / img.size[0]

    reader = get_pdf_reader(input_pdf, ask_password=True, password=password)
    targets = sorted(set(parse_page_spec(spec, len(reader.pages))))
    writer = clone_writer(reader)
    overlay_cache = {}
    for p in targets:
        page = _prepare_page(writer, p - 1)
        box = page.mediabox
        w, h = float(box.width), float(box.height)
        cache_key = (round(w, 1), round(h, 1))
        if cache_key not in overlay_cache:
            x, y, align = _anchor(position, w, h, margin_pts)
            draw_x = {"left": x, "center": x - stamp_w / 2, "right": x - stamp_w}[align]
            vert = position.split("-")[0]
            draw_y = {"bottom": y, "middle": y - stamp_h / 2, "top": y - stamp_h}[vert]

            def draw(c, draw_x=draw_x, draw_y=draw_y):
                c.drawImage(ImageReader(img), draw_x, draw_y, width=stamp_w,
                            height=stamp_h, preserveAspectRatio=True, mask="auto")

            overlay_cache[cache_key] = _overlay_page(w, h, draw)
        page.merge_page(overlay_cache[cache_key], over=True)
    return write_pdf(writer, output)
