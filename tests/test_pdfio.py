import pytest
from pypdf import PdfWriter

from pdfworkbench.errors import WorkbenchError
from pdfworkbench.pdfio import count_pdf_pages, count_source_pages, get_pdf_reader, write_pdf


def test_reader_missing_file(tmp_path):
    with pytest.raises(WorkbenchError, match="not found"):
        get_pdf_reader(tmp_path / "ghost.pdf")


def test_reader_corrupt_file(tmp_path):
    bad = tmp_path / "bad.pdf"
    bad.write_bytes(b"not a pdf at all")
    with pytest.raises(WorkbenchError, match="Could not read"):
        get_pdf_reader(bad)


def test_encrypted_needs_password(encrypted_pdf):
    with pytest.raises(WorkbenchError, match="needs a password"):
        get_pdf_reader(encrypted_pdf, ask_password=False)


def test_encrypted_with_explicit_password(encrypted_pdf):
    reader = get_pdf_reader(encrypted_pdf, ask_password=False, password="hunter2")
    assert len(reader.pages) == 2


def test_encrypted_password_cached(encrypted_pdf):
    cache = {}
    get_pdf_reader(encrypted_pdf, password_cache=cache, ask_password=False,
                   password="hunter2")
    assert cache  # stored for next time
    reader = get_pdf_reader(encrypted_pdf, password_cache=cache, ask_password=False)
    assert len(reader.pages) == 2


def test_encrypted_wrong_password(encrypted_pdf):
    with pytest.raises(WorkbenchError):
        get_pdf_reader(encrypted_pdf, ask_password=False, password="nope")


def test_count_pages(invoice_pdf, assets):
    assert count_pdf_pages(invoice_pdf) == 5
    assert count_source_pages(assets / "008_anim.gif") == 3
    with pytest.raises(WorkbenchError, match="Unsupported"):
        count_source_pages(assets.parent / "whatever.txt")


def test_write_pdf_refuses_empty(tmp_path):
    with pytest.raises(WorkbenchError, match="No pages"):
        write_pdf(PdfWriter(), tmp_path / "empty.pdf")
