import csv

import pytest
from conftest import ASSET_PAGE_COUNT
from helpers import npages, page_text
from pypdf import PdfReader

from pdfworkbench.errors import WorkbenchError
from pdfworkbench.manifest import build_from_manifest, create_manifest, load_manifest_rows


@pytest.fixture()
def manifest_csv(assets, tmp_path):
    return create_manifest(assets, tmp_path / "manifest.csv")


def read_rows(path):
    with path.open(encoding="utf-8-sig") as fh:
        return list(csv.DictReader(fh))


def write_rows(path, rows):
    with path.open("w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)


def test_create_manifest_one_row_per_page(manifest_csv):
    rows = read_rows(manifest_csv)
    assert len(rows) == ASSET_PAGE_COUNT
    assert rows[0]["source_file"].endswith("001_invoice.pdf")
    assert rows[0]["include"] == "yes"
    assert {r["source_type"] for r in rows} == {"pdf", "image"}


def test_build_unedited_matches_combine(manifest_csv, tmp_path):
    out, audit = build_from_manifest(manifest_csv, tmp_path / "built.pdf")
    assert npages(out) == ASSET_PAGE_COUNT
    assert audit is not None and audit.exists()


def test_build_respects_excel_style_edits(manifest_csv, tmp_path):
    rows = read_rows(manifest_csv)
    # keep only the receipt pages, reversed, with page 1 rotated
    receipt = [dict(r) for r in rows if "receipt" in r["source_file"]]
    receipt.reverse()
    receipt[2]["rotation"] = "90"  # original receipt page 1
    excluded = dict(rows[0], include="no")
    write_rows(manifest_csv, [excluded] + receipt)
    out, _ = build_from_manifest(manifest_csv, tmp_path / "edited.pdf")
    assert npages(out) == 3
    assert "RECEIPT_P3" in page_text(out, 0)
    assert PdfReader(str(out)).pages[2].rotation == 90


def test_build_sort_by_order(manifest_csv, tmp_path):
    rows = read_rows(manifest_csv)
    invoice = [r for r in rows if "invoice" in r["source_file"]]
    for i, r in enumerate(invoice):
        r["order"] = str(100 - i)  # reverse via order column
    write_rows(manifest_csv, invoice)
    out, _ = build_from_manifest(manifest_csv, tmp_path / "o.pdf", sort_by_order=True)
    assert "INVOICE_P5" in page_text(out, 0)
    # without the flag, row order wins
    out2, _ = build_from_manifest(manifest_csv, tmp_path / "o2.pdf", sort_by_order=False)
    assert "INVOICE_P1" in page_text(out2, 0)


def test_manifest_missing_column(tmp_path):
    bad = tmp_path / "bad.csv"
    bad.write_text("include,source_file\nyes,a.pdf\n", encoding="utf-8")
    with pytest.raises(WorkbenchError, match="missing required column"):
        load_manifest_rows(bad)


def test_manifest_missing_file(tmp_path):
    with pytest.raises(WorkbenchError, match="not found"):
        load_manifest_rows(tmp_path / "ghost.csv")


def test_manifest_empty(tmp_path):
    empty = tmp_path / "empty.csv"
    empty.write_text("", encoding="utf-8")
    with pytest.raises(WorkbenchError, match="empty"):
        load_manifest_rows(empty)


def test_build_bad_source_page(manifest_csv, tmp_path):
    rows = read_rows(manifest_csv)
    rows[0]["source_page"] = "banana"
    write_rows(manifest_csv, rows)
    with pytest.raises(WorkbenchError, match="source_page must be a finite whole number"):
        build_from_manifest(manifest_csv, tmp_path / "x.pdf")


def test_build_missing_source(manifest_csv, tmp_path):
    rows = read_rows(manifest_csv)
    rows[0]["source_file"] = "does_not_exist.pdf"
    write_rows(manifest_csv, rows)
    with pytest.raises(WorkbenchError, match="source not found"):
        build_from_manifest(manifest_csv, tmp_path / "x.pdf")


def test_build_all_excluded(manifest_csv, tmp_path):
    rows = read_rows(manifest_csv)
    for r in rows:
        r["include"] = "no"
    write_rows(manifest_csv, rows)
    with pytest.raises(WorkbenchError):
        build_from_manifest(manifest_csv, tmp_path / "x.pdf")


def test_create_manifest_empty_folder(tmp_path):
    (tmp_path / "empty").mkdir()
    with pytest.raises(WorkbenchError, match="No supported files"):
        create_manifest(tmp_path / "empty", tmp_path / "m.csv")
