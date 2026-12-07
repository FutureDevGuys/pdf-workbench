"""Rasterize PDF pages to images (PNG/JPEG). Requires the optional
pypdfium2 package - everything else in PDF Workbench works without it."""
from __future__ import annotations

import os
from pathlib import Path
from typing import List, Optional

from .errors import WorkbenchError
from .pagespec import parse_page_spec
from .utils import numbered_output_paths

RENDER_FORMATS = {"png", "jpg", "jpeg"}


def _pdfium():
    try:
        import pypdfium2
        return pypdfium2
    except ImportError as exc:
        raise WorkbenchError(
            "PDF-to-images needs the optional pypdfium2 package.\n"
            "Install it with: pip install pypdfium2\n"
            "(or: pip install pdf-workbench[render])") from exc


def find_blank_pages(input_pdf: Path, threshold: float = 0.995,
                     dpi: float = 50.0,
                     password: Optional[str] = None) -> List[int]:
    """Return page numbers that render as (near-)blank - at least
    ``threshold`` fraction of near-white pixels AND no extractable text.

    The text guard matters: a page holding a single short line is >99.5%
    white pixels, but it is content, not a blank duplex-scan back.
    Requires the optional pypdfium2 package."""
    if not 0.5 <= threshold <= 1.0:
        raise WorkbenchError("Blank threshold must be between 0.5 and 1.0.")
    pdfium = _pdfium()
    input_pdf = Path(input_pdf)
    if not input_pdf.exists():
        raise WorkbenchError(f"PDF not found: {input_pdf}")
    try:
        doc = pdfium.PdfDocument(str(input_pdf), password=password)
    except Exception as exc:
        raise WorkbenchError(f"Could not open PDF for rendering: {input_pdf}\n{exc}") from exc
    candidates: List[int] = []
    try:
        for p in range(1, len(doc) + 1):
            gray = doc[p - 1].render(scale=dpi / 72.0).to_pil().convert("L")
            histogram = gray.histogram()
            near_white = sum(histogram[240:])
            if near_white / max(1, sum(histogram)) >= threshold:
                candidates.append(p)
    finally:
        try:
            doc.close()
        except Exception:
            pass
    if not candidates:
        return []
    try:
        from .pdfio import get_pdf_reader
        reader = get_pdf_reader(input_pdf, ask_password=False, password=password)
    except WorkbenchError:
        return candidates  # cannot check text; trust the pixels
    blanks: List[int] = []
    for p in candidates:
        try:
            text = (reader.pages[p - 1].extract_text() or "").strip()
        except Exception:
            text = ""
        if not text:
            blanks.append(p)
    return blanks


def _save_image(image, output: Path, image_format: str, overwrite: bool) -> Path:
    if overwrite:
        image.save(output, format=image_format)
        return output
    for candidate in numbered_output_paths(output):
        try:
            stream = candidate.open("xb")
        except FileExistsError:
            continue
        owned = None
        try:
            with stream:
                owned = os.fstat(stream.fileno())
                image.save(stream, format=image_format)
        except BaseException:
            try:
                if owned is not None and os.path.samestat(owned, candidate.lstat()):
                    candidate.unlink()
            except OSError:
                pass
            raise
        return candidate
    raise WorkbenchError(f"Could not find an unused output name for {output}")


def pdf_to_images(input_pdf: Path, output_folder: Path, dpi: float = 150.0,
                  fmt: str = "png", spec: str = "all", password: Optional[str] = None,
                  *, overwrite: bool = False) -> List[Path]:
    """Render selected pages, numbering each occupied output unless overwrite is requested."""
    fmt = fmt.strip().lower().lstrip(".")
    if fmt not in RENDER_FORMATS:
        raise WorkbenchError("Image format must be png or jpg.")
    image_format = "JPEG" if fmt in {"jpg", "jpeg"} else "PNG"
    if not 18 <= dpi <= 1200:
        raise WorkbenchError("DPI must be between 18 and 1200.")
    pdfium = _pdfium()
    input_pdf = Path(input_pdf)
    if not input_pdf.exists():
        raise WorkbenchError(f"PDF not found: {input_pdf}")
    try:
        doc = pdfium.PdfDocument(str(input_pdf), password=password)
    except Exception as exc:
        raise WorkbenchError(f"Could not open PDF for rendering: {input_pdf}\n{exc}") from exc
    try:
        pages = parse_page_spec(spec, len(doc))
        output_folder.mkdir(parents=True, exist_ok=True)
        outputs: List[Path] = []
        for p in pages:
            page = doc[p - 1]
            bitmap = page.render(scale=dpi / 72.0)
            pil = bitmap.to_pil()
            if image_format == "JPEG":
                pil = pil.convert("RGB")
            out = output_folder / f"{input_pdf.stem}_page{p:03d}.{fmt}"
            outputs.append(_save_image(pil, out, image_format, overwrite))
        return outputs
    finally:
        try:
            doc.close()
        except Exception:
            pass
