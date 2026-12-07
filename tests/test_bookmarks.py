import pytest

from pdfworkbench.bookmarks import add_bookmarks, list_bookmarks, read_bookmarks_csv
from pdfworkbench.errors import WorkbenchError
from pdfworkbench.operations import combine_files
from pdfworkbench.utils import discover_supported_files


def test_list_bookmarks_from_combine(assets, tmp_path):
    files = discover_supported_files(assets)
    out, _ = combine_files(files, tmp_path / "c.pdf", audit=False)
    entries = list_bookmarks(out)
    assert [title for _l, title, _p in entries] == [f.stem for f in files]
    assert entries[0] == (0, "001_invoice", 1)
    assert entries[1] == (0, "002_receipt", 6)


def test_list_bookmarks_none(invoice_pdf):
    assert list_bookmarks(invoice_pdf) == []


def test_add_bookmarks_nested(invoice_pdf, tmp_path):
    entries = [(0, "Chapter 1", 1), (1, "Section 1.1", 2), (1, "Section 1.2", 3),
               (0, "Chapter 2", 4)]
    out = add_bookmarks(invoice_pdf, tmp_path / "bm.pdf", entries)
    listed = list_bookmarks(out)
    assert listed == entries


def test_add_bookmark_page_out_of_range(invoice_pdf, tmp_path):
    with pytest.raises(WorkbenchError, match="outside"):
        add_bookmarks(invoice_pdf, tmp_path / "x.pdf", [(0, "Bad", 99)])


def test_read_bookmarks_csv(tmp_path):
    csv_path = tmp_path / "bm.csv"
    csv_path.write_text("title,page,level\nIntro,1,0\nDetails,2,1\n", encoding="utf-8")
    assert read_bookmarks_csv(csv_path) == [(0, "Intro", 1), (1, "Details", 2)]


def test_read_bookmarks_csv_optional_level(tmp_path):
    csv_path = tmp_path / "bm.csv"
    csv_path.write_text("title,page\nOnly,3\n", encoding="utf-8")
    assert read_bookmarks_csv(csv_path) == [(0, "Only", 3)]


def test_read_bookmarks_csv_errors(tmp_path):
    missing_col = tmp_path / "a.csv"
    missing_col.write_text("title\nX\n", encoding="utf-8")
    with pytest.raises(WorkbenchError, match="missing column"):
        read_bookmarks_csv(missing_col)
    bad_page = tmp_path / "b.csv"
    bad_page.write_text("title,page\nX,abc\n", encoding="utf-8")
    with pytest.raises(WorkbenchError, match="page must be a finite whole number"):
        read_bookmarks_csv(bad_page)
    blank_title = tmp_path / "c.csv"
    blank_title.write_text("title,page\n,1\n", encoding="utf-8")
    with pytest.raises(WorkbenchError, match="title is blank"):
        read_bookmarks_csv(blank_title)
    with pytest.raises(WorkbenchError, match="not found"):
        read_bookmarks_csv(tmp_path / "ghost.csv")
