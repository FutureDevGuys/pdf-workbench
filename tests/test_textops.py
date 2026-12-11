import pytest
from reportlab.pdfgen import canvas as rl_canvas

from pdfworkbench.cli import main
from pdfworkbench.textops import extract_text, format_text, write_text


def test_extract_text_all_pages(invoice_pdf):
    pages = extract_text(invoice_pdf)
    assert len(pages) == 5
    assert pages[0][0] == 1
    assert "INVOICE_P1" in pages[0][1]
    assert "INVOICE_P5" in pages[4][1]


def test_extract_text_subset(invoice_pdf):
    pages = extract_text(invoice_pdf, spec="2,4")
    assert [n for n, _t in pages] == [2, 4]


def test_format_with_headers(invoice_pdf):
    text = format_text(extract_text(invoice_pdf, spec="1-2"))
    assert "----- Page 1 -----" in text
    assert "----- Page 2 -----" in text


def test_format_plain_uses_form_feeds(invoice_pdf):
    text = format_text(extract_text(invoice_pdf, spec="1-3"), headers=False)
    assert text.count("\f") == 2
    assert "----- Page" not in text


def test_write_text_file(invoice_pdf, tmp_path):
    out = write_text(extract_text(invoice_pdf), tmp_path / "out.txt")
    content = out.read_text(encoding="utf-8")
    assert "INVOICE_P3" in content


def test_extract_text_from_encrypted(encrypted_pdf):
    pages = extract_text(encrypted_pdf, password="hunter2")
    assert "SECRET_P1" in pages[0][1]


@pytest.fixture
def damaged_text_pdf(tmp_path):
    path = tmp_path / "damaged-text.pdf"
    canvas = rl_canvas.Canvas(str(path), pageCompression=0)
    canvas.showPage()  # A valid blank page, with no text to extract.
    canvas.addLiteral("BT /F1 12 Tf <4g> Tj ET")  # Invalid digit in a hex-encoded text string.
    canvas.showPage()
    canvas.save()
    return path


def test_text_cli_can_select_a_genuinely_blank_page(damaged_text_pdf, capsys):
    assert main(["text", str(damaged_text_pdf), "--pages", "1"]) == 0
    captured = capsys.readouterr()
    assert captured.out.strip() == "----- Page 1 -----"
    assert captured.err == ""


@pytest.mark.parametrize("target", ["screen", "new", "auto-number", "overwrite"])
def test_text_cli_does_not_publish_partial_extraction(damaged_text_pdf, tmp_path, capsys, target):
    out = tmp_path / "output.txt"
    existing = target in {"auto-number", "overwrite"}
    if existing:
        out.write_bytes(b"previous export\n")
    args = ["text", str(damaged_text_pdf)]
    if target != "screen":
        args.extend(["-o", str(out)])
    if target == "overwrite":
        args.append("--overwrite")

    assert main(args) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == f"Error: Could not extract text from {damaged_text_pdf} (page 2).\n"
    assert set(tmp_path.glob("*.txt")) == ({out} if existing else set())
    if existing:
        assert out.read_bytes() == b"previous export\n"
