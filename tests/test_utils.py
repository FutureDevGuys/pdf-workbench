from pathlib import Path

import pytest

from pdfworkbench.errors import WorkbenchError
from pdfworkbench.utils import (
    clean_path_text,
    discover_supported_files,
    human_size,
    is_yes_value,
    looks_like_generated_output,
    natural_sort_key,
    parse_kv_pairs,
    parse_margins,
    resolve_page_size,
    safe_path,
    safe_pdf,
)


def test_natural_sort_numeric_runs():
    names = ["010_b.pdf", "2_a.pdf", "001_x.pdf", "no_number.pdf", "2_b.pdf"]
    ordered = sorted((Path(n) for n in names), key=natural_sort_key)
    assert [p.name for p in ordered] == [
        "001_x.pdf", "2_a.pdf", "2_b.pdf", "010_b.pdf", "no_number.pdf"]


@pytest.mark.parametrize("name,expected", [
    ("report_combined.pdf", True),
    ("report_merged.pdf", True),
    ("report_watermarked.pdf", True),
    ("report_encrypted.pdf", True),
    ("scan_part03.pdf", True),
    ("scan_partial.pdf", False),
    ("plain_report.pdf", False),
    ("combined_report.pdf", False),  # suffix must be at the end
])
def test_generated_output_detection(tmp_path, name, expected):
    assert looks_like_generated_output(tmp_path / name) is expected


def test_generated_detection_via_audit_sibling(tmp_path):
    pdf = tmp_path / "packet.pdf"
    pdf.touch()
    assert not looks_like_generated_output(pdf)
    (tmp_path / "packet_audit.csv").touch()
    assert looks_like_generated_output(pdf)


def test_safe_path_autonumbers(tmp_path):
    target = tmp_path / "out.pdf"
    target.write_bytes(b"x")
    assert safe_pdf(target) == tmp_path / "out_2.pdf"
    (tmp_path / "out_2.pdf").write_bytes(b"x")
    assert safe_pdf(target) == tmp_path / "out_3.pdf"
    assert safe_pdf(target, overwrite=True) == target


def test_safe_path_fixes_suffix(tmp_path):
    assert safe_path(tmp_path / "out.txt", ".pdf") == tmp_path / "out.pdf"


def test_discover_excludes_generated_and_unsupported(tmp_path):
    (tmp_path / "001_a.pdf").write_bytes(b"x")
    (tmp_path / "002_b_combined.pdf").write_bytes(b"x")
    (tmp_path / "notes.txt").write_text("hi")
    (tmp_path / "~$lock.pdf").write_bytes(b"x")
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "003_c.png").write_bytes(b"x")
    flat = discover_supported_files(tmp_path)
    assert [p.name for p in flat] == ["001_a.pdf"]
    rec = discover_supported_files(tmp_path, recursive=True)
    assert [p.name for p in rec] == ["001_a.pdf", "003_c.png"]
    inc = discover_supported_files(tmp_path, include_generated=True)
    assert [p.name for p in inc] == ["001_a.pdf", "002_b_combined.pdf"]


def test_discover_missing_folder():
    with pytest.raises(WorkbenchError):
        discover_supported_files(Path("/nonexistent/folder/xyz"))


@pytest.mark.parametrize("value,expected", [
    ("yes", True), ("y", True), ("1", True), ("anything", True), ("True", True),
    ("", False), ("no", False), ("N", False), ("false", False), ("0", False),
    ("skip", False), ("x", False), ("EXCLUDE", False),
])
def test_is_yes_value(value, expected):
    assert is_yes_value(value) is expected


def test_parse_kv_pairs():
    assert parse_kv_pairs(["a=1", "b=x=y"]) == {"a": "1", "b": "x=y"}
    assert parse_kv_pairs(None) == {}
    with pytest.raises(WorkbenchError):
        parse_kv_pairs(["novalue"])
    with pytest.raises(WorkbenchError):
        parse_kv_pairs(["=v"])


def test_clean_path_text():
    assert clean_path_text('  "C:\\docs\\a.pdf"  ') == "C:\\docs\\a.pdf"
    assert clean_path_text("'/tmp/x.pdf'") == "/tmp/x.pdf"


def test_human_size():
    assert human_size(500) == "500 B"
    assert human_size(2048) == "2.0 KB"
    assert human_size(5 * 1024 * 1024) == "5.0 MB"


def test_parse_margins():
    assert parse_margins("0.5") == (36.0, 36.0, 36.0, 36.0)
    assert parse_margins("1,0.5,0.25,0") == (72.0, 36.0, 18.0, 0.0)
    with pytest.raises(WorkbenchError):
        parse_margins("1,2")
    with pytest.raises(WorkbenchError):
        parse_margins("abc")
    with pytest.raises(WorkbenchError):
        parse_margins("-1")


def test_resolve_page_size():
    assert resolve_page_size("Letter") == (612.0, 792.0)
    with pytest.raises(WorkbenchError):
        resolve_page_size("b5")
