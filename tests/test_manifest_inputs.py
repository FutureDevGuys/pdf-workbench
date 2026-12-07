"""Spreadsheet values should not silently change which pages are assembled."""
import csv

import pytest
from pypdf import PdfReader

from pdfworkbench.cli import main
from pdfworkbench.manifest import MANIFEST_FIELDS


def _write_manifest(path, rows):
    with path.open("w", newline="", encoding="utf-8-sig") as stream:
        csv.writer(stream).writerows([MANIFEST_FIELDS, *rows])


@pytest.mark.parametrize(
    ("invalid_cells", "column", "problem"),
    [
        ({"source_page": "1.9"}, "source_page", "whole number"),
        ({"source_page": "_2"}, "source_page", "whole number"),
        ({"rotation": "90__"}, "rotation", "whole number"),
        ({"source_page": "1.0000000000000000001"}, "source_page", "whole number"),
        ({"rotation": "90.9"}, "rotation", "whole number"),
        ({"rotation": "nan"}, "rotation", "whole number"),
        ({"rotation": "91"}, "rotation", "90"),
        ({"source_page": "inf"}, "source_page", "whole number"),
        ({"source_page": "1e100000"}, "source_page", "too large"),
        (None, "source_file", "missing"),
    ],
)
def test_bad_included_cell_reports_original_row_and_keeps_previous_packet(
    tmp_path, pdf_factory, capsys, invalid_cells, column, problem
):
    source = pdf_factory(tmp_path / "source.pdf", 2, "SOURCE")
    saved = tmp_path / "packet.pdf"
    audit = tmp_path / "packet_audit.csv"
    manifest = tmp_path / "manifest.csv"
    _write_manifest(manifest, [[20, "yes", source.name, "pdf", "1", "0", "prior packet"]])
    argv = ["build", str(manifest), "-o", str(saved)]
    assert main(argv) == 0
    snapshots = {p: p.read_bytes() for p in (saved, audit)}
    entries = set(tmp_path.iterdir())
    capsys.readouterr()

    if invalid_cells is None:
        invalid = [10, "yes"]
    else:
        row = dict(zip(MANIFEST_FIELDS, [10, "yes", source.name, "pdf", "2", "90", ""]))
        row.update(invalid_cells)
        invalid = [row[field] for field in MANIFEST_FIELDS]
    _write_manifest(manifest, [
        [20, "yes", source.name, "pdf", "2", "0", "new packet"],
        [5, "no"],  # Ignored, even though the source columns are absent.
        invalid,
    ])

    assert main(argv + ["--sort-by-order", "--overwrite"]) == 1
    error = capsys.readouterr().err
    assert f"Manifest row 4: {column}" in error and problem in error
    assert "Traceback" not in error
    assert {p: p.read_bytes() for p in snapshots} == snapshots
    assert set(tmp_path.iterdir()) == entries


def test_whole_spreadsheet_cells_exclusion_rotation_and_audit(tmp_path, pdf_factory):
    source = pdf_factory(tmp_path / "source.pdf", 2, "SOURCE")
    manifest = tmp_path / "manifest.csv"
    saved = tmp_path / "packet.pdf"
    _write_manifest(manifest, [
        [20, "yes", source.name, "pdf", "1.0", "-90.0", "retained note"],
        [1, "no", "", "", "", "", ""],
        [3, "no"],
        [10, "yes", source.name, "", "2.0", "450.0"],  # Optional note omitted.
    ])

    assert main(["build", str(manifest), "-o", str(saved), "--sort-by-order"]) == 0
    first, second = PdfReader(saved).pages
    assert "SOURCE_P2" in first.extract_text() and first.rotation == 90
    assert "SOURCE_P1" in second.extract_text() and second.rotation == 270
    with (tmp_path / "packet_audit.csv").open(newline="", encoding="utf-8-sig") as stream:
        records = list(csv.DictReader(stream))
    assert [(r["source_page"], r["rotation"], r["note"]) for r in records] == [
        ("2", "90", ""), ("1", "270", "retained note"),
    ]


@pytest.mark.parametrize(("note", "line"), [("single line", 4), ("line one\nline two", 5)])
def test_bad_cell_reports_ending_csv_line_after_blank_record(
    tmp_path, pdf_factory, capsys, note, line
):
    source = pdf_factory(tmp_path / "source.pdf", 2, "SOURCE")
    manifest = tmp_path / "manifest.csv"
    _write_manifest(manifest, [
        [1, "no"],
        [],  # csv.DictReader skips a naked blank line; it still affects location.
        [2, "yes", source.name, "pdf", "1.9", "0", note],
    ])
    assert main(["build", str(manifest)]) == 1
    assert f"Manifest row {line}: source_page" in capsys.readouterr().err
