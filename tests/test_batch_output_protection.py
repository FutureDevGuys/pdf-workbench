"""Batch output names must protect every selected input and every generated result."""
import os

import pytest
from pypdf import PdfReader

from pdfworkbench.cli import main


def rotate(*paths, overwrite=False, folder=None):
    args = ["batch", "rotate", *map(str, paths), "-d", "90"]
    if folder is not None:
        args += ["-O", str(folder)]
    return main([*args, "--overwrite"] if overwrite else args)


def link(to, path, kind):
    try:
        if kind == "symlink":
            path.symlink_to(to)
        else:
            os.link(to, path)
    except (OSError, NotImplementedError) as exc:
        pytest.skip(f"{kind} unavailable: {exc}")


def test_generated_name_cannot_replace_selected_input_in_either_order(tmp_path, pdf_factory, capsys):
    first = pdf_factory(tmp_path / "one.pdf", 1)
    second = pdf_factory(tmp_path / "one_rotated.pdf", 2)
    old = tmp_path / "one_rotated_rotated.pdf"
    old.write_bytes(b"previous result")
    before = {p: p.read_bytes() for p in (first, second, old)}
    for inputs in ((first, second), (second, first)):
        assert rotate(*inputs, overwrite=True) == 1
        assert "input PDF" in capsys.readouterr().err
        assert {p: p.read_bytes() for p in tmp_path.iterdir()} == before

    # With no overwrite flag the two distinct inputs still get distinct results.
    assert rotate(first, second) == 0
    assert first.read_bytes() == before[first] and second.read_bytes() == before[second]
    assert len(PdfReader(tmp_path / "one_rotated_2.pdf").pages) == 1
    assert len(PdfReader(tmp_path / "one_rotated_rotated_2.pdf").pages) == 2


@pytest.mark.parametrize("kind", ["symlink", "hardlink"])
@pytest.mark.parametrize("aliases_input", [True, False], ids=["input", "output"])
def test_late_destination_alias_is_checked_before_first_write(
    tmp_path, pdf_factory, kind, aliases_input, capsys,
):
    first = pdf_factory(tmp_path / "a.pdf", 1)
    second = pdf_factory(tmp_path / "b.pdf", 2)
    prior = tmp_path / "a_rotated.pdf"
    prior.write_bytes(b"old result")
    late = tmp_path / "b_rotated.pdf"
    link(first if aliases_input else prior, late, kind)
    before = {p: p.read_bytes() for p in tmp_path.iterdir()}
    assert rotate(first, second, overwrite=True) == 1
    error = capsys.readouterr().err
    assert str(late) in error and str(first if aliases_input else prior) in error
    assert {p: p.read_bytes() for p in tmp_path.iterdir()} == before
    assert late.samefile(first if aliases_input else prior)


def test_matching_basenames_in_shared_folder(tmp_path, pdf_factory, capsys):
    left, right, out = [tmp_path / name for name in ("left", "right", "out")]
    for directory in (left, right, out):
        directory.mkdir()
    first = pdf_factory(left / "report.pdf", 1)
    second = pdf_factory(right / "report.pdf", 2)
    dest = out / "report_rotated.pdf"
    for existing in (False, True):
        if existing:
            dest.write_bytes(b"old result")
        assert rotate(first, second, folder=out, overwrite=True) == 1
        error = capsys.readouterr().err
        assert all(str(p) in error for p in (first, second, dest))
        if existing:
            assert dest.read_bytes() == b"old result"
        else:
            assert not dest.exists()

    assert rotate(first, second, folder=out) == 0
    assert dest.read_bytes() == b"old result"
    assert len(PdfReader(out / "report_rotated_2.pdf").pages) == 1
    assert len(PdfReader(out / "report_rotated_3.pdf").pages) == 2
    assert rotate(first, folder=out, overwrite=True) == 0
    assert len(PdfReader(dest).pages) == 1


def test_missing_selected_input_and_dangling_link_are_not_output_slots(tmp_path, pdf_factory, capsys):
    source = pdf_factory(tmp_path / "one.pdf", 2)
    missing = tmp_path / "one_rotated.pdf"
    dangling = tmp_path / "one_rotated_2.pdf"
    outside = tmp_path / "not-a-batch-output"
    link(outside, dangling, "symlink")
    assert rotate(source, missing) == 1
    assert "1/2 file(s) processed" in capsys.readouterr().out
    assert not missing.exists() and not outside.exists() and dangling.is_symlink()
    assert len(PdfReader(tmp_path / "one_rotated_3.pdf").pages) == 2


@pytest.mark.parametrize("overwrite", [False, True])
def test_mixed_invalid_inputs_still_allow_valid_result(tmp_path, pdf_factory, overwrite, capsys):
    source = pdf_factory(tmp_path / "good.pdf", 2)
    invalid = tmp_path / "bad.pdf"
    invalid.write_bytes(b"not a PDF")
    assert rotate(tmp_path / "missing.pdf", invalid, source, overwrite=overwrite) == 1
    assert "1/3 file(s) processed" in capsys.readouterr().out
    assert len(PdfReader(tmp_path / "good_rotated.pdf").pages) == 2
    assert not (tmp_path / "bad_rotated.pdf").exists()
