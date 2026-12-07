from pathlib import Path

import pytest

from pdfworkbench.errors import WorkbenchError

pypdfium2 = pytest.importorskip("pypdfium2", reason="optional render dependency")

from PIL import Image  # noqa: E402

from pdfworkbench.cli import main  # noqa: E402
from pdfworkbench.render import pdf_to_images  # noqa: E402


def test_render_pages_at_dpi(invoice_pdf, tmp_path):
    outs = pdf_to_images(invoice_pdf, tmp_path / "imgs", dpi=72, spec="1-2")
    assert len(outs) == 2
    with Image.open(outs[0]) as img:
        assert img.size == (612, 792)  # letter at 72 dpi


def test_render_dpi_scales(invoice_pdf, tmp_path):
    outs = pdf_to_images(invoice_pdf, tmp_path / "imgs", dpi=144, spec="1")
    with Image.open(outs[0]) as img:
        assert img.size == (1224, 1584)


def test_render_jpg(invoice_pdf, tmp_path):
    outs = pdf_to_images(invoice_pdf, tmp_path / "imgs", fmt="jpg", spec="1")
    assert outs[0].suffix == ".jpg"
    with Image.open(outs[0]) as img:
        assert img.format == "JPEG"


def test_cli_numbers_renders_per_page_and_overwrites_only_on_request(invoice_pdf, tmp_path, capsys):
    original = tmp_path / f"{invoice_pdf.stem}_page001.png"
    Image.new("RGB", (2, 2), "red").save(original)
    before = original.read_bytes()
    page_one = tmp_path / f"{original.stem}_2.png"
    page_two = tmp_path / f"{invoice_pdf.stem}_page002.png"
    duplicate = tmp_path / f"{original.stem}_3.png"

    args = ["pdf-to-images", str(invoice_pdf), "-O", str(tmp_path), "--dpi", "72"]
    assert main(args + ["-p", "1-2,1"]) == 0
    assert capsys.readouterr().out.splitlines()[1:] == [f"  {p}" for p in (page_one, page_two, duplicate)]
    assert original.read_bytes() == before
    assert page_one.read_bytes() == duplicate.read_bytes()
    prior_numbered = page_one.read_bytes(), duplicate.read_bytes()

    assert main(args + ["-p", "1-2", "--overwrite"]) == 0
    assert capsys.readouterr().out.splitlines()[1:] == [f"  {p}" for p in (original, page_two)]
    assert original.read_bytes() == prior_numbered[0]
    assert (page_one.read_bytes(), duplicate.read_bytes()) == prior_numbered


def test_render_skips_name_claimed_by_another_writer(invoice_pdf, tmp_path, monkeypatch):
    first = tmp_path / f"{invoice_pdf.stem}_page001.png"
    other = tmp_path / "other.png"
    Image.new("RGB", (2, 2), "red").save(other)
    competing_bytes = other.read_bytes()
    original_open = Path.open

    def claim_first(path, mode="r", *args, **kwargs):
        if path == first and mode == "xb":
            with original_open(first, "wb") as stream:
                stream.write(competing_bytes)
        return original_open(path, mode, *args, **kwargs)

    monkeypatch.setattr(Path, "open", claim_first)
    assert pdf_to_images(invoice_pdf, tmp_path, dpi=72, spec="1") == [
        first.with_name(f"{first.stem}_2.png"),
    ]
    assert first.read_bytes() == competing_bytes


def test_failed_render_removes_its_partial_reservation(invoice_pdf, tmp_path, monkeypatch):
    def fail_save(_image, stream, **_kwargs):
        stream.write(b"partial PNG")
        raise OSError("write failure")

    monkeypatch.setattr(Image.Image, "save", fail_save)
    with pytest.raises(OSError, match="write failure"):
        pdf_to_images(invoice_pdf, tmp_path, dpi=72, spec="1")
    assert list(tmp_path.iterdir()) == []


def test_render_encrypted_with_password(encrypted_pdf, tmp_path):
    outs = pdf_to_images(encrypted_pdf, tmp_path / "imgs", spec="1", password="hunter2")
    assert len(outs) == 1


def test_render_validation(invoice_pdf, tmp_path):
    with pytest.raises(WorkbenchError, match="format"):
        pdf_to_images(invoice_pdf, tmp_path / "x", fmt="tiff")
    with pytest.raises(WorkbenchError, match="DPI"):
        pdf_to_images(invoice_pdf, tmp_path / "x", dpi=5000)
    with pytest.raises(WorkbenchError, match="not found"):
        pdf_to_images(tmp_path / "ghost.pdf", tmp_path / "x")
