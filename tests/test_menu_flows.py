"""End-to-end scripted flows for every interactive menu action.

Each test drives menu.run() with a queued answer script (see the
feed_input fixture) and asserts on the produced artifacts, exactly as a
user at the keyboard would experience it."""
import pytest
from conftest import ASSET_PAGE_COUNT, make_pdf
from helpers import npages, page_size, page_text
from pypdf import PdfReader

from pdfworkbench import menu


@pytest.fixture(autouse=True)
def no_color(monkeypatch):
    monkeypatch.setattr(menu, "USE_COLOR", False)


# ---------- build & combine ----------

def test_scan_flow(assets, feed_input, capsys):
    feed_input("1", str(assets), "n", "n", "q")
    menu.run()
    out = capsys.readouterr().out
    assert "001_invoice.pdf" in out
    assert "Files in combine order (9):" in out


def test_merge_flow(invoice_pdf, receipt_pdf, tmp_path, feed_input):
    out = tmp_path / "menu_merge.pdf"
    feed_input(
        "3",
        str(receipt_pdf), str(invoice_pdf), "",   # files, blank ends the list
        str(out),
        "y",                                      # standard image settings
        "n",                                      # don't open
        "q",
    )
    menu.run()
    assert npages(out) == 8
    assert "RECEIPT_P1" in page_text(out, 0)


def test_merge_flow_rejects_missing_then_continues(invoice_pdf, tmp_path,
                                                   feed_input, capsys):
    out = tmp_path / "m.pdf"
    feed_input("3", str(tmp_path / "ghost.pdf"), str(invoice_pdf), "",
               str(out), "y", "n", "q")
    menu.run()
    assert "Not found" in capsys.readouterr().out
    assert npages(out) == 5


def test_merge_flow_nothing_entered(feed_input, capsys):
    feed_input("3", "", "q")
    menu.run()
    assert "Nothing to merge." in capsys.readouterr().out


def test_manifest_then_build_flow(assets, tmp_path, feed_input, monkeypatch):
    monkeypatch.setattr(menu, "open_default", lambda p: None)
    csv_path = tmp_path / "menu_manifest.csv"
    built = tmp_path / "menu_built.pdf"
    feed_input(
        "4", str(assets), str(csv_path), "n", "n", "n",   # create, don't open
        "5", str(csv_path), str(built), "n", "y", "n",    # build from it
        "q",
    )
    menu.run()
    assert csv_path.exists()
    assert npages(built) == ASSET_PAGE_COUNT


def test_combine_flow_with_cover_and_toc(assets, tmp_path, feed_input):
    out = tmp_path / "packet.pdf"
    feed_input(
        "2", str(assets), "n", "n", "y", "y", str(out),
        "y",                       # cover sheet...
        "Quarterly Packet",        # ...title
        "Owner", "Finance", "",    # one labeled field, blank ends
        "y",                       # table of contents
        "n",                       # don't open
        "q",
    )
    menu.run()
    assert npages(out) == ASSET_PAGE_COUNT + 2
    assert "Quarterly Packet" in page_text(out, 0)
    assert "Contents" in page_text(out, 1)


# ---------- page editing ----------

def test_delete_flow(invoice_pdf, tmp_path, feed_input):
    out = tmp_path / "menu_del.pdf"
    feed_input("7", str(invoice_pdf), "2,4", str(out), "n", "q")
    menu.run()
    assert npages(out) == 3


def test_split_every_flow(invoice_pdf, tmp_path, feed_input, capsys):
    feed_input("9", str(invoice_pdf), "every", str(tmp_path / "parts"), "2", "q")
    menu.run()
    assert "Created 3 split PDF(s):" in capsys.readouterr().out


def test_split_groups_flow(invoice_pdf, tmp_path, feed_input, capsys):
    feed_input("9", str(invoice_pdf), "groups", str(tmp_path / "parts"),
               "1-2;3-last", "q")
    menu.run()
    assert "Created 2 split PDF(s):" in capsys.readouterr().out


def test_split_by_size_flow(invoice_pdf, tmp_path, feed_input, capsys):
    feed_input("9", str(invoice_pdf), "size", str(tmp_path / "parts"), "50", "q")
    menu.run()
    assert "Created 1 split PDF(s):" in capsys.readouterr().out


