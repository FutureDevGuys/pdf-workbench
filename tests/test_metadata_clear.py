"""Exercise Document Info clearing through the real CLI with synthetic PDFs."""
import os
import re
import subprocess
import sys
from pathlib import Path

import pypdf
import pytest
from pypdf import PdfReader, PdfWriter

import pdfworkbench
from pdfworkbench import docinfo
from pdfworkbench.errors import WorkbenchError

STAMPED = {"/Producer", "/CreationDate"}


@pytest.fixture
def source_with_metadata(tmp_path, pdf_factory):
    pages = pdf_factory(tmp_path / "pages.pdf", n_pages=2, label="METADATA_CLEAR")
    writer = PdfWriter(clone_from=PdfReader(str(pages)))
    writer.pages[1].rotate(90)
    writer.add_metadata({
        "/Title": "Old title",
        "/Author": "Synthetic author",
        "/Company": "Synthetic custom Info value",
        "/Producer": "Previous producer",
        "/CreationDate": "D:20000101000000",
    })
    source = tmp_path / "source.pdf"
    with source.open("wb") as stream:
        writer.write(stream)
    return source


@pytest.mark.parametrize(("options", "clear", "title"), [
    pytest.param(("--clear", "--set", "title=New"), True, "New", id="clear-and-set"),
    pytest.param(("--clear",), True, None, id="clear-without-replacement"),
    pytest.param(("--set", "title=New"), False, "New", id="update-preserves-info"),
])
def test_meta_cli_clears_only_info_before_applying_updates(source_with_metadata, tmp_path,
                                                         options, clear, title):
    source = source_with_metadata
    source_bytes = source.read_bytes()
    original = PdfReader(str(source))
    original_info = dict(original.metadata)
    output = tmp_path / "out.pdf"

    # Use the same app and pypdf as the parent test, even when testing the
    # supported minimum pypdf version via a separate source path.
    env = {"HOME": str(tmp_path), "USERPROFILE": str(tmp_path), "PATH": os.defpath,
           "PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1",
           "PYTHONPATH": os.pathsep.join(str(Path(module.__file__).resolve().parents[1])
                                         for module in (pypdf, pdfworkbench))}
    if "SystemRoot" in os.environ:
        env["SystemRoot"] = os.environ["SystemRoot"]
    run = subprocess.run(
        [sys.executable, "-m", "pdfworkbench", "meta", str(source), *options, "-o", str(output)],
        cwd=tmp_path, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=15,
    )
    assert run.returncode == 0, run.stdout + run.stderr
    assert source.read_bytes() == source_bytes

    reader = PdfReader(str(output))
    assert [(page.extract_text(), tuple(page.mediabox), page.rotation) for page in reader.pages] == [
        (page.extract_text(), tuple(page.mediabox), page.rotation) for page in original.pages
    ]

    expected = {} if clear else {key: value for key, value in original_info.items() if key not in STAMPED}
    if title is not None:
        expected["/Title"] = title
    info = dict(reader.metadata)
    assert {key: value for key, value in info.items() if key not in STAMPED} == expected
    assert info["/Producer"].startswith("PDF Workbench ")
    assert re.fullmatch(r"D:\d{14}", info["/CreationDate"])
    assert info["/CreationDate"] != original_info["/CreationDate"]


def test_clear_failure_does_not_replace_existing_output(source_with_metadata, tmp_path, monkeypatch):
    source = source_with_metadata
    before = source.read_bytes()
    existing = tmp_path / "previous-output.pdf"
    existing.write_bytes(before)
    reader = PdfReader(str(source))
    pop = reader.trailer.pop

    def refuse_info_removal(key, *default):
        if key == "/Info":
            raise OSError("fixture could not remove Document Info")
        return pop(key, *default)

    monkeypatch.setattr(reader.trailer, "pop", refuse_info_removal)
    monkeypatch.setattr(docinfo, "get_pdf_reader", lambda *args, **kwargs: reader)

    with pytest.raises(WorkbenchError, match="Could not clear document Info metadata"):
        docinfo.set_metadata(source, existing, {"title": "New"}, clear=True)

    assert existing.read_bytes() == before
    assert source.read_bytes() == before
