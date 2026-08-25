"""Image handling: normalization, multi-frame iteration, image-to-PDF pages."""
from __future__ import annotations

import io
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator, Optional, Tuple

from PIL import Image, ImageOps, ImageSequence, UnidentifiedImageError
from pypdf import PdfReader, PdfWriter
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas as rl_canvas

from .errors import WorkbenchError
from .utils import PAGE_SIZES


@dataclass
class ImageOptions:
    """How images become PDF pages.

    page_size "auto" sizes the page to the image itself at ``dpi``;
    named sizes (letter/a4/...) fit the image inside with ``margin_pts``.
    """
    page_size: str = "letter"
    margin_pts: float = 18.0
    auto_orient: bool = True
    dpi: float = 150.0


def normalize_image(img: Image.Image) -> Image.Image:
    """Apply EXIF rotation and flatten transparency onto white."""
    img = ImageOps.exif_transpose(img)
    if img.mode in {"RGBA", "LA"} or (img.mode == "P" and "transparency" in img.info):
        rgba = img.convert("RGBA")
        white = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
        white.alpha_composite(rgba)
        return white.convert("RGB")
    return img.convert("RGB")


def iter_image_frames(path: Path) -> Iterator[Tuple[int, Image.Image]]:
    """Yield (frame_number, normalized_frame) for every frame/page."""
    try:
        with Image.open(path) as img:
            for idx, frame in enumerate(ImageSequence.Iterator(img), start=1):
                yield idx, normalize_image(frame.copy())
    except UnidentifiedImageError as exc:
        raise WorkbenchError(f"Not a readable image: {path}") from exc
    except OSError as exc:
        raise WorkbenchError(f"Could not read image: {path}\n{exc}") from exc


def count_image_frames(path: Path) -> int:
    try:
        with Image.open(path) as img:
            return sum(1 for _ in ImageSequence.Iterator(img))
    except UnidentifiedImageError as exc:
        raise WorkbenchError(f"Not a readable image: {path}") from exc
    except OSError as exc:
        raise WorkbenchError(f"Could not read image: {path}\n{exc}") from exc


def page_dims_for_image(img: Image.Image, opts: ImageOptions) -> Tuple[float, float]:
    size = opts.page_size.lower()
    margin = max(0.0, opts.margin_pts)
    if size == "auto":
        scale = 72.0 / max(1.0, opts.dpi)
        return img.size[0] * scale + 2 * margin, img.size[1] * scale + 2 * margin
    if size not in PAGE_SIZES:
        raise WorkbenchError(
            "Image page size must be auto or one of: " + ", ".join(sorted(PAGE_SIZES)))
    page_w, page_h = PAGE_SIZES[size]
    if opts.auto_orient:
        img_w, img_h = img.size
        portrait = min((page_w - 2*margin) / img_w, (page_h - 2*margin) / img_h)
        landscape = min((page_h - 2*margin) / img_w, (page_w - 2*margin) / img_h)
        if landscape > portrait * 1.02:
            page_w, page_h = page_h, page_w
    return page_w, page_h


def draw_image_page(c, img: Image.Image, opts: ImageOptions) -> None:
    page_w, page_h = page_dims_for_image(img, opts)
    margin = max(0.0, opts.margin_pts)
    img_w, img_h = img.size
    c.setPageSize((page_w, page_h))
    c.setFillColorRGB(1, 1, 1)
    c.rect(0, 0, page_w, page_h, fill=True, stroke=False)
    scale = min((page_w - 2*margin) / img_w, (page_h - 2*margin) / img_h)
    draw_w, draw_h = img_w * scale, img_h * scale
    c.drawImage(ImageReader(img), (page_w - draw_w) / 2, (page_h - draw_h) / 2,
                width=draw_w, height=draw_h, preserveAspectRatio=True, mask="auto")
    c.showPage()


def image_to_pdf_bytes(path: Path, opts: Optional[ImageOptions] = None,
                       frame_number: Optional[int] = None) -> bytes:
    """Render an image file (all frames, or one) into PDF bytes."""
    opts = opts or ImageOptions()
    buf = io.BytesIO()
    c = rl_canvas.Canvas(buf)
    written = 0
    for idx, img in iter_image_frames(path):
        if frame_number is not None and idx != frame_number:
            continue
        draw_image_page(c, img, opts)
        written += 1
    c.save()
    if not written:
        raise WorkbenchError(f"Image frame/page {frame_number} not found in {path}")
    return buf.getvalue()


def add_image_pages(writer: PdfWriter, path: Path, opts: Optional[ImageOptions] = None,
                    frame_number: Optional[int] = None, rotation: int = 0) -> int:
    """Append an image file's frames to a PdfWriter; returns pages added."""
    reader = PdfReader(io.BytesIO(image_to_pdf_bytes(path, opts, frame_number)), strict=False)
    for page in reader.pages:
        if rotation:
            page.rotate(rotation)
        writer.add_page(page)
    return len(reader.pages)


def images_to_pdfs(source: Path, output_folder: Optional[Path] = None,
                   opts: Optional[ImageOptions] = None, recursive: bool = False,
                   output_pdf: Optional[Path] = None, overwrite: bool = False):
    """Convert an image file - or every image in a folder - to individual
    PDFs. Returns the list of created PDF paths."""
    from .pdfio import write_pdf
    from .utils import IMAGE_EXTS, discover_supported_files, safe_pdf

    source = Path(source)
    if source.is_dir():
        images = [p for p in discover_supported_files(source, recursive, include_generated=True)
                  if p.suffix.lower() in IMAGE_EXTS]
        out_folder = output_folder or source / "converted_image_pdfs"
    else:
        if source.suffix.lower() not in IMAGE_EXTS:
            raise WorkbenchError("Source must be an image file or a folder of images.")
        images = [source]
        out_folder = output_folder or (output_pdf.parent if output_pdf else source.parent)
    if not images:
        raise WorkbenchError(f"No supported images found in {source}")
    out_folder.mkdir(parents=True, exist_ok=True)
    outputs = []
    for img in images:
        writer = PdfWriter()
        add_image_pages(writer, img, opts)
        target = output_pdf if (output_pdf and len(images) == 1) \
            else out_folder / f"{img.stem}.pdf"
        out = safe_pdf(target, overwrite)
        write_pdf(writer, out)
        outputs.append(out)
    return outputs
