"""Document structure (bookmarks, attachments, metadata) must survive
operations that keep the page set intact - the way Acrobat behaves."""
import pytest

from pdfworkbench.attachments import add_attachments, list_attachments
from pdfworkbench.bookmarks import list_bookmarks
from pdfworkbench.docinfo import pdf_info
from pdfworkbench.operations import combine_files, crop_pdf, optimize_pdf, rotate_pages
from pdfworkbench.security import decrypt_pdf, encrypt_pdf
from pdfworkbench.stamp import number_pages, stamp_image_pdf, watermark_pdf
from pdfworkbench.utils import discover_supported_files


@pytest.fixture()
def rich_pdf(assets, tmp_path):
    """A combined PDF with bookmarks and an attachment."""
    files = discover_supported_files(assets)
    combined, _ = combine_files(files, tmp_path / "rich.pdf", audit=False)
    note = tmp_path / "note.txt"
    note.write_text("attached data", encoding="utf-8")
    return add_attachments(combined, tmp_path / "rich_full.pdf", [note])


def _structure(path):
    info = pdf_info(path)
    return info["bookmarks"], info["attachments"]


def test_rich_fixture_has_structure(rich_pdf):
    assert _structure(rich_pdf) == (9, 1)


def test_watermark_preserves_structure(rich_pdf, tmp_path):
    out = watermark_pdf(rich_pdf, tmp_path / "wm.pdf", "DRAFT")
    assert _structure(out) == (9, 1)
    assert [b for b in list_bookmarks(out)][0][1] == "001_invoice"


def test_pagenum_preserves_structure(rich_pdf, tmp_path):
    out = number_pages(rich_pdf, tmp_path / "num.pdf")
    assert _structure(out) == (9, 1)


def test_image_stamp_preserves_structure(rich_pdf, photo_jpg, tmp_path):
    out = stamp_image_pdf(rich_pdf, tmp_path / "st.pdf", photo_jpg, spec="1")
    assert _structure(out) == (9, 1)


def test_rotate_preserves_structure(rich_pdf, tmp_path):
    out, _ = rotate_pages(rich_pdf, tmp_path / "rot.pdf", "all", 90, audit=False)
    assert _structure(out) == (9, 1)


def test_crop_preserves_structure(rich_pdf, tmp_path):
    out = crop_pdf(rich_pdf, tmp_path / "crop.pdf", (18.0, 18.0, 18.0, 18.0))
    assert _structure(out) == (9, 1)


def test_optimize_preserves_structure(rich_pdf, tmp_path):
    out = optimize_pdf(rich_pdf, tmp_path / "opt.pdf")
    assert _structure(out) == (9, 1)


def test_encrypt_decrypt_preserves_structure(rich_pdf, tmp_path):
    enc = encrypt_pdf(rich_pdf, tmp_path / "enc.pdf", "pw")
    dec = decrypt_pdf(enc, tmp_path / "dec.pdf", password="pw")
    assert _structure(dec) == (9, 1)
    assert list_attachments(dec)[0][0] == "note.txt"


def test_metadata_survives_watermark(rich_pdf, tmp_path):
    from pdfworkbench.docinfo import set_metadata
    titled = set_metadata(rich_pdf, tmp_path / "t.pdf", {"title": "Keep Me"})
    out = watermark_pdf(titled, tmp_path / "wm.pdf", "DRAFT")
    assert pdf_info(out)["metadata"]["title"] == "Keep Me"
