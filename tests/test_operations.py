import csv

import pytest
from conftest import ASSET_FILE_COUNT, ASSET_PAGE_COUNT, make_pdf
from helpers import all_text, npages, page_size, page_text
from pypdf import PdfReader

from pdfworkbench.errors import WorkbenchError
from pdfworkbench.operations import (
    combine_files,
    crop_pdf,
    delete_pages,
    extract_images,
    insert_pdf,
    interleave_pdfs,
    merge_files,
    nup_pdf,
    optimize_pdf,
    rotate_pages,
    scale_pdf,
    select_pages,
    split_pdf,
)
from pdfworkbench.utils import discover_supported_files

# ---------- combine / merge ----------

def test_combine_folder(assets, tmp_path):
    files = discover_supported_files(assets)
    assert len(files) == ASSET_FILE_COUNT
    out, audit = combine_files(files, tmp_path / "combined.pdf")
    assert npages(out) == ASSET_PAGE_COUNT
    assert "INVOICE_P1" in page_text(out, 0)
    assert "RECEIPT_P3" in page_text(out, 7)       # pages 6-8 are the receipt
    assert "CONTRACT_P2" in page_text(out, 18)     # last page
    rows = list(csv.DictReader(audit.open(encoding="utf-8-sig")))
    assert len(rows) == ASSET_PAGE_COUNT
    assert rows[0]["source_file"].endswith("001_invoice.pdf")
    assert rows[0]["action"] == "combine"


def test_combine_adds_bookmarks_per_file(assets, tmp_path):
    files = discover_supported_files(assets)
    out, _ = combine_files(files, tmp_path / "combined.pdf")
    reader = PdfReader(str(out))
    titles = [item.title for item in reader.outline]
    assert titles == [f.stem for f in files]
    # first bookmark points at page 0, receipt bookmark at page 5
    assert reader.get_destination_page_number(reader.outline[0]) == 0
    assert reader.get_destination_page_number(reader.outline[1]) == 5


def test_combine_without_bookmarks_or_audit(assets, tmp_path):
    files = discover_supported_files(assets)
    out, audit = combine_files(files, tmp_path / "c.pdf", bookmarks=False, audit=False)
    assert audit is None
    assert PdfReader(str(out)).outline == []


def test_combine_empty_list(tmp_path):
    with pytest.raises(WorkbenchError):
        combine_files([], tmp_path / "x.pdf")


def test_merge_explicit_order(receipt_pdf, invoice_pdf, tmp_path):
    out, _ = merge_files([receipt_pdf, invoice_pdf], tmp_path / "m.pdf")
    assert npages(out) == 8
    assert "RECEIPT_P1" in page_text(out, 0)
    assert "INVOICE_P1" in page_text(out, 3)


def test_merge_missing_file(invoice_pdf, tmp_path):
    with pytest.raises(WorkbenchError, match="not found"):
        merge_files([invoice_pdf, tmp_path / "ghost.pdf"], tmp_path / "m.pdf")


def test_merge_mixed_pdf_and_image(invoice_pdf, photo_jpg, tmp_path):
    out, _ = merge_files([photo_jpg, invoice_pdf], tmp_path / "m.pdf")
    assert npages(out) == 6


# ---------- select / delete / rotate ----------

def test_select_pages_subset_and_order(invoice_pdf, tmp_path):
    out, audit = select_pages(invoice_pdf, tmp_path / "sel.pdf", "1-3,last")
    assert npages(out) == 4
    assert "INVOICE_P5" in page_text(out, 3)
    assert audit is not None


def test_select_pages_reverse(invoice_pdf, tmp_path):
    out, _ = select_pages(invoice_pdf, tmp_path / "rev.pdf", "last-1")
    assert "INVOICE_P5" in page_text(out, 0)
    assert "INVOICE_P1" in page_text(out, 4)


def test_select_pages_duplicates(invoice_pdf, tmp_path):
    out, _ = select_pages(invoice_pdf, tmp_path / "dup.pdf", "2,2")
    assert npages(out) == 2
    assert "INVOICE_P2" in page_text(out, 1)


def test_delete_pages(invoice_pdf, tmp_path):
    out, _ = delete_pages(invoice_pdf, tmp_path / "del.pdf", "2,4")
    assert npages(out) == 3
    assert "INVOICE_P3" in page_text(out, 1)


