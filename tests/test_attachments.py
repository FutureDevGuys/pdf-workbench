import pytest

from pdfworkbench.attachments import add_attachments, extract_attachments, list_attachments
from pdfworkbench.errors import WorkbenchError


@pytest.fixture()
def files_to_attach(tmp_path):
    a = tmp_path / "notes.txt"
    a.write_bytes(b"hello attachment")
    b = tmp_path / "data.csv"
    b.write_bytes(b"col1,col2\n1,2\n")
    return [a, b]


def test_add_list_extract_roundtrip(invoice_pdf, files_to_attach, tmp_path):
    out = add_attachments(invoice_pdf, tmp_path / "with.pdf", files_to_attach)
    items = list_attachments(out)
    assert {name for name, _size in items} == {"notes.txt", "data.csv"}
    assert all(size > 0 for _name, size in items)

    extracted = extract_attachments(out, tmp_path / "out")
    assert len(extracted) == 2
    by_name = {p.name: p for p in extracted}
    assert by_name["notes.txt"].read_bytes() == b"hello attachment"


def test_list_no_attachments(invoice_pdf):
    assert list_attachments(invoice_pdf) == []


def test_extract_no_attachments(invoice_pdf, tmp_path):
    with pytest.raises(WorkbenchError, match="No attachments"):
        extract_attachments(invoice_pdf, tmp_path / "x")


def test_add_missing_file(invoice_pdf, tmp_path):
    with pytest.raises(WorkbenchError, match="not found"):
        add_attachments(invoice_pdf, tmp_path / "x.pdf", [tmp_path / "ghost.bin"])


def test_add_empty_list(invoice_pdf, tmp_path):
    with pytest.raises(WorkbenchError):
        add_attachments(invoice_pdf, tmp_path / "x.pdf", [])
