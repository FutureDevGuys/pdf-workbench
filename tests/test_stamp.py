import pytest
from helpers import npages, page_text
from pypdf import PdfReader

from pdfworkbench.errors import WorkbenchError
from pdfworkbench.stamp import number_pages, stamp_image_pdf, watermark_pdf

# ---------- text watermark ----------

def test_watermark_text_lands_on_every_page(invoice_pdf, tmp_path):
    out = watermark_pdf(invoice_pdf, tmp_path / "wm.pdf", "DRAFTMARK", angle=0)
    assert npages(out) == 5
    for i in range(5):
        text = page_text(out, i)
        assert "DRAFTMARK" in text
        assert f"INVOICE_P{i + 1}" in text  # original content intact


def test_watermark_only_selected_pages(invoice_pdf, tmp_path):
    out = watermark_pdf(invoice_pdf, tmp_path / "wm.pdf", "CONFIDENTIAL",
                        spec="1,3", angle=0)
    assert "CONFIDENTIAL" in page_text(out, 0)
    assert "CONFIDENTIAL" not in page_text(out, 1)
    assert "CONFIDENTIAL" in page_text(out, 2)


def test_watermark_diagonal_and_under(invoice_pdf, tmp_path):
    out = watermark_pdf(invoice_pdf, tmp_path / "wm45.pdf", "DRAFT")  # default 45deg
    assert "DRAFT" in page_text(out, 0)
    out2 = watermark_pdf(invoice_pdf, tmp_path / "under.pdf", "BEHIND", over=False)
    assert "BEHIND" in page_text(out2, 0)


def test_watermark_validation(invoice_pdf, tmp_path):
    with pytest.raises(WorkbenchError):
        watermark_pdf(invoice_pdf, tmp_path / "x.pdf", "   ")
    with pytest.raises(WorkbenchError):
        watermark_pdf(invoice_pdf, tmp_path / "x.pdf", "DRAFT", opacity=0)
    with pytest.raises(WorkbenchError):
        watermark_pdf(invoice_pdf, tmp_path / "x.pdf", "DRAFT", opacity=1.5)


# ---------- page numbers / Bates ----------

def test_page_numbers_default_template(invoice_pdf, tmp_path):
    out = number_pages(invoice_pdf, tmp_path / "num.pdf")
    assert "Page 1 of 5" in page_text(out, 0)
    assert "Page 5 of 5" in page_text(out, 4)


def test_page_numbers_subset_and_start(invoice_pdf, tmp_path):
    out = number_pages(invoice_pdf, tmp_path / "num.pdf", template="{n}/{total}",
                       spec="2-3", start=10)
    assert "10/2" in page_text(out, 1)
    assert "11/2" in page_text(out, 2)
    assert "10/" not in page_text(out, 0)


def test_bates_numbering(invoice_pdf, tmp_path):
    out = number_pages(invoice_pdf, tmp_path / "bates.pdf", template="{bates}",
                       bates_prefix="CASE-", bates_start=7, bates_width=4)
    assert "CASE-0007" in page_text(out, 0)
    assert "CASE-0011" in page_text(out, 4)


@pytest.mark.parametrize("position", ["top-left", "top-center", "top-right",
                                      "bottom-left", "bottom-center", "bottom-right"])
def test_page_number_positions(invoice_pdf, tmp_path, position):
    out = number_pages(invoice_pdf, tmp_path / f"{position}.pdf",
                       template="N{n}", position=position, spec="1")
    assert "N1" in page_text(out, 0)


def test_page_numbers_bad_inputs(invoice_pdf, tmp_path):
    with pytest.raises(WorkbenchError, match="Position"):
        number_pages(invoice_pdf, tmp_path / "x.pdf", position="under-left")
    with pytest.raises(WorkbenchError, match="template"):
        number_pages(invoice_pdf, tmp_path / "x.pdf", template="{nope}")


# ---------- image stamp ----------

def test_image_stamp_adds_image(invoice_pdf, photo_jpg, tmp_path):
    out = stamp_image_pdf(invoice_pdf, tmp_path / "st.pdf", photo_jpg, spec="1")
    reader = PdfReader(str(out))
    assert len(reader.pages[0].images) == 1
    assert len(reader.pages[1].images) == 0
    assert "INVOICE_P1" in page_text(out, 0)


def test_image_stamp_with_opacity_and_position(invoice_pdf, photo_jpg, tmp_path):
    out = stamp_image_pdf(invoice_pdf, tmp_path / "st.pdf", photo_jpg,
                          position="middle-center", opacity=0.4)
    assert all(len(p.images) == 1 for p in PdfReader(str(out)).pages)


def test_image_stamp_validation(invoice_pdf, photo_jpg, tmp_path):
    with pytest.raises(WorkbenchError, match="not found"):
        stamp_image_pdf(invoice_pdf, tmp_path / "x.pdf", tmp_path / "ghost.png")
    with pytest.raises(WorkbenchError, match="Opacity"):
        stamp_image_pdf(invoice_pdf, tmp_path / "x.pdf", photo_jpg, opacity=0)
    with pytest.raises(WorkbenchError, match="Position"):
        stamp_image_pdf(invoice_pdf, tmp_path / "x.pdf", photo_jpg, position="nowhere")


def test_stamp_on_rotated_page(invoice_pdf, tmp_path):
    """Stamping a page that carries /Rotate should still work."""
    from pdfworkbench.operations import rotate_pages
    rotated, _ = rotate_pages(invoice_pdf, tmp_path / "rot.pdf", "all", 90, audit=False)
    out = number_pages(rotated, tmp_path / "rotnum.pdf", template="STAMP{n}")
    assert "STAMP1" in page_text(out, 0)
