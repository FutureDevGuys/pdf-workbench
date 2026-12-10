"""Distinguish an omitted split selector from explicit empty group input."""
import os
import subprocess
import sys
from pathlib import Path

import PIL
import pypdf
import pytest
import reportlab
from pypdf import PdfReader, PdfWriter

import pdfworkbench
from pdfworkbench.errors import WorkbenchError
from pdfworkbench.operations import split_pdf

EMPTY_GROUPS = [
    pytest.param("", id="empty"),
    pytest.param(" \t ", id="whitespace"),
    pytest.param(" ; ; ", id="separators-only"),
]


@pytest.fixture
def split_source(tmp_path):
    source = tmp_path / "source.pdf"
    writer = PdfWriter()
    for width in (101, 102, 103, 104):
        writer.add_blank_page(width=width, height=200)
    writer.add_outline_item(title="Alpha", page_number=0)
    writer.add_outline_item(title="Beta", page_number=2)
    with source.open("wb") as stream:
        writer.write(stream)
    original = source.read_bytes(), source.stat().st_mtime_ns
    yield source
    assert (source.read_bytes(), source.stat().st_mtime_ns) == original


def split_cli_environment(root):
    # Reuse these exact packages, in the parent's order, without loading .pth
    # files that could point at another PDF Workbench checkout.
    package_roots = {Path(module.__file__).resolve().parents[1]
                     for module in (pdfworkbench, pypdf, PIL, reportlab)}
    ordered = [path for entry in sys.path if (path := Path(entry).resolve()) in package_roots]
    ordered = dict.fromkeys([*ordered, *sorted(package_roots)])
    env = {
        "HOME": str(root), "USERPROFILE": str(root), "PATH": str(root),
        "TMPDIR": str(root), "TMP": str(root), "TEMP": str(root),
        "PDF_WORKBENCH_CONFIG": str(root / "no-config.json"),
        "PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONPATH": os.pathsep.join(map(str, ordered)),
    }
    if "SystemRoot" in os.environ:
        env["SystemRoot"] = os.environ["SystemRoot"]
    return env


def run_split(source, destination, *options):
    root = source.parent
    return subprocess.run(
        [sys.executable, "-S", "-m", "pdfworkbench", "split", str(source),
         "-O", str(destination), *options],
        cwd=root, env=split_cli_environment(root), stdin=subprocess.DEVNULL,
        capture_output=True, text=True, timeout=15,
    )


@pytest.mark.parametrize("groups", EMPTY_GROUPS)
def test_split_cli_rejects_explicit_empty_groups(split_source, tmp_path, groups):
    destination = tmp_path / "parts"
    result = run_split(split_source, destination, "--groups", groups)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "Split groups cannot be blank" in result.stderr
    assert "Created" not in result.stdout
    assert not list(destination.glob("*.pdf"))


@pytest.mark.parametrize("groups", EMPTY_GROUPS)
def test_split_api_rejects_explicit_empty_groups(split_source, tmp_path, groups):
    destination = tmp_path / "parts"
    with pytest.raises(WorkbenchError, match="Split groups cannot be blank"):
        split_pdf(split_source, destination, groups=groups)
    assert not list(destination.glob("*.pdf"))


@pytest.mark.parametrize(("mode", "existing_name"), [
    pytest.param(("--every", "2"), "source_part01.pdf", id="every"),
    pytest.param(("--by-bookmarks",), "01_Alpha.pdf", id="by-bookmarks"),
])
def test_split_cli_empty_groups_conflict_without_overwriting_outputs(
    split_source, tmp_path, mode, existing_name,
):
    destination = tmp_path / "parts"
    destination.mkdir()
    existing = destination / existing_name
    existing.write_bytes(split_source.read_bytes())
    original = existing.read_bytes(), existing.stat().st_mtime_ns
    result = run_split(split_source, destination, "--groups", "", *mode, "--overwrite")
    assert result.returncode == 1, result.stdout + result.stderr
    assert "Choose only one of --groups, --every" in result.stderr
    assert set(destination.iterdir()) == {existing}
    assert (existing.read_bytes(), existing.stat().st_mtime_ns) == original


@pytest.mark.parametrize(("options", "expected"), [
    pytest.param((), [[101], [102], [103], [104]], id="omitted"),
    pytest.param(("--groups", " ; 2-3 ; ; last-1,!2 ; "),
                 [[102, 103], [104, 103, 101]], id="explicit"),
])
def test_split_cli_preserves_default_and_valid_group_order(split_source, tmp_path, options, expected):
    destination = tmp_path / "parts"
    result = run_split(split_source, destination, *options)
    assert result.returncode == 0, result.stdout + result.stderr
    assert [
        [int(page.mediabox.width) for page in PdfReader(str(part)).pages]
        for part in sorted(destination.glob("*.pdf"))
    ] == expected