def test_delete_all_pages_rejected(receipt_pdf, tmp_path):
    with pytest.raises(WorkbenchError, match="every page"):
        delete_pages(receipt_pdf, tmp_path / "x.pdf", "all")


def test_rotate_even_pages(invoice_pdf, tmp_path):
    out, _ = rotate_pages(invoice_pdf, tmp_path / "rot.pdf", "even", 90)
    rots = [p.rotation for p in PdfReader(str(out)).pages]
    assert rots == [0, 90, 0, 90, 0]


def test_rotate_zero_rejected(invoice_pdf, tmp_path):
    with pytest.raises(WorkbenchError):
        rotate_pages(invoice_pdf, tmp_path / "x.pdf", "all", 0)
    with pytest.raises(WorkbenchError):
        rotate_pages(invoice_pdf, tmp_path / "x.pdf", "all", 45)


# ---------- split ----------

def test_split_per_page(receipt_pdf, tmp_path):
    outs = split_pdf(receipt_pdf, tmp_path / "parts")
    assert len(outs) == 3
    assert all(npages(p) == 1 for p in outs)


def test_split_groups(invoice_pdf, tmp_path):
    outs = split_pdf(invoice_pdf, tmp_path / "parts", groups="1-2;3-last")
    assert [npages(p) for p in outs] == [2, 3]
    assert "INVOICE_P3" in page_text(outs[1], 0)


def test_split_every_n(invoice_pdf, tmp_path):
    outs = split_pdf(invoice_pdf, tmp_path / "parts", every=2)
    assert [npages(p) for p in outs] == [2, 2, 1]


def test_split_every_invalid(invoice_pdf, tmp_path):
    with pytest.raises(WorkbenchError):
        split_pdf(invoice_pdf, tmp_path / "parts", every=0)


# ---------- insert / interleave ----------

def test_insert_in_middle(invoice_pdf, receipt_pdf, tmp_path):
    out, _ = insert_pdf(invoice_pdf, receipt_pdf, tmp_path / "ins.pdf", at=3)
    assert npages(out) == 8
    assert "INVOICE_P2" in page_text(out, 1)
    assert "RECEIPT_P1" in page_text(out, 2)
    assert "INVOICE_P3" in page_text(out, 5)


def test_insert_append_by_default(invoice_pdf, receipt_pdf, tmp_path):
    out, _ = insert_pdf(invoice_pdf, receipt_pdf, tmp_path / "app.pdf")
    assert "RECEIPT_P1" in page_text(out, 5)


def test_insert_subset_at_front(invoice_pdf, receipt_pdf, tmp_path):
    out, _ = insert_pdf(invoice_pdf, receipt_pdf, tmp_path / "f.pdf", at=1, pages="2")
    assert npages(out) == 6
    assert "RECEIPT_P2" in page_text(out, 0)
    assert "INVOICE_P1" in page_text(out, 1)


def test_insert_position_out_of_range(invoice_pdf, receipt_pdf, tmp_path):
    with pytest.raises(WorkbenchError):
        insert_pdf(invoice_pdf, receipt_pdf, tmp_path / "x.pdf", at=99)


def test_interleave(invoice_pdf, receipt_pdf, tmp_path):
    out, _ = interleave_pdfs(invoice_pdf, receipt_pdf, tmp_path / "il.pdf")
    assert npages(out) == 8
    assert "INVOICE_P1" in page_text(out, 0)
    assert "RECEIPT_P1" in page_text(out, 1)
    assert "INVOICE_P2" in page_text(out, 2)
    # leftovers appended after the shorter file runs out
    assert "INVOICE_P5" in page_text(out, 7)


def test_interleave_reverse_second(tmp_path):
    fronts = make_pdf(tmp_path / "fronts.pdf", 3, "FRONT")
    backs = make_pdf(tmp_path / "backs.pdf", 3, "BACK")
    out, _ = interleave_pdfs(fronts, backs, tmp_path / "duplex.pdf", reverse_second=True)
    # duplex order: F1 B3 F2 B2 F3 B1
    assert "FRONT_P1" in page_text(out, 0)
    assert "BACK_P3" in page_text(out, 1)
    assert "BACK_P1" in page_text(out, 5)


# ---------- n-up / crop / scale ----------

