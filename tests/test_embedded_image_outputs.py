from pathlib import Path

import pytest
from PIL import Image
from pypdf import PdfReader
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from pdfworkbench.cli import main


@pytest.fixture
def image_pdf(tmp_path):
    pdf = tmp_path / "samples.pdf"
    doc = canvas.Canvas(str(pdf))
    for color in ("red", "blue"):
        doc.drawImage(ImageReader(Image.new("RGB", (6, 4), color)), 10, 10)
        doc.showPage()
    doc.save()
    return pdf


def test_cli_preserves_embedded_images_across_exports(image_pdf, tmp_path, capsys):
    folder = tmp_path / "images"
    folder.mkdir()
    first = folder / "samples_p001_img01.png"
    Image.new("RGB", (2, 2), "orange").save(first)
    sentinel = first.read_bytes()
    reader = PdfReader(image_pdf)
    first_bytes, second_bytes = [page.images[0].data for page in reader.pages]
    assert first_bytes != second_bytes

    args = ["extract-images", str(image_pdf), "-O", str(folder), "-p", "2,1,1"]
    expected_runs = [
        ("samples_p002_img01.png", "samples_p001_img01_2.png", "samples_p001_img01_3.png"),
        ("samples_p002_img01_2.png", "samples_p001_img01_4.png", "samples_p001_img01_5.png"),
    ]
    for run, names in enumerate(expected_runs, 1):
        assert main(args) == 0
        paths = [folder / name for name in names]
        assert capsys.readouterr().out.splitlines()[1:] == [f"  {p}" for p in paths]
        assert [p.read_bytes() for p in paths] == [second_bytes, first_bytes, first_bytes]
        assert first.read_bytes() == sentinel
        assert len(list(folder.iterdir())) == 1 + run * 3


def test_interrupted_embedded_image_write_removes_only_its_own_output(
    image_pdf, tmp_path, monkeypatch,
):
    folder = tmp_path / "images"
    folder.mkdir()
    occupied = folder / "samples_p001_img01.png"
    occupied.write_bytes(b"keep this existing image")
    open_path = Path.open

    class InterruptedWrite:
        def __init__(self, stream):
            self.stream = stream

        def __enter__(self):
            return self

        def __exit__(self, *args):
            self.stream.close()

        def fileno(self):
            return self.stream.fileno()

        def write(self, data):
            self.stream.write(data[:4])
            raise KeyboardInterrupt

    def open_output(path, mode="r", *args, **kwargs):
        stream = open_path(path, mode, *args, **kwargs)
        if path.parent == folder and mode in {"wb", "xb"}:
            return InterruptedWrite(stream)
        return stream

    monkeypatch.setattr(Path, "open", open_output)
    assert main(["extract-images", str(image_pdf), "-O", str(folder), "-p", "1"]) == 130
    assert list(folder.iterdir()) == [occupied]
    assert occupied.read_bytes() == b"keep this existing image"


def test_cli_preserves_name_claimed_during_export(image_pdf, tmp_path, monkeypatch, capsys):
    folder = tmp_path / "images"
    folder.mkdir()
    first = folder / "samples_p001_img01.png"
    second = folder / "samples_p001_img01_2.png"
    open_path = Path.open

    def claim_at_open(path, mode="r", *args, **kwargs):
        if path == first and mode in {"wb", "xb"}:
            with open_path(first, "xb") as stream:
                stream.write(b"other export")
        return open_path(path, mode, *args, **kwargs)

    monkeypatch.setattr(Path, "open", claim_at_open)
    assert main(["extract-images", str(image_pdf), "-O", str(folder), "-p", "1"]) == 0
    assert capsys.readouterr().out.splitlines()[1:] == [f"  {second}"]
    assert first.read_bytes() == b"other export"
    assert second.read_bytes() == PdfReader(image_pdf).pages[0].images[0].data
