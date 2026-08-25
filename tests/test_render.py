import pytest

from pdfworkbench.errors import WorkbenchError

pypdfium2 = pytest.importorskip("pypdfium2", reason="optional render dependency")

from PIL import Image  # noqa: E402

from pdfworkbench.render import pdf_to_images  # noqa: E402


def test_render_pages_at_dpi(invoice_pdf, tmp_path):
    outs = pdf_to_images(invoice_pdf, tmp_path / "imgs", dpi=72, spec="1-2")
    assert len(outs) == 2
    with Image.open(outs[0]) as img:
        assert img.size == (612, 792)  # letter at 72 dpi


def test_render_dpi_scales(invoice_pdf, tmp_path):
    outs = pdf_to_images(invoice_pdf, tmp_path / "imgs", dpi=144, spec="1")
    with Image.open(outs[0]) as img:
        assert img.size == (1224, 1584)


def test_render_jpg(invoice_pdf, tmp_path):
    outs = pdf_to_images(invoice_pdf, tmp_path / "imgs", fmt="jpg", spec="1")
    assert outs[0].suffix == ".jpg"
    with Image.open(outs[0]) as img:
        assert img.format == "JPEG"


def test_render_encrypted_with_password(encrypted_pdf, tmp_path):
    outs = pdf_to_images(encrypted_pdf, tmp_path / "imgs", spec="1", password="hunter2")
    assert len(outs) == 1


def test_render_validation(invoice_pdf, tmp_path):
    with pytest.raises(WorkbenchError, match="format"):
        pdf_to_images(invoice_pdf, tmp_path / "x", fmt="tiff")
    with pytest.raises(WorkbenchError, match="DPI"):
        pdf_to_images(invoice_pdf, tmp_path / "x", dpi=5000)
    with pytest.raises(WorkbenchError, match="not found"):
        pdf_to_images(tmp_path / "ghost.pdf", tmp_path / "x")
