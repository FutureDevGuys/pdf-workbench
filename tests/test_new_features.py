"""Tests for TOC, smart splits, compare, repair,
blank removal, OCR wrapper, batch, placeholders, JSON output, config."""
import json
import os
import stat
from hashlib import shake_256

import pytest
from conftest import ASSET_PAGE_COUNT, make_pdf
from helpers import npages, page_text
from PIL import Image
from pypdf import PdfReader, PdfWriter
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas as rl_canvas

from pdfworkbench.cli import main
from pdfworkbench.errors import WorkbenchError


def run(*argv):
    return main([str(a) for a in argv])


# ---------- table of contents ----------

def test_combine_with_toc(assets, tmp_path):
    out = tmp_path / "packet.pdf"
    assert run("combine", assets, "--toc", "-o", out, "--no-audit") == 0
    assert npages(out) == ASSET_PAGE_COUNT + 1
    toc_text = page_text(out, 0)
    assert "Contents" in toc_text
    assert "001_invoice" in toc_text and "010_contract" in toc_text
    # 1-page TOC + 17 pages before the contract -> contract entry says 19
    assert "19" in toc_text
    assert "INVOICE_P1" in page_text(out, 1)
    assert "CONTRACT_P1" in page_text(out, 18)


def test_combine_with_cover_and_toc(assets, tmp_path):
    out = tmp_path / "packet.pdf"
    assert run("combine", assets, "--toc", "--add-cover", "--title", "Big Packet",
               "-o", out, "--no-audit") == 0
    assert npages(out) == ASSET_PAGE_COUNT + 2
    assert "Big Packet" in page_text(out, 0)     # cover first
    assert "Contents" in page_text(out, 1)       # then TOC
    assert "INVOICE_P1" in page_text(out, 2)     # then content


def test_toc_page_count_math():
    from pdfworkbench.cover import TOC_LINES_FIRST_PAGE, TOC_LINES_PER_PAGE, toc_page_count
    assert toc_page_count(1) == 1
    assert toc_page_count(TOC_LINES_FIRST_PAGE) == 1
    assert toc_page_count(TOC_LINES_FIRST_PAGE + 1) == 2
    assert toc_page_count(TOC_LINES_FIRST_PAGE + TOC_LINES_PER_PAGE) == 2
    assert toc_page_count(TOC_LINES_FIRST_PAGE + TOC_LINES_PER_PAGE + 1) == 3


def test_toc_overflows_to_second_page(tmp_path):
    from pdfworkbench.cover import create_toc_pdf
    entries = [(f"Entry {i}", i) for i in range(1, 60)]
    out = create_toc_pdf(tmp_path / "toc.pdf", entries)
    assert npages(out) == 2
    assert "Entry 59" in page_text(out, 1)


# ---------- split by bookmarks / size ----------

def test_split_by_bookmarks(assets, tmp_path):
    from pdfworkbench.operations import combine_files, split_pdf_by_bookmarks
    from pdfworkbench.utils import discover_supported_files
    files = discover_supported_files(assets)
    combined, _ = combine_files(files, tmp_path / "c.pdf", audit=False)
    outs = split_pdf_by_bookmarks(combined, tmp_path / "parts")
    assert len(outs) == len(files)
    assert outs[0].name == "01_001_invoice.pdf"
    assert npages(outs[0]) == 5
    assert npages(outs[1]) == 3
    assert "RECEIPT_P1" in page_text(outs[1], 0)


def test_split_by_bookmarks_requires_bookmarks(invoice_pdf, tmp_path):
    from pdfworkbench.operations import split_pdf_by_bookmarks
    with pytest.raises(WorkbenchError, match="no top-level bookmarks"):
        split_pdf_by_bookmarks(invoice_pdf, tmp_path / "x")


