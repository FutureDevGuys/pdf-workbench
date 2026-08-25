import pytest
from pypdf import PdfReader

from pdfworkbench.docinfo import format_info, pdf_info, set_metadata
from pdfworkbench.errors import WorkbenchError


def test_pdf_info_basics(invoice_pdf):
    info = pdf_info(invoice_pdf)
    assert info["pages"] == 5
    assert info["encrypted"] is False
    assert info["file_size"] > 0
    (size, count), = info["page_sizes"]
    assert size == (8.5, 11.0)
    assert count == 5


def test_pdf_info_encrypted(encrypted_pdf):
    info = pdf_info(encrypted_pdf, password="hunter2")
    assert info["encrypted"] is True
    assert info["pages"] == 2


def test_format_info_readable(invoice_pdf):
    text = format_info(pdf_info(invoice_pdf))
    assert "Pages:       5" in text
    assert "8.5 x 11.0 in" in text
    assert "Encrypted:   no" in text


def test_set_metadata(invoice_pdf, tmp_path):
    out = set_metadata(invoice_pdf, tmp_path / "meta.pdf",
                       {"title": "Q3 Invoices", "author": "Finance Team"})
    meta = PdfReader(str(out)).metadata
    assert meta.title == "Q3 Invoices"
    assert meta.author == "Finance Team"
    info = pdf_info(out)
    assert info["metadata"]["title"] == "Q3 Invoices"


def test_set_metadata_clear(invoice_pdf, tmp_path):
    with_meta = set_metadata(invoice_pdf, tmp_path / "m1.pdf",
                             {"title": "Old", "author": "Someone"})
    cleared = set_metadata(with_meta, tmp_path / "m2.pdf", {"title": "New"}, clear=True)
    meta = PdfReader(str(cleared)).metadata
    assert meta.title == "New"
    assert not meta.author


def test_set_metadata_unknown_field(invoice_pdf, tmp_path):
    with pytest.raises(WorkbenchError, match="Unknown metadata"):
        set_metadata(invoice_pdf, tmp_path / "x.pdf", {"rating": "5"})


def test_workbench_outputs_stamp_producer(invoice_pdf, tmp_path):
    from pdfworkbench.operations import select_pages
    out, _ = select_pages(invoice_pdf, tmp_path / "p.pdf", "1", audit=False)
    assert "PDF Workbench" in PdfReader(str(out)).metadata.producer
