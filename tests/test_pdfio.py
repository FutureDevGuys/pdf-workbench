import os
import stat
from contextlib import contextmanager
from pathlib import Path

import pytest
from pypdf import PdfWriter

from pdfworkbench.errors import WorkbenchError
from pdfworkbench.pdfio import count_pdf_pages, count_source_pages, get_pdf_reader, write_pdf


def test_reader_missing_file(tmp_path):
    with pytest.raises(WorkbenchError, match="not found"):
        get_pdf_reader(tmp_path / "ghost.pdf")


def test_reader_corrupt_file(tmp_path):
    bad = tmp_path / "bad.pdf"
    bad.write_bytes(b"not a pdf at all")
    with pytest.raises(WorkbenchError, match="Could not read"):
        get_pdf_reader(bad)


def test_encrypted_needs_password(encrypted_pdf):
    with pytest.raises(WorkbenchError, match="needs a password"):
        get_pdf_reader(encrypted_pdf, ask_password=False)


def test_encrypted_with_explicit_password(encrypted_pdf):
    reader = get_pdf_reader(encrypted_pdf, ask_password=False, password="hunter2")
    assert len(reader.pages) == 2


def test_encrypted_password_cached(encrypted_pdf):
    cache = {}
    get_pdf_reader(encrypted_pdf, password_cache=cache, ask_password=False,
                   password="hunter2")
    assert cache  # stored for next time
    reader = get_pdf_reader(encrypted_pdf, password_cache=cache, ask_password=False)
    assert len(reader.pages) == 2


def test_encrypted_wrong_password(encrypted_pdf):
    with pytest.raises(WorkbenchError):
        get_pdf_reader(encrypted_pdf, ask_password=False, password="nope")


def test_count_pages(invoice_pdf, assets):
    assert count_pdf_pages(invoice_pdf) == 5
    assert count_source_pages(assets / "008_anim.gif") == 3
    with pytest.raises(WorkbenchError, match="Unsupported"):
        count_source_pages(assets.parent / "whatever.txt")


def test_write_pdf_refuses_empty(tmp_path):
    with pytest.raises(WorkbenchError, match="No pages"):
        write_pdf(PdfWriter(), tmp_path / "empty.pdf")


@pytest.mark.parametrize("existing", [True, False])
def test_cli_interrupted_write_preserves_destination(invoice_pdf, tmp_path, monkeypatch, existing):
    from pdfworkbench.cli import main

    folder = tmp_path / "output"
    folder.mkdir()
    output = folder / "result.pdf"
    original = invoice_pdf.read_bytes()
    if existing:
        output.write_bytes(original)

    def fail_mid_write(self, stream):
        stream.write(b"%PDF-partial")
        raise OSError("interrupted write")

    monkeypatch.setattr(PdfWriter, "write", fail_mid_write)
    with pytest.raises(OSError, match="interrupted write"):
        main(["meta", str(invoice_pdf), "--set", "title=Replacement", "-o", str(output),
              "--overwrite"])
    assert set(folder.iterdir()) == ({output} if existing else set())
    if existing:
        assert output.read_bytes() == original
        assert count_pdf_pages(output) == 5


def test_cli_success_keeps_numbering_and_overwrite(invoice_pdf, tmp_path):
    from pdfworkbench.cli import main

    folder = tmp_path / "output"
    folder.mkdir()
    output = folder / "result.pdf"
    args = ["meta", str(invoice_pdf), "-o", str(output)]
    assert main([*args, "--set", "title=First"]) == 0
    first = output.read_bytes()
    assert main([*args, "--set", "title=Second"]) == 0
    assert output.read_bytes() == first
    numbered = folder / "result_2.pdf"
    assert get_pdf_reader(numbered).metadata.title == "Second"
    assert main([*args, "--set", "title=Replacement", "--overwrite"]) == 0
    assert get_pdf_reader(output).metadata.title == "Replacement"
    assert set(folder.iterdir()) == {output, numbered}


def test_write_pdf_close_failure_preserves_output(invoice_pdf, tmp_path, monkeypatch):
    output = tmp_path / "result.pdf"
    original = invoice_pdf.read_bytes()
    output.write_bytes(original)
    writer = PdfWriter()
    writer.add_blank_page(width=10, height=10)
    real_open = Path.open

    @contextmanager
    def fail_on_close(path, mode):
        with real_open(path, mode) as stream:
            yield stream
        raise OSError("could not finish flushing")

    with monkeypatch.context() as patch:
        patch.setattr(Path, "open", fail_on_close)
        with pytest.raises(OSError, match="flushing"):
            write_pdf(writer, output)
    assert output.read_bytes() == original
    assert set(tmp_path.iterdir()) == {output}


@pytest.mark.skipif(os.name != "posix", reason="POSIX permissions and links")
def test_write_pdf_modes_and_symlinks(tmp_path):
    control = tmp_path / "normally-created"
    control.touch()
    target = tmp_path / "canonical.pdf"
    alias = tmp_path / "link.pdf"
    alias.symlink_to(target.name)
    writer = PdfWriter()
    writer.add_blank_page(width=10, height=10)
    assert write_pdf(writer, alias) == alias
    assert alias.is_symlink()
    assert stat.S_IMODE(target.stat().st_mode) == stat.S_IMODE(control.stat().st_mode)
    target.chmod(0o640)
    write_pdf(writer, alias)
    assert alias.is_symlink()
    assert stat.S_IMODE(target.stat().st_mode) == 0o640
    assert count_pdf_pages(target) == 1


@pytest.mark.skipif(os.name != "posix", reason="POSIX permissions and links")
def test_write_pdf_does_not_break_hard_links(invoice_pdf, tmp_path):
    target = tmp_path / "another-link.pdf"
    original_path = tmp_path / "original.pdf"
    original_path.write_bytes(invoice_pdf.read_bytes())
    os.link(original_path, target)
    original = target.read_bytes()
    writer = PdfWriter()
    writer.add_blank_page(width=10, height=10)
    with pytest.raises(WorkbenchError, match="hard links"):
        write_pdf(writer, target)
    assert target.samefile(original_path)
    assert target.read_bytes() == original


@pytest.mark.skipif(os.name != "posix", reason="POSIX permissions")
def test_write_pdf_respects_read_only_output(invoice_pdf, tmp_path):
    target = tmp_path / "readonly.pdf"
    original = invoice_pdf.read_bytes()
    target.write_bytes(original)
    target.chmod(0o444)
    if os.access(target, os.W_OK):
        pytest.skip("the current user can write through read-only mode bits")
    writer = PdfWriter()
    writer.add_blank_page(width=10, height=10)
    with pytest.raises(PermissionError):
        write_pdf(writer, target)
    assert target.read_bytes() == original
    assert set(tmp_path.iterdir()) == {target}