def test_split_by_size(tmp_path):
    import os as _os

    from pdfworkbench.imaging import images_to_pdfs
    from pdfworkbench.operations import merge_files, split_pdf_by_size
    # three ~incompressible one-page PDFs of ~100-200 KB each
    pages = []
    for i in range(3):
        img = Image.frombytes("RGB", (300, 300), _os.urandom(300 * 300 * 3))
        png = tmp_path / f"noise{i}.png"
        img.save(png)
        pages.append(images_to_pdfs(png, output_pdf=tmp_path / f"n{i}.pdf")[0])
    big, _ = merge_files(pages, tmp_path / "big.pdf", audit=False, bookmarks=False)
    limit_mb = (pages[0].stat().st_size * 1.5) / (1024 * 1024)
    outs = split_pdf_by_size(big, tmp_path / "parts", max_mb=limit_mb)
    assert len(outs) >= 2
    assert sum(npages(p) for p in outs) == 3
    for p in outs:
        assert p.stat().st_size <= limit_mb * 1024 * 1024


def test_split_by_size_validation(invoice_pdf, tmp_path):
    from pdfworkbench.operations import split_pdf_by_size
    with pytest.raises(WorkbenchError):
        split_pdf_by_size(invoice_pdf, tmp_path / "x", max_mb=0)


@pytest.fixture()
def size_limited_packet(tmp_path):
    """Two text pages around a larger image page, all with text markers."""
    source = tmp_path / "packet.pdf"
    canvas = rl_canvas.Canvas(str(source), invariant=1)
    side = 200
    image = Image.frombytes("RGB", (side, side),
                            shake_256(b"synthetic scan page").digest(side * side * 3))
    for page in range(1, 4):
        canvas.drawString(72, 700, f"MARKER {page}")
        if page == 2:
            canvas.drawImage(ImageReader(image), 72, 120)
        canvas.showPage()
    canvas.save()
    standalone = tmp_path / "page-two.pdf"
    assert run("extract", source, "-p", "2", "--no-audit", "-o", standalone) == 0
    return source, standalone.stat().st_size


@pytest.mark.parametrize("existing, overwrite", [(False, False), (True, False), (True, True)])
def test_split_size_late_oversize_preserves_destination(
        size_limited_packet, tmp_path, capsys, existing, overwrite):
    source, size = size_limited_packet
    cap_bytes = 64 * 1024
    assert size > cap_bytes
    out = tmp_path / "parts"
    sentinel = out / "packet_part01.pdf"
    if existing:
        out.mkdir()
        sentinel.write_bytes(b"previous result")
    capsys.readouterr()
    flags = ["--overwrite"] if overwrite else []
    assert run("split", source, "--max-mb", cap_bytes / 1048576, "-O", out, *flags) == 1
    result = capsys.readouterr()
    assert "Page 2" in result.err
    assert f"{size:,}" in result.err and f"{cap_bytes:,}" in result.err
    assert "Created" not in result.out
    if existing:
        assert list(out.iterdir()) == [sentinel]
        assert sentinel.read_bytes() == b"previous result"
    else:
        assert not out.exists()


def test_split_size_checks_real_pdf_bytes_at_boundary(size_limited_packet, tmp_path, capsys):
    source, size = size_limited_packet
    rejected = tmp_path / "one-byte-short"
    assert run("split", source, "--max-mb", (size - 1) / 1048576, "-O", rejected) == 1
    assert not rejected.exists()
    assert f"{size:,}" in capsys.readouterr().err

    exact = tmp_path / "exact"
    assert run("split", source, "--max-mb", size / 1048576, "-O", exact) == 0
    parts = sorted(exact.glob("*.pdf"))
    assert max(part.stat().st_size for part in parts) == size
    markers = [page.extract_text().strip() for part in parts for page in PdfReader(part).pages]
    assert markers == ["MARKER 1", "MARKER 2", "MARKER 3"]


@pytest.mark.parametrize("invalid", ["nan", "inf", "-inf", "0", "-1"])
def test_split_size_rejects_nonfinite_limit(invoice_pdf, tmp_path, capsys, invalid):
    out = tmp_path / "parts"
    assert run("split", invoice_pdf, f"--max-mb={invalid}", "-O", out) == 1
    assert "positive and finite" in capsys.readouterr().err
    assert not out.exists()


def test_split_size_handles_extreme_finite_limits(invoice_pdf, tmp_path, capsys):
    out = tmp_path / "parts"
    assert run("split", invoice_pdf, "--max-mb", "1e-15", "-O", out) == 1
    assert "at least one byte" in capsys.readouterr().err
    assert not out.exists()
    assert run("split", invoice_pdf, "--max-mb", "1e308", "-O", out) == 0
    assert len(list(out.glob("*.pdf"))) == 1