def test_split_by_bookmarks_flow(assets, tmp_path, feed_input, capsys):
    from pdfworkbench.operations import combine_files
    from pdfworkbench.utils import discover_supported_files
    combined, _ = combine_files(discover_supported_files(assets),
                                tmp_path / "c.pdf", audit=False)
    feed_input("9", str(combined), "bookmarks", str(tmp_path / "chapters"), "q")
    menu.run()
    assert "Created 9 split PDF(s):" in capsys.readouterr().out


def test_insert_flow(invoice_pdf, receipt_pdf, tmp_path, feed_input):
    out = tmp_path / "menu_insert.pdf"
    feed_input("10", str(invoice_pdf), str(receipt_pdf), "1", "3",
               str(out), "n", "q")
    menu.run()
    assert npages(out) == 6
    assert "RECEIPT_P1" in page_text(out, 2)


def test_interleave_flow(tmp_path, feed_input):
    fronts = make_pdf(tmp_path / "f.pdf", 2, "FRONT")
    backs = make_pdf(tmp_path / "b.pdf", 2, "BACK")
    out = tmp_path / "menu_duplex.pdf"
    feed_input("11", str(fronts), str(backs), "y", str(out), "n", "q")
    menu.run()
    assert "BACK_P2" in page_text(out, 1)  # reversed second file


def test_nup_flow(invoice_pdf, tmp_path, feed_input):
    out = tmp_path / "menu_nup.pdf"
    feed_input("12", str(invoice_pdf), "4", "", str(out), "n", "q")
    menu.run()
    assert npages(out) == 2


def test_crop_flow(invoice_pdf, tmp_path, feed_input):
    out = tmp_path / "menu_crop.pdf"
    feed_input("13", str(invoice_pdf), "1", "all", str(out), "n", "q")
    menu.run()
    assert page_size(out, 0) == (612.0 - 144.0, 792.0 - 144.0)


def test_scale_flow(tmp_path, feed_input):
    src = make_pdf(tmp_path / "a4.pdf", 1, "A4", size=(595.276, 841.89))
    out = tmp_path / "menu_scaled.pdf"
    feed_input("14", str(src), "letter", str(out), "n", "q")
    menu.run()
    assert page_size(out, 0) == (612.0, 792.0)


# ---------- convert & extract ----------

def test_images_to_pdf_flow(photo_jpg, tmp_path, feed_input, capsys):
    feed_input("15", str(photo_jpg), str(tmp_path / "out"), "y", "q")
    menu.run()
    assert "Created 1 PDF(s):" in capsys.readouterr().out
    assert (tmp_path / "out" / "003_photo.pdf").exists()


def test_pdf_to_images_flow(invoice_pdf, tmp_path, feed_input, capsys):
    pytest.importorskip("pypdfium2")
    feed_input("16", str(invoice_pdf), "1-2", "72", "png",
               str(tmp_path / "imgs"), "q")
    menu.run()
    assert "Created 2 image(s):" in capsys.readouterr().out


def test_text_flow(invoice_pdf, tmp_path, feed_input):
    out = tmp_path / "menu_text.txt"
    feed_input("17", str(invoice_pdf), "all", str(out), "q")
    menu.run()
    assert "INVOICE_P3" in out.read_text(encoding="utf-8")


def test_extract_images_flow(photo_jpg, tmp_path, feed_input, capsys):
    from pdfworkbench.imaging import images_to_pdfs
    pdf = images_to_pdfs(photo_jpg, output_pdf=tmp_path / "p.pdf")[0]
    feed_input("18", str(pdf), "all", str(tmp_path / "imgs"), "q")
    menu.run()
    assert "Extracted 1 image(s)" in capsys.readouterr().out


def test_ocr_flow_tool_missing(feed_input, capsys, monkeypatch):
    import pdfworkbench.ocr as ocr_mod
    monkeypatch.setattr(ocr_mod, "ocrmypdf_available", lambda: False)
    feed_input("19", "q")
    menu.run()
    assert "ocrmypdf" in capsys.readouterr().out


# ---------- stamp & decorate ----------

def test_pagenum_flow_with_bates(invoice_pdf, tmp_path, feed_input):
    out = tmp_path / "menu_bates.pdf"
    feed_input(
        "21", str(invoice_pdf),
        "{bates}",            # template -> triggers bates questions
        "bottom-right", "1", "all",
        "EXH-", "100", "5",   # bates prefix / start / width
        str(out), "n", "q",
    )
    menu.run()
    assert "EXH-00100" in page_text(out, 0)


def test_image_stamp_flow(invoice_pdf, photo_jpg, tmp_path, feed_input):
    out = tmp_path / "menu_stamp.pdf"
    feed_input("22", str(invoice_pdf), str(photo_jpg), "top-left", "1",
               "1", str(out), "n", "q")
    menu.run()
    assert len(PdfReader(str(out)).pages[0].images) == 1