def test_nup_4_per_sheet(invoice_pdf, tmp_path):
    out = nup_pdf(invoice_pdf, tmp_path / "nup.pdf", per_sheet=4)
    assert npages(out) == 2          # 5 pages -> 2 sheets
    assert page_size(out, 0) == (612.0, 792.0)
    text = all_text(out)
    for n in range(1, 6):
        assert f"INVOICE_P{n}" in text


def test_nup_2_uses_landscape(invoice_pdf, tmp_path):
    out = nup_pdf(invoice_pdf, tmp_path / "nup2.pdf", per_sheet=2)
    assert npages(out) == 3
    assert page_size(out, 0) == (792.0, 612.0)


def test_nup_invalid_count(invoice_pdf, tmp_path):
    with pytest.raises(WorkbenchError):
        nup_pdf(invoice_pdf, tmp_path / "x.pdf", per_sheet=3)


def test_crop_margins(invoice_pdf, tmp_path):
    out = crop_pdf(invoice_pdf, tmp_path / "crop.pdf", (72.0, 36.0, 72.0, 36.0))
    w, h = page_size(out, 0)
    assert (w, h) == (612.0 - 72.0, 792.0 - 144.0)


def test_crop_subset_only(invoice_pdf, tmp_path):
    out = crop_pdf(invoice_pdf, tmp_path / "crop1.pdf", (72.0, 72.0, 72.0, 72.0), spec="1")
    assert page_size(out, 0) == (612.0 - 144.0, 792.0 - 144.0)
    assert page_size(out, 1) == (612.0, 792.0)


def test_crop_too_much_rejected(invoice_pdf, tmp_path):
    with pytest.raises(WorkbenchError, match="half an inch"):
        crop_pdf(invoice_pdf, tmp_path / "x.pdf", (400.0, 400.0, 400.0, 400.0))


def test_scale_a4_to_letter(tmp_path):
    src = make_pdf(tmp_path / "a4.pdf", 2, "A4DOC", size=(595.276, 841.89))
    out = scale_pdf(src, tmp_path / "scaled.pdf", "letter")
    assert page_size(out, 0) == (612.0, 792.0)
    assert "A4DOC_P1" in page_text(out, 0)


def test_scale_landscape_keeps_orientation(tmp_path):
    src = make_pdf(tmp_path / "wide.pdf", 1, "WIDE", size=(842.0, 595.0))
    out = scale_pdf(src, tmp_path / "scaled.pdf", "letter")
    assert page_size(out, 0) == (792.0, 612.0)


# ---------- optimize / extract images ----------

def test_optimize_lossless_preserves_content(invoice_pdf, tmp_path):
    out = optimize_pdf(invoice_pdf, tmp_path / "opt.pdf")
    assert npages(out) == 5
    assert "INVOICE_P3" in page_text(out, 2)


def test_optimize_image_quality_shrinks(tmp_path):
    # Build a PDF holding an incompressible (random) PNG; the lossy JPEG
    # re-encode must beat PNG's lossless Flate on noise.
    import os

    from PIL import Image
    big = Image.frombytes("RGB", (900, 900), os.urandom(900 * 900 * 3))
    src_png = tmp_path / "noise.png"
    big.save(src_png)
    from pdfworkbench.imaging import images_to_pdfs
    src_pdf = images_to_pdfs(src_png, output_pdf=tmp_path / "noise.pdf")[0]
    out = optimize_pdf(src_pdf, tmp_path / "small.pdf", image_quality=25)
    assert out.stat().st_size < src_pdf.stat().st_size
    assert npages(out) == 1


def test_optimize_quality_range(invoice_pdf, tmp_path):
    with pytest.raises(WorkbenchError):
        optimize_pdf(invoice_pdf, tmp_path / "x.pdf", image_quality=0)
    with pytest.raises(WorkbenchError):
        optimize_pdf(invoice_pdf, tmp_path / "x.pdf", image_quality=101)


def test_extract_images_roundtrip(photo_jpg, tmp_path):
    from PIL import Image

    from pdfworkbench.imaging import images_to_pdfs
    pdf = images_to_pdfs(photo_jpg, output_pdf=tmp_path / "photo.pdf")[0]
    outs = extract_images(pdf, tmp_path / "extracted")
    assert len(outs) >= 1
    with Image.open(outs[0]) as img:
        assert img.size[0] > 100


def test_extract_images_none_found(invoice_pdf, tmp_path):
    with pytest.raises(WorkbenchError, match="No extractable"):
        extract_images(invoice_pdf, tmp_path / "none")