def test_split_cli_rejects_conflicting_modes(invoice_pdf, tmp_path, capsys):
    assert run("split", invoice_pdf, "--every", "2", "--by-bookmarks",
               "-O", tmp_path) == 1
    assert "only one of" in capsys.readouterr().err


# ---------- compare ----------

def test_compare_identical(invoice_pdf, tmp_path, capsys):
    copy = tmp_path / "copy.pdf"
    copy.write_bytes(invoice_pdf.read_bytes())
    assert run("compare", invoice_pdf, copy) == 0
    assert "identical" in capsys.readouterr().out


def test_compare_differences(invoice_pdf, tmp_path, capsys):
    from pdfworkbench.stamp import watermark_pdf
    changed = watermark_pdf(invoice_pdf, tmp_path / "wm.pdf", "CHANGED",
                            spec="2,4", angle=0)
    assert run("compare", invoice_pdf, changed, "--summary") == 1
    out = capsys.readouterr().out
    assert "Pages with text differences: 2, 4" in out


def test_compare_json(invoice_pdf, receipt_pdf, capsys):
    assert run("compare", invoice_pdf, receipt_pdf, "--json") == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["pages_first"] == 5
    assert payload["pages_second"] == 3
    assert payload["identical"] is False


def test_compare_visual(invoice_pdf, tmp_path):
    pytest.importorskip("pypdfium2")
    from pdfworkbench.compare import render_visual_diffs
    from pdfworkbench.stamp import watermark_pdf
    changed = watermark_pdf(invoice_pdf, tmp_path / "wm.pdf", "DIFF", spec="1")
    outs = render_visual_diffs(invoice_pdf, changed, tmp_path / "diffs", [1])
    assert len(outs) == 1
    from PIL import Image
    with Image.open(outs[0]) as img:
        assert img.size[0] > 100


# ---------- repair ----------

def test_repair_salvages_trailing_garbage(invoice_pdf, tmp_path, capsys):
    damaged = tmp_path / "damaged.pdf"
    damaged.write_bytes(invoice_pdf.read_bytes() + b"\x00GARBAGE" * 500)
    out = tmp_path / "fixed.pdf"
    assert run("repair", damaged, "-o", out) == 0
    assert npages(out) == 5
    assert "Recovered 5 page(s)." in capsys.readouterr().out


def test_repair_hopeless_file(tmp_path):
    from pdfworkbench.operations import repair_pdf
    junk = tmp_path / "junk.pdf"
    junk.write_bytes(b"this was never a pdf " * 100)
    with pytest.raises(WorkbenchError):
        repair_pdf(junk, tmp_path / "x.pdf")


# ---------- blank page removal ----------

@pytest.fixture()
def pdf_with_blanks(tmp_path):
    path = tmp_path / "scanned.pdf"
    c = rl_canvas.Canvas(str(path), pagesize=(612, 792))
    c.drawString(72, 700, "CONTENT_P1")
    c.showPage()
    c.showPage()  # blank page 2
    c.drawString(72, 700, "CONTENT_P3")
    c.showPage()
    c.showPage()  # blank page 4
    c.save()
    return path


def test_find_blank_pages(pdf_with_blanks):
    pytest.importorskip("pypdfium2")
    from pdfworkbench.render import find_blank_pages
    assert find_blank_pages(pdf_with_blanks) == [2, 4]


def test_remove_blanks_cli(pdf_with_blanks, tmp_path, capsys):
    pytest.importorskip("pypdfium2")
    out = tmp_path / "clean.pdf"
    assert run("remove-blanks", pdf_with_blanks, "-o", out, "--no-audit") == 0
    assert npages(out) == 2
    assert "CONTENT_P3" in page_text(out, 1)
    assert "Removed 2 blank page(s): 2, 4" in capsys.readouterr().out


def test_remove_blanks_none_found(invoice_pdf, capsys):
    pytest.importorskip("pypdfium2")
    assert run("remove-blanks", invoice_pdf) == 0
    assert "No blank pages found." in capsys.readouterr().out