def test_cover_flow(tmp_path, feed_input):
    out = tmp_path / "menu_cover.pdf"
    feed_input("23", str(out), "Case File", "Court", "District 9", "", "n", "q")
    menu.run()
    text = page_text(out, 0)
    assert "Case File" in text and "District 9" in text


# ---------- secure & inspect ----------

def test_encrypt_flow(invoice_pdf, tmp_path, feed_input, monkeypatch):
    monkeypatch.setattr("getpass.getpass", lambda prompt="": "menu-pw")
    out = tmp_path / "menu_enc.pdf"
    feed_input("24", str(invoice_pdf), "y", str(out), "n", "q")
    menu.run()
    reader = PdfReader(str(out))
    assert reader.is_encrypted
    assert reader.decrypt("menu-pw")


def test_encrypt_flow_password_mismatch(invoice_pdf, feed_input, capsys,
                                        monkeypatch):
    answers = iter(["one", "two"])
    monkeypatch.setattr("getpass.getpass", lambda prompt="": next(answers))
    feed_input("24", str(invoice_pdf), "q")
    menu.run()
    assert "do not match" in capsys.readouterr().out


def test_encrypt_flow_restricted_permissions(invoice_pdf, tmp_path, feed_input,
                                             monkeypatch):
    monkeypatch.setattr("getpass.getpass", lambda prompt="": "pw")
    out = tmp_path / "menu_ro.pdf"
    feed_input("24", str(invoice_pdf), "n", "print,copy", str(out), "n", "q")
    menu.run()
    assert PdfReader(str(out)).is_encrypted


def test_decrypt_flow(encrypted_pdf, tmp_path, feed_input, monkeypatch):
    monkeypatch.setattr("getpass.getpass", lambda prompt="": "hunter2")
    out = tmp_path / "menu_dec.pdf"
    feed_input("25", str(encrypted_pdf), str(out), "n", "q")
    menu.run()
    assert not PdfReader(str(out)).is_encrypted
    assert "SECRET_P1" in page_text(out, 0)


def test_meta_flow_edit(invoice_pdf, tmp_path, feed_input):
    out = tmp_path / "menu_meta.pdf"
    feed_input(
        "26", str(invoice_pdf),
        "y",                                # edit metadata
        "Menu Title", "", "", "", "", "",   # title set, rest left as-is
        str(out), "n", "q",
    )
    menu.run()
    assert PdfReader(str(out)).metadata.title == "Menu Title"


def test_meta_flow_view_only(invoice_pdf, feed_input, capsys):
    feed_input("26", str(invoice_pdf), "n", "q")
    menu.run()
    assert "Pages:       5" in capsys.readouterr().out


def test_bookmarks_flow_add_from_csv(invoice_pdf, tmp_path, feed_input, capsys):
    csv_path = tmp_path / "bm.csv"
    csv_path.write_text("title,page,level\nIntro,1,0\nDeep,3,1\n", encoding="utf-8")
    out = tmp_path / "menu_bm.pdf"
    feed_input("28", str(invoice_pdf), "y", str(csv_path), str(out), "n",
               "28", str(out), "n",     # list them again
               "q")
    menu.run()
    assert "Deep  ->  p.3" in capsys.readouterr().out


def test_attachments_flow_add_then_extract(invoice_pdf, tmp_path, feed_input,
                                           capsys):
    note = tmp_path / "note.txt"
    note.write_text("menu attachment", encoding="utf-8")
    with_attachment = tmp_path / "menu_att.pdf"
    feed_input(
        "29", str(invoice_pdf), "add", str(note), "", str(with_attachment), "n",
        "29", str(with_attachment), "extract", str(tmp_path / "out"),
        "q",
    )
    menu.run()
    assert "Extracted 1 file(s)" in capsys.readouterr().out
    assert (tmp_path / "out" / "note.txt").read_text(encoding="utf-8") \
        == "menu attachment"


def test_forms_flow_fill(form_pdf, tmp_path, feed_input):
    out = tmp_path / "menu_form.pdf"
    feed_input(
        "30", str(form_pdf),
        "y",                  # fill now
        "Menu User", "",      # full_name, skip agree
        "n",                  # don't flatten
        str(out), "n", "q",
    )
    menu.run()
    assert PdfReader(str(out)).get_fields()["full_name"].get("/V") == "Menu User"


