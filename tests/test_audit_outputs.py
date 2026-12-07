"""Audit CSVs are distinct records even when the primary PDF is replaced."""
import codecs
import csv

import pytest
from helpers import npages, page_text

from pdfworkbench.audit import AuditRow, write_audit_csv
from pdfworkbench.cli import main


def read_audit(path):
    assert path.read_bytes().startswith(codecs.BOM_UTF8)
    with path.open(newline="", encoding="utf-8-sig") as stream:
        reader = csv.DictReader(stream)
        assert reader.fieldnames == [
            "timestamp", "action", "output_pdf", "output_page", "source_file",
            "source_page", "source_type", "rotation", "note",
        ]
        return list(reader)


def test_extract_then_merge_with_overwrite_preserves_audit_history(
    tmp_path, invoice_pdf, receipt_pdf, capsys
):
    pdf = tmp_path / "packet.pdf"
    original = tmp_path / "packet_audit.csv"
    original.write_bytes(b"page,source\r\n1,previous packet\r\n")

    assert main(["extract", str(invoice_pdf), "-p", "3", "-o", str(pdf)]) == 0
    first = tmp_path / "packet_audit_2.csv"
    assert f"Audit log: {first}" in capsys.readouterr().out.splitlines()
    assert "INVOICE_P3" in page_text(pdf, 0)
    first_bytes = first.read_bytes()
    (row,) = read_audit(first)
    assert (row["action"], row["output_pdf"], row["source_file"], row["source_page"]) == (
        "extract-reorder", str(pdf.resolve()), str(invoice_pdf.resolve()), "3",
    )

    assert main(["merge", str(receipt_pdf), str(invoice_pdf), "-o", str(pdf), "--overwrite"]) == 0
    second = tmp_path / "packet_audit_3.csv"
    assert f"Audit log: {second}" in capsys.readouterr().out.splitlines()
    assert npages(pdf) == 8 and "RECEIPT_P1" in page_text(pdf, 0)
    rows = read_audit(second)
    assert [row["output_page"] for row in rows] == list(map(str, range(1, 9)))
    assert {row["action"] for row in rows} == {"merge"}
    assert {row["output_pdf"] for row in rows} == {str(pdf.resolve())}
    assert rows[0]["source_file"] == str(receipt_pdf.resolve())
    assert rows[-1]["source_page"] == "5"
    assert original.read_bytes() == b"page,source\r\n1,previous packet\r\n"
    assert first.read_bytes() == first_bytes


def test_audit_uses_actual_numbered_pdf_name(tmp_path, invoice_pdf, capsys):
    requested = tmp_path / "selection.pdf"
    assert main(["extract", str(invoice_pdf), "-p", "1", "-o", str(requested)]) == 0
    original = tmp_path / "selection_audit.csv"
    old_record = original.read_bytes()
    occupied = tmp_path / "selection_2_audit.csv"
    occupied.write_bytes(old_record)

    assert main(["extract", str(invoice_pdf), "-p", "2", "-o", str(requested)]) == 0
    pdf = tmp_path / "selection_2.pdf"
    audit = tmp_path / "selection_2_audit_2.csv"
    assert f"Audit log: {audit}" in capsys.readouterr().out.splitlines()
    assert "INVOICE_P2" in page_text(pdf, 0)
    (row,) = read_audit(audit)
    assert row["output_pdf"] == str(pdf.resolve())
    assert occupied.read_bytes() == original.read_bytes() == old_record


def test_failed_audit_does_not_leave_partial_or_erase_history(tmp_path, monkeypatch):
    pdf = tmp_path / "packet.pdf"
    row = AuditRow(1, "source.pdf", "1", "pdf")
    original = write_audit_csv(pdf, [row], "extract-reorder")
    old_record = original.read_bytes()

    # DictWriter.writerow writes each audit row individually; writeheader also
    # uses it, so inject failure after writing real content.
    original_writerow = csv.DictWriter.writerow

    def fail_after_header(self, data):
        if data.get("output_page") != "output_page":
            raise OSError("failed to write the audit")
        return original_writerow(self, data)

    monkeypatch.setattr(csv.DictWriter, "writerow", fail_after_header)
    with pytest.raises(OSError, match="failed to write the audit"):
        write_audit_csv(pdf, [row], "merge")
    assert original.read_bytes() == old_record
    assert sorted(tmp_path.iterdir()) == [original]