# ---------- OCR wrapper ----------

def test_ocr_missing_tool(invoice_pdf, tmp_path, monkeypatch):
    import pdfworkbench.ocr as ocr_mod
    monkeypatch.setattr(ocr_mod.shutil, "which", lambda name: None)
    with pytest.raises(WorkbenchError, match="ocrmypdf"):
        ocr_mod.ocr_pdf(invoice_pdf, tmp_path / "x.pdf")


def test_ocr_with_fake_tool(invoice_pdf, tmp_path, monkeypatch):
    """A stand-in ocrmypdf that copies input to output proves we build the
    command correctly and surface the result."""
    fake = tmp_path / "ocrmypdf"
    fake.write_text("#!/bin/sh\ncp \"$4\" \"$5\"\n", encoding="utf-8")
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    from pdfworkbench.ocr import ocr_pdf
    out = ocr_pdf(invoice_pdf, tmp_path / "searchable.pdf")
    assert npages(out) == 5


def test_ocr_tool_failure(invoice_pdf, tmp_path, monkeypatch):
    fake = tmp_path / "ocrmypdf"
    fake.write_text("#!/bin/sh\necho 'boom' >&2\nexit 3\n", encoding="utf-8")
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    from pdfworkbench.ocr import ocr_pdf
    with pytest.raises(WorkbenchError, match="exit 3"):
        ocr_pdf(invoice_pdf, tmp_path / "x.pdf")


# ---------- template placeholders ----------

def test_watermark_date_placeholder(invoice_pdf, tmp_path):
    import datetime as dt

    from pdfworkbench.stamp import watermark_pdf
    out = watermark_pdf(invoice_pdf, tmp_path / "wm.pdf", "Printed {date}",
                        spec="1", angle=0)
    assert dt.datetime.now().strftime("%Y-%m-%d") in page_text(out, 0)


def test_pagenum_file_placeholder(invoice_pdf, tmp_path):
    from pdfworkbench.stamp import number_pages
    out = number_pages(invoice_pdf, tmp_path / "n.pdf",
                       template="{file} - {n}", spec="1")
    assert "001_invoice - 1" in page_text(out, 0)


# ---------- JSON output ----------

def test_info_json(invoice_pdf, capsys):
    assert run("info", invoice_pdf, "--json") == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["pages"] == 5
    assert payload["page_sizes"][0] == {"width_in": 8.5, "height_in": 11.0, "count": 5}


def test_bookmarks_json(assets, tmp_path, capsys):
    run("combine", assets, "-o", tmp_path / "c.pdf", "--no-audit")
    capsys.readouterr()
    assert run("bookmarks", tmp_path / "c.pdf", "--json") == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload[0] == {"level": 0, "title": "001_invoice", "page": 1}


@pytest.mark.parametrize("command", ["info", "bookmarks"])
@pytest.mark.parametrize("prompted", [True, False], ids=["prompted", "explicit"])
def test_encrypted_inspection_keeps_json_on_stdout(command, prompted, tmp_path, monkeypatch, capsys):
    password = "fictional-json-test-password"
    pdf = tmp_path / "locked-report.pdf"
    writer = PdfWriter()
    writer.add_blank_page(width=612, height=792)
    writer.add_outline_item("Fictional chapter", page_number=0)
    writer.encrypt(password, algorithm="AES-256")
    with pdf.open("wb") as fh:
        writer.write(fh)
    before = pdf.read_bytes(), pdf.stat().st_mtime_ns

    prompts = []

    def ask(prompt):
        prompts.append(prompt)
        return password

    monkeypatch.setattr("getpass.getpass", ask)
    args = [command, pdf, "--json"]
    if not prompted:
        args.extend(["--password", password])
    assert run(*args) == 0
    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    if command == "info":
        assert payload["pages"] == 1
        assert payload["encrypted"] is True
        assert payload["bookmarks"] == 1
    else:
        assert payload == [{"level": 0, "title": "Fictional chapter", "page": 1}]
    if prompted:
        assert len(prompts) == 1
        assert f"Encrypted PDF: {pdf.name}" in captured.err
    else:
        assert prompts == []
        assert captured.err == ""
    assert password not in captured.out + captured.err
    assert (pdf.read_bytes(), pdf.stat().st_mtime_ns) == before
    assert list(tmp_path.iterdir()) == [pdf]


