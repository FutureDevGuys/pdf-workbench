import json
import subprocess
import sys

import pytest
from PIL import Image


def run_compare(first, second, *args):
    return subprocess.run(
        [sys.executable, "-m", "pdfworkbench", "compare", str(first), str(second), *args],
        capture_output=True, text=True, check=False,
    )


def test_compare_visual_returns_one_json_object_and_written_overlay(pdf_factory, tmp_path):
    pytest.importorskip("pypdfium2", reason="optional render dependency")
    first = pdf_factory(tmp_path / "before.pdf", n_pages=1, label="OLD")
    second = pdf_factory(tmp_path / "after.pdf", n_pages=1, label="NEW")
    folder = tmp_path / "diffs"
    folder.mkdir()
    existing = folder / "diff_page001.png"
    existing.write_bytes(b"previous overlay")

    proc = run_compare(first, second, "--json", "--visual", "-O", str(folder))
    assert proc.returncode == 1
    assert proc.stderr == ""
    payload = json.loads(proc.stdout)
    assert payload["differing_pages"] == [1]
    assert payload["identical"] is False
    assert "NEW_P1" in payload["diffs"]["1"]
    overlay = folder / "diff_page001_2.png"
    assert payload.pop("visual_outputs") == [str(overlay)]
    assert existing.read_bytes() == b"previous overlay"
    with Image.open(overlay) as diff:
        assert diff.format == "PNG"
        assert diff.size == (612, 792)

    plain = run_compare(first, second, "--json")
    assert plain.returncode == 1
    assert json.loads(plain.stdout) == payload


def test_compare_visual_page_count_difference_has_no_overlays(invoice_pdf, pdf_factory, tmp_path):
    pytest.importorskip("pypdfium2", reason="optional render dependency")
    prefix = pdf_factory(tmp_path / "prefix.pdf", n_pages=2, label="INVOICE")
    folder = tmp_path / "diffs"
    proc = run_compare(prefix, invoice_pdf, "--json", "--visual", "-O", str(folder))
    assert proc.returncode == 1
    payload = json.loads(proc.stdout)
    assert payload["pages_first"] == 2
    assert payload["pages_second"] == 5
    assert payload["identical"] is False
    assert payload["differing_pages"] == []
    assert payload["diffs"] == {}
    assert payload["visual_outputs"] == []
    assert not folder.exists()


def test_compare_visual_identical_documents_have_no_overlays(invoice_pdf, tmp_path):
    copy = tmp_path / "copy.pdf"
    copy.write_bytes(invoice_pdf.read_bytes())
    folder = tmp_path / "diffs"
    proc = run_compare(invoice_pdf, copy, "--json", "--visual", "-O", str(folder))
    assert proc.returncode == 0
    payload = json.loads(proc.stdout)
    assert payload["identical"] is True
    assert payload["differing_pages"] == []
    assert payload["visual_outputs"] == []
    assert not folder.exists()
