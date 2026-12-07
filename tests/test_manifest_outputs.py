"""End-to-end manifest creation preserves the operator's editable input."""
import codecs
import csv
import os
import stat
from pathlib import Path

import pytest
from helpers import npages, page_text

from pdfworkbench import manifest
from pdfworkbench.cli import main


@pytest.fixture
def editable_manifest(tmp_path, pdf_factory):
    inputs = tmp_path / "inputs"
    inputs.mkdir()
    pdf_factory(inputs / "01 First.pdf", 2, "FIRST")
    pdf_factory(inputs / "02 Résumé, v2.pdf", 1, "SECOND")
    first, second = sorted(inputs.glob("*.pdf"))
    output = tmp_path / "selected.csv"
    argv = ["manifest", str(inputs), "-o", str(output)]
    assert main(argv) == 0

    # Simulate an operator's spreadsheet edits: keep just the second
    # document's first page and include a non-ASCII note.
    retained = dict(
        manifest.load_manifest_rows(output)[2], order="8", rotation="90", note="Révisé, à garder"
    )
    with output.open("w", newline="", encoding="utf-8-sig") as stream:
        writer = csv.DictWriter(stream, manifest.MANIFEST_FIELDS)
        writer.writeheader()
        writer.writerow(retained)
    return first, second, output, argv


@pytest.mark.parametrize("overwrite", [False, True])
def test_manifest_cancelled_after_first_source_keeps_prior_edit(
    editable_manifest, monkeypatch, overwrite
):
    first, second, output, argv = editable_manifest
    before = output.read_bytes()
    entries = set(output.parent.iterdir())
    count = manifest.count_source_pages
    seen = []

    def interrupt_second(path, *args, **kwargs):
        seen.append(path)
        if path == second:
            raise KeyboardInterrupt
        return count(path, *args, **kwargs)

    monkeypatch.setattr(manifest, "count_source_pages", interrupt_second)
    assert main(argv + (["--overwrite"] if overwrite else [])) == 130
    assert seen == [first, second]
    assert output.read_bytes() == before
    assert set(output.parent.iterdir()) == entries
    assert manifest.load_manifest_rows(output)[0]["note"] == "Révisé, à garder"

    built = output.with_name("built-from-edits.pdf")
    assert main(["build", str(output), "-o", str(built), "--no-audit"]) == 0
    assert npages(built) == 1
    assert "SECOND_P1" in page_text(built, 0)


def test_manifest_csv_write_error_preserves_previous_version(editable_manifest, monkeypatch):
    _, _, output, argv = editable_manifest
    before = output.read_bytes()
    entries = set(output.parent.iterdir())
    real_writerow = csv.DictWriter.writerow

    def fail_on_second_page(self, row):
        if row.get("source_page") == 2:
            raise OSError("simulated CSV write failure")
        return real_writerow(self, row)

    monkeypatch.setattr(csv.DictWriter, "writerow", fail_on_second_page)
    with pytest.raises(OSError, match="simulated CSV write failure"):
        main(argv + ["--overwrite"])
    assert output.read_bytes() == before
    assert set(output.parent.iterdir()) == entries


def test_manifest_repeated_exports_number_and_overwrite_works(
    editable_manifest, capsys
):
    first, second, output, argv = editable_manifest
    original = output.read_bytes()
    capsys.readouterr()

    for number in (2, 3):
        assert main(argv) == 0
        numbered = output.with_name(f"selected_{number}.csv")
        assert f"Created manifest: {numbered}" in capsys.readouterr().out.splitlines()
        assert numbered.read_bytes().startswith(codecs.BOM_UTF8)
        assert output.read_bytes() == original
        rows = manifest.load_manifest_rows(numbered)
        assert [r["source_file"] for r in rows] == [
            str(first.relative_to(output.parent)),
            str(first.relative_to(output.parent)),
            str(second.relative_to(output.parent)),
        ]
        assert [r["source_page"] for r in rows] == ["1", "2", "1"]
        assert all(not r["note"] for r in rows)

    if os.name == "posix":
        output.chmod(0o640)
    assert main(argv + ["--overwrite"]) == 0
    assert f"Created manifest: {output}" in capsys.readouterr().out.splitlines()
    assert output.read_bytes() == numbered.read_bytes()
    if os.name == "posix":
        assert stat.S_IMODE(output.stat().st_mode) == 0o640
    assert sorted(p.name for p in output.parent.glob("*.csv")) == [
        "selected.csv", "selected_2.csv", "selected_3.csv",
    ]


@pytest.mark.parametrize("overwrite", [False, True])
def test_manifest_publish_failure_cleans_up_stage_and_reservation(
    editable_manifest, monkeypatch, overwrite
):
    _, _, output, argv = editable_manifest
    before = output.read_bytes()
    entries = set(output.parent.iterdir())
    expected_output = output if overwrite else output.with_stem("selected_2")

    def fail_replace(staged, destination):
        assert destination == expected_output
        assert staged.read_bytes().startswith(codecs.BOM_UTF8)
        assert len(manifest.load_manifest_rows(staged)) == 3
        if not overwrite:
            assert expected_output.read_bytes() == b""
        raise OSError("simulated manifest publication failure")

    monkeypatch.setattr(Path, "replace", fail_replace)
    with pytest.raises(OSError, match="simulated manifest publication failure"):
        main(argv + (["--overwrite"] if overwrite else []))
    assert output.read_bytes() == before
    assert set(output.parent.iterdir()) == entries


@pytest.mark.parametrize("permission_error", [False, True])
def test_manifest_default_skips_occupied_numbered_name(
    editable_manifest, monkeypatch, permission_error
):
    _, _, output, argv = editable_manifest
    occupied = output.with_stem("selected_2")
    occupied.mkdir()
    if permission_error:
        real_open = Path.open

        def directory_access_denied(path, mode="r", *args, **kwargs):
            if path == occupied and mode == "xb":
                raise PermissionError("simulated occupied directory on Windows")
            return real_open(path, mode, *args, **kwargs)

        monkeypatch.setattr(Path, "open", directory_access_denied)

    assert main(argv) == 0
    assert occupied.is_dir()
    assert output.with_stem("selected_3").is_file()