def test_forms_json(form_pdf, capsys):
    assert run("forms", form_pdf, "--json") == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["full_name"]["type"] == "Tx"


def test_attachments_json(invoice_pdf, tmp_path, capsys):
    note = tmp_path / "n.txt"
    note.write_text("x", encoding="utf-8")
    run("attachments", invoice_pdf, "--add", note, "-o", tmp_path / "a.pdf")
    capsys.readouterr()
    assert run("attachments", tmp_path / "a.pdf", "--json") == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload == [{"name": "n.txt", "bytes": 1}]


# ---------- config file ----------

def test_config_changes_image_defaults(photo_jpg, tmp_path, monkeypatch):
    cfg = tmp_path / "config.json"
    cfg.write_text(json.dumps({"page_size": "a4", "auto_orient": False}),
                   encoding="utf-8")
    monkeypatch.setenv("PDF_WORKBENCH_CONFIG", str(cfg))
    out = tmp_path / "photo.pdf"
    assert run("images-to-pdf", photo_jpg, "-o", out) == 0
    box = PdfReader(str(out)).pages[0].mediabox
    assert round(float(box.width)) == 595  # a4 portrait, auto-orient off


def test_config_invalid_values_fall_back(tmp_path, monkeypatch, capsys):
    cfg = tmp_path / "config.json"
    cfg.write_text(json.dumps({"page_size": "b9", "margin_in": -3, "junk": 1}),
                   encoding="utf-8")
    monkeypatch.setenv("PDF_WORKBENCH_CONFIG", str(cfg))
    from pdfworkbench.config import load_config
    loaded = load_config()
    assert loaded["page_size"] == "letter"
    assert loaded["margin_in"] == 0.25
    assert "junk" not in loaded


def test_config_unreadable_ignored(tmp_path, monkeypatch):
    cfg = tmp_path / "config.json"
    cfg.write_text("{broken", encoding="utf-8")
    monkeypatch.setenv("PDF_WORKBENCH_CONFIG", str(cfg))
    from pdfworkbench.config import DEFAULTS, load_config
    assert load_config() == DEFAULTS


# ---------- batch ----------

@pytest.fixture()
def three_pdfs(tmp_path):
    return [make_pdf(tmp_path / f"doc{i}.pdf", 2, f"DOC{i}") for i in range(3)]


def test_batch_watermark(three_pdfs, tmp_path, capsys):
    out_dir = tmp_path / "out"
    assert run("batch", "watermark", *three_pdfs, "--text", "BULK", "--angle", "0",
               "-O", out_dir) == 0
    outs = sorted(out_dir.glob("*.pdf"))
    assert len(outs) == 3
    assert outs[0].name == "doc0_watermarked.pdf"
    assert "BULK" in page_text(outs[0], 0)
    assert "3/3 file(s) processed." in capsys.readouterr().out


def test_batch_encrypt_default_location(three_pdfs, tmp_path):
    assert run("batch", "encrypt", *three_pdfs, "--set-password", "pw") == 0
    for i in range(3):
        enc = tmp_path / f"doc{i}_encrypted.pdf"
        assert PdfReader(str(enc)).is_encrypted


def test_batch_continues_after_failure(three_pdfs, tmp_path, capsys):
    ghost = tmp_path / "ghost.pdf"
    assert run("batch", "optimize", three_pdfs[0], ghost, three_pdfs[1]) == 1
    out = capsys.readouterr().out
    assert "FAIL" in out
    assert "2/3 file(s) processed." in out
    assert (tmp_path / "doc0_optimized.pdf").exists()


def test_batch_rotate(three_pdfs, tmp_path):
    assert run("batch", "rotate", three_pdfs[0], "-d", "90") == 0
    out = tmp_path / "doc0_rotated.pdf"
    assert PdfReader(str(out)).pages[0].rotation == 90


def test_batch_requires_operation(capsys):
    with pytest.raises(SystemExit) as exc:
        run("batch")
    assert exc.value.code == 2
