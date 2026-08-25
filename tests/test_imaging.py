import io

import pytest
from helpers import npages
from PIL import Image
from pypdf import PdfReader

from pdfworkbench.errors import WorkbenchError
from pdfworkbench.imaging import (
    ImageOptions,
    count_image_frames,
    image_to_pdf_bytes,
    images_to_pdfs,
    iter_image_frames,
    normalize_image,
)


def pdf_pages(data: bytes):
    return PdfReader(io.BytesIO(data)).pages


@pytest.mark.parametrize("name,frames", [
    ("003_photo.jpg", 1), ("004_scan.png", 1), ("005_pic.webp", 1),
    ("006_pic.bmp", 1), ("007_multi.tif", 2), ("008_anim.gif", 3),
])
def test_every_format_converts(assets, name, frames):
    assert count_image_frames(assets / name) == frames
    pages = pdf_pages(image_to_pdf_bytes(assets / name))
    assert len(pages) == frames


def test_transparency_flattened(assets):
    frames = list(iter_image_frames(assets / "004_scan.png"))
    assert frames[0][1].mode == "RGB"


def test_normalize_palette_transparency():
    img = Image.new("P", (10, 10))
    img.info["transparency"] = 0
    assert normalize_image(img).mode == "RGB"


def test_auto_orient_landscape_image(assets):
    # 800x600 photo should produce a landscape letter page
    pages = pdf_pages(image_to_pdf_bytes(assets / "003_photo.jpg", ImageOptions()))
    box = pages[0].mediabox
    assert (float(box.width), float(box.height)) == (792.0, 612.0)
    # ... unless auto-orient is off
    pages = pdf_pages(image_to_pdf_bytes(
        assets / "003_photo.jpg", ImageOptions(auto_orient=False)))
    box = pages[0].mediabox
    assert (float(box.width), float(box.height)) == (612.0, 792.0)


def test_auto_page_size_uses_dpi(assets):
    # 500x500 image at 100 dpi -> 360pt page + 2*18pt margins = 396
    opts = ImageOptions(page_size="auto", margin_pts=18.0, dpi=100.0)
    pages = pdf_pages(image_to_pdf_bytes(assets / "005_pic.webp", opts))
    box = pages[0].mediabox
    assert round(float(box.width)) == 396
    assert round(float(box.height)) == 396


def test_named_page_sizes(assets):
    opts = ImageOptions(page_size="a4", auto_orient=False)
    pages = pdf_pages(image_to_pdf_bytes(assets / "006_pic.bmp", opts))
    box = pages[0].mediabox
    assert round(float(box.width)) == 595


def test_bad_page_size(assets):
    with pytest.raises(WorkbenchError):
        image_to_pdf_bytes(assets / "006_pic.bmp", ImageOptions(page_size="bogus"))


def test_single_frame_selection(assets):
    assert len(pdf_pages(image_to_pdf_bytes(assets / "008_anim.gif", frame_number=2))) == 1
    with pytest.raises(WorkbenchError):
        image_to_pdf_bytes(assets / "008_anim.gif", frame_number=99)


def test_unreadable_image(tmp_path):
    bad = tmp_path / "fake.png"
    bad.write_bytes(b"this is not an image")
    with pytest.raises(WorkbenchError):
        count_image_frames(bad)


def test_images_to_pdfs_folder(assets, tmp_path):
    outs = images_to_pdfs(assets, tmp_path / "out", ImageOptions())
    assert len(outs) == 6
    by_name = {p.stem: p for p in outs}
    assert npages(by_name["007_multi"]) == 2
    assert npages(by_name["008_anim"]) == 3


def test_images_to_pdfs_single_file_custom_name(assets, tmp_path):
    outs = images_to_pdfs(assets / "003_photo.jpg", output_pdf=tmp_path / "photo.pdf")
    assert outs == [tmp_path / "photo.pdf"]
    assert npages(outs[0]) == 1


def test_images_to_pdfs_rejects_non_image(assets, tmp_path):
    with pytest.raises(WorkbenchError):
        images_to_pdfs(assets / "001_invoice.pdf", tmp_path)


def test_images_to_pdfs_empty_folder(tmp_path):
    (tmp_path / "empty").mkdir()
    with pytest.raises(WorkbenchError):
        images_to_pdfs(tmp_path / "empty", tmp_path / "out")
