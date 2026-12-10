import json

import pytest
from pypdf import PdfReader, PdfWriter
from pypdf.generic import (
    ArrayObject,
    DecodedStreamObject,
    DictionaryObject,
    NameObject,
    TextStringObject,
)

from pdfworkbench.cli import main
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


def _write_attachment_fixture(pdf, entries):
    writer = PdfWriter()
    writer.add_blank_page(width=612, height=792)
    if entries:
        # Write a real name tree to retain distinct same-name streams on older pypdf versions.
        pairs = ArrayObject()
        for key, filename, data in entries:
            stream = DecodedStreamObject()
            stream.set_data(data)
            stream[NameObject("/Type")] = NameObject("/EmbeddedFile")
            spec = DictionaryObject({
                NameObject("/Type"): NameObject("/Filespec"),
                NameObject("/F"): TextStringObject(filename),
                NameObject("/EF"): DictionaryObject({NameObject("/F"): writer._add_object(stream)}),
            })
            pairs.extend((TextStringObject(key), writer._add_object(spec)))
        writer._root_object[NameObject("/Names")] = DictionaryObject({
            NameObject("/EmbeddedFiles"): DictionaryObject({NameObject("/Names"): pairs}),
        })
    with pdf.open("wb") as stream:
        writer.write(stream)


@pytest.mark.parametrize("entries", [
    pytest.param([], id="empty"),
    pytest.param([("a.txt", "a.txt", b"alpha"), ("b.txt", "b.txt", b"beta")], id="unique"),
    pytest.param([("same.txt", "same.txt", b"alpha"), ("same.txt", "same.txt", b"other bytes")],
                 id="duplicate-name"),
    pytest.param([("label", "real-filename.txt", b"alpha")], id="alternate-name"),
])
def test_info_json_counts_embedded_files_not_names(entries, tmp_path, monkeypatch, capsys):
    pdf = tmp_path / "attachment probe.pdf"
    _write_attachment_fixture(pdf, entries)
    # Independently check the written filespecs/payloads rather than relying on pypdf's grouped
    # names view or the workbench count that this test is meant to verify.
    catalog = PdfReader(pdf).trailer["/Root"]
    names = catalog["/Names"]["/EmbeddedFiles"]["/Names"] if "/Names" in catalog else []
    decoded = []
    for key, ref in zip(names[::2], names[1::2]):
        spec = ref.get_object()
        decoded.append((str(key), str(spec["/F"]), spec["/EF"]["/F"].get_data()))
    assert decoded == entries

    monkeypatch.chdir(tmp_path)
    before = pdf.read_bytes(), pdf.stat().st_mtime_ns, set(tmp_path.iterdir())
    assert main(["info", pdf.name, "--json"]) == 0
    captured = capsys.readouterr()
    after = pdf.read_bytes(), pdf.stat().st_mtime_ns, set(tmp_path.iterdir())
    assert after == before, "info must not rewrite the PDF or create outputs"
    payload = json.loads(captured.out)
    assert payload["pages"] == 1
    assert payload["attachments"] == len(entries)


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
