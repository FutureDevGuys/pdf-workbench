from unittest.mock import Mock

import pytest
from pypdf import PdfReader, PdfWriter

from pdfworkbench.cli import main

PASSWORDS = ("synthetic-first-pass", "synthetic-second-pass")


@pytest.fixture
def encrypted_sources(tmp_path, pdf_factory):
    folder = tmp_path / "sources"
    folder.mkdir()
    for name, pages, password in zip(("First", "Second"), (2, 1), PASSWORDS):
        plain = pdf_factory(tmp_path / f"{name}.pdf", n_pages=pages, label=name)
        writer = PdfWriter()
        writer.append(str(plain))
        writer.encrypt(password, algorithm="AES-256")
        with (folder / f"{name}.pdf").open("wb") as stream:
            writer.write(stream)
    return folder


@pytest.mark.parametrize("with_cover", [False, True])
def test_combine_toc_asks_once_per_encrypted_source_per_job(
    encrypted_sources, tmp_path, monkeypatch, with_cover,
):
    out = tmp_path / "packet.pdf"
    args = ["combine", str(encrypted_sources), "--toc", "-o", str(out), "--overwrite"]
    if with_cover:
        args.append("--add-cover")

    # Run twice in one process: a later job must still ask for its own passwords.
    for _ in range(2):
        ask = Mock(side_effect=[*PASSWORDS, AssertionError("Repeated password prompt")])
        monkeypatch.setattr("getpass.getpass", ask)
        assert main(args) == 0
        assert ask.call_count == len(PASSWORDS)
        pages = [p.extract_text() for p in PdfReader(str(out)).pages]
        if with_cover:
            assert "Document Cover Sheet" in pages.pop(0)
        first = 3 if with_cover else 2
        assert pages.pop(0).split() == ["Contents", "First", str(first), "Second", str(first + 2)]
        assert [page.splitlines()[-1] for page in pages] == ["First_P1", "First_P2", "Second_P1"]


@pytest.mark.parametrize(("reply", "message"), [("", "Skipped encrypted PDF"), ("wrong", "Wrong password")])
def test_combine_toc_unauthorized_source_does_not_replace_output(
    encrypted_sources, tmp_path, monkeypatch, capsys, reply, message,
):
    out = tmp_path / "packet.pdf"
    out.write_bytes(b"previous packet")
    ask = Mock(side_effect=[PASSWORDS[0], reply])
    monkeypatch.setattr("getpass.getpass", ask)
    assert main(["combine", str(encrypted_sources), "--toc", "-o", str(out), "--overwrite"]) == 1
    assert ask.call_count == 2
    assert message in capsys.readouterr().err
    assert out.read_bytes() == b"previous packet"


@pytest.mark.parametrize("with_cover", [False, True])
def test_combine_toc_lists_real_inputs_even_if_named_like_generated_cover(
    tmp_path, pdf_factory, with_cover,
):
    folder = tmp_path / "pdf_workbench_cover_customer_scans"
    folder.mkdir()
    pdf_factory(folder / "cover_sheet.pdf", n_pages=2, label="CUSTOMER")
    out = tmp_path / "packet.pdf"
    args = ["combine", str(folder), "--toc", "-o", str(out)]
    if with_cover:
        args.append("--add-cover")
    assert main(args) == 0
    pages = [p.extract_text() for p in PdfReader(str(out)).pages]
    if with_cover:
        assert "Document Cover Sheet" in pages.pop(0)
    assert pages.pop(0).split() == ["Contents", "cover_sheet", "3" if with_cover else "2"]
    assert [page.splitlines()[-1] for page in pages] == ["CUSTOMER_P1", "CUSTOMER_P2"]
