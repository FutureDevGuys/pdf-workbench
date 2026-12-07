from __future__ import annotations

import pytest
from pypdf import PdfReader

from pdfworkbench.cli import main


def test_workbook_integers_and_optional_bookmark_levels_round_trip(pdf_factory, tmp_path):
    source = pdf_factory(tmp_path / "two pages.pdf", n_pages=2)
    csv_path = tmp_path / "bookmarks.csv"
    csv_path.write_text(
        "page,title,level\n"
        "1,Parent,0\n"
        "2.0,Child,1.0\n"
        "2,None,\n"
        "2,Omitted level\n"
        "1,Negative level,-3\n",
        encoding="utf-8",
    )
    output = tmp_path / "with bookmarks.pdf"

    assert main(["bookmarks", str(source), "--add-csv", str(csv_path), "-o", str(output)]) == 0

    reader = PdfReader(output)
    parent, children, blank, omitted, negative = reader.outline
    assert isinstance(children, list)
    child, = children
    nodes = [parent, child, blank, omitted, negative]
    assert [str(node.title) for node in nodes] == [
        "Parent", "Child", "None", "Omitted level", "Negative level"
    ]
    assert [reader.get_destination_page_number(node) + 1 for node in nodes] == [1, 2, 2, 2, 1]


@pytest.mark.parametrize(("fields", "clean", "bad", "column"), [
    ("title,page,level", "Parent,1,0", "Fractional page,2.9,0", "page"),
    ("title,page,level", "Parent,1,0", "Tiny fraction,2.000000000000000001,0", "page"),
    ("title,page,level", "Parent,1,0", "Infinite page,inf,0", "page"),
    ("title,page,level", "Parent,1,0", "Fractional level,2,1.9", "level"),
    ("title,page,level", "Parent,1,0", "Infinite level,2,-inf", "level"),
    ("title,page,level", "Parent,1,0", "Invalid level,2,unclear", "level"),
    ("page,level,title", "1,0,Parent", "2,0", "title"),
])
def test_invalid_bookmark_row_does_not_replace_existing_pdf(
    pdf_factory, tmp_path, capsys, fields, clean, bad, column,
):
    source = pdf_factory(tmp_path / "two pages.pdf", n_pages=2)
    output = pdf_factory(tmp_path / "existing.pdf", n_pages=1, label="KEEP")
    original = output.read_bytes()
    csv_path = tmp_path / "bookmarks.csv"
    csv_path.write_text(f"{fields}\n{clean}\n{bad}\n", encoding="utf-8")
    paths_before = set(tmp_path.iterdir())

    assert main([
        "bookmarks", str(source), "--add-csv", str(csv_path), "-o", str(output), "--overwrite"
    ]) == 1

    error = capsys.readouterr().err
    assert f"Bookmark CSV row 2: {column}" in error
    assert "Traceback" not in error
    assert output.read_bytes() == original
    assert set(tmp_path.iterdir()) == paths_before
