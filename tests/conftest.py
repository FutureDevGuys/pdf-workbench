"""Shared fixtures: generated sample documents.

Everything is generated programmatically (reportlab for PDFs, Pillow for
images) so the suite has zero binary fixtures checked in. Page text uses
unique markers like ``INVOICE_P3`` so tests can assert exact page
identity and order after any operation.
"""
from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image
from pypdf import PdfReader, PdfWriter
from reportlab.pdfgen import canvas as rl_canvas

LETTER = (612.0, 792.0)


def make_pdf(path: Path, n_pages: int = 3, label: str = "DOC",
             size=LETTER) -> Path:
    c = rl_canvas.Canvas(str(path), pagesize=size)
    for i in range(1, n_pages + 1):
        c.setFont("Helvetica-Bold", 30)
        c.drawString(72, size[1] - 100, f"{label} page {i}")
        c.setFont("Helvetica", 12)
        c.drawString(72, size[1] - 140, f"{label}_P{i}")
        c.showPage()
    c.save()
    return path


@pytest.fixture(scope="session")
def pdf_factory():
    return make_pdf


@pytest.fixture(scope="session")
def assets(tmp_path_factory) -> Path:
    """Read-only sample folder: 3 PDFs (5+3+2 pages) and 6 images
    (1+1+1+1+2+3 pages) = 19 combinable pages, naturally sortable."""
    root = tmp_path_factory.mktemp("assets")
    make_pdf(root / "001_invoice.pdf", 5, "INVOICE")
    make_pdf(root / "002_receipt.pdf", 3, "RECEIPT")
    Image.new("RGB", (800, 600), (200, 40, 40)).save(root / "003_photo.jpg")
    Image.new("RGBA", (600, 800), (40, 200, 40, 128)).save(root / "004_scan.png")
    Image.new("RGB", (500, 500), (10, 10, 210)).save(root / "005_pic.webp")
    Image.new("RGB", (300, 300), (5, 205, 205)).save(root / "006_pic.bmp")
    frames = [Image.new("RGB", (400, 400), c) for c in [(255, 0, 0), (0, 255, 0)]]
    frames[0].save(root / "007_multi.tif", save_all=True, append_images=frames[1:])
    gif = [Image.new("RGB", (200, 200), c).convert("P")
           for c in [(255, 0, 0), (0, 255, 0), (0, 0, 255)]]
    gif[0].save(root / "008_anim.gif", save_all=True, append_images=gif[1:], duration=100)
    make_pdf(root / "010_contract.pdf", 2, "CONTRACT")
    return root


ASSET_PAGE_COUNT = 19  # 5 + 3 + 1 + 1 + 1 + 1 + 2 + 3 + 2
ASSET_FILE_COUNT = 9


@pytest.fixture(scope="session")
def invoice_pdf(assets) -> Path:
    return assets / "001_invoice.pdf"


@pytest.fixture(scope="session")
def receipt_pdf(assets) -> Path:
    return assets / "002_receipt.pdf"


@pytest.fixture(scope="session")
def contract_pdf(assets) -> Path:
    return assets / "010_contract.pdf"


@pytest.fixture(scope="session")
def photo_jpg(assets) -> Path:
    return assets / "003_photo.jpg"


@pytest.fixture(scope="session")
def encrypted_pdf(tmp_path_factory) -> Path:
    """Two-page PDF encrypted with password 'hunter2'."""
    root = tmp_path_factory.mktemp("encrypted")
    plain = make_pdf(root / "plain.pdf", 2, "SECRET")
    reader = PdfReader(str(plain))
    writer = PdfWriter()
    for page in reader.pages:
        writer.add_page(page)
    writer.encrypt("hunter2", algorithm="AES-256")
    out = root / "locked.pdf"
    with out.open("wb") as fh:
        writer.write(fh)
    return out


@pytest.fixture(scope="session")
def form_pdf(tmp_path_factory) -> Path:
    """One-page PDF with a text field 'full_name' and checkbox 'agree'."""
    root = tmp_path_factory.mktemp("forms")
    path = root / "form.pdf"
    c = rl_canvas.Canvas(str(path), pagesize=LETTER)
    c.setFont("Helvetica", 14)
    c.drawString(72, 700, "FORM PAGE")
    c.acroForm.textfield(name="full_name", x=72, y=600, width=220, height=20)
    c.acroForm.checkbox(name="agree", x=72, y=550)
    c.save()
    return path


@pytest.fixture(autouse=True)
def _isolated_config(monkeypatch, tmp_path):
    """Keep tests hermetic: never read the developer's real config file."""
    monkeypatch.setenv("PDF_WORKBENCH_CONFIG", str(tmp_path / "no-config.json"))


@pytest.fixture()
def feed_input(monkeypatch):
    """Script the interactive menu: feed_input('a', 'b') queues answers;
    when they run out, input() raises EOFError (menu exits cleanly)."""
    queue = []

    def fake_input(prompt=""):
        if not queue:
            raise EOFError
        return queue.pop(0)

    monkeypatch.setattr("builtins.input", fake_input)

    def feeder(*answers):
        queue.extend(str(a) for a in answers)
        return queue

    return feeder