def test_forms_flow_no_fields(invoice_pdf, feed_input, capsys):
    feed_input("30", str(invoice_pdf), "q")
    menu.run()
    assert "no form fields" in capsys.readouterr().out


def test_compare_flow_identical(invoice_pdf, tmp_path, feed_input, capsys):
    copy = tmp_path / "copy.pdf"
    copy.write_bytes(invoice_pdf.read_bytes())
    feed_input("31", str(invoice_pdf), str(copy), "q")
    menu.run()
    assert "identical" in capsys.readouterr().out


def test_compare_flow_different(invoice_pdf, tmp_path, feed_input, capsys):
    from pdfworkbench.stamp import watermark_pdf
    changed = watermark_pdf(invoice_pdf, tmp_path / "wm.pdf", "DELTA",
                            spec="2", angle=0)
    feed_input("31", str(invoice_pdf), str(changed), "n", "n", "q")
    menu.run()
    assert "Pages with text differences: 2" in capsys.readouterr().out


# ---------- maintain ----------

def test_optimize_flow(invoice_pdf, tmp_path, feed_input, capsys):
    out = tmp_path / "menu_opt.pdf"
    feed_input("32", str(invoice_pdf), "n", str(out), "n", "q")
    menu.run()
    assert "Size:" in capsys.readouterr().out
    assert npages(out) == 5


def test_remove_blanks_flow(tmp_path, feed_input, capsys):
    pytest.importorskip("pypdfium2")
    from reportlab.pdfgen import canvas as rl_canvas
    pdf = tmp_path / "scan.pdf"
    c = rl_canvas.Canvas(str(pdf), pagesize=(612, 792))
    c.drawString(72, 700, "KEEP_ME")
    c.showPage()
    c.showPage()  # blank
    c.save()
    out = tmp_path / "menu_clean.pdf"
    feed_input("34", str(pdf), "y", str(out), "n", "q")
    menu.run()
    assert "Blank page(s): 2" in capsys.readouterr().out
    assert npages(out) == 1


def test_open_file_flow(invoice_pdf, feed_input, monkeypatch):
    opened = []
    monkeypatch.setattr(menu, "open_default", lambda p: opened.append(p))
    feed_input("36", str(invoice_pdf), "q")
    menu.run()
    assert opened and opened[0].name == "001_invoice.pdf"


def test_cli_reference_flow(feed_input, capsys):
    feed_input("37", "q")
    menu.run()
    assert "watermark --help" in capsys.readouterr().out


# ---------- prompt helper edge cases ----------

def test_ask_int_retries_on_garbage(feed_input, capsys):
    feed_input("not-a-number", "7")
    assert menu.ask_int("Number", 1) == 7
    assert "whole number" in capsys.readouterr().out


def test_ask_int_enforces_bounds(feed_input, capsys):
    feed_input("99", "3")
    assert menu.ask_int("Number", 1, lo=1, hi=5) == 3
    assert "between 1 and 5" in capsys.readouterr().out


def test_ask_float_retries(feed_input):
    feed_input("abc", "2.5")
    assert menu.ask_float("Value", 1.0) == 2.5


def test_ask_choice_retries(feed_input, capsys):
    feed_input("maybe", "png")
    assert menu.ask_choice("Format", ["png", "jpg"], "png") == "png"
    assert "Choose one of" in capsys.readouterr().out


def test_ask_yes_no_retries(feed_input, capsys):
    feed_input("dunno", "y")
    assert menu.ask_yes_no("Sure") is True
    assert "answer y or n" in capsys.readouterr().out


def test_ask_path_requires_value(feed_input, capsys, tmp_path):
    target = tmp_path / "exists.txt"
    target.touch()
    feed_input("", str(target))
    assert menu.ask_path("File", must_exist=True) == target
    assert "path is needed" in capsys.readouterr().out


def test_out_pdf_overwrite_prompt(tmp_path, feed_input):
    existing = tmp_path / "taken.pdf"
    existing.write_bytes(b"x")
    feed_input(str(existing), "n")          # decline overwrite -> autonumber
    assert menu._out_pdf("Out", tmp_path / "default.pdf") == tmp_path / "taken_2.pdf"
    feed_input(str(existing), "y")          # accept overwrite
    assert menu._out_pdf("Out", tmp_path / "default.pdf") == existing


def test_custom_image_settings_flow(feed_input):
    feed_input("n", "a4", "0.5", "y")
    opts = menu._image_opts()
    assert opts.page_size == "a4"
    assert opts.margin_pts == 36.0
