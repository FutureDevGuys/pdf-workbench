"""End-to-end CLI tests: every subcommand through cli.main()."""
import json
from unittest.mock import patch

import pytest
from conftest import ASSET_PAGE_COUNT
from helpers import npages, page_size, page_text
from pypdf import PdfReader

from pdfworkbench.cli import main


def run(*argv):
    return main([str(a) for a in argv])


def test_version_flag(capsys):
    with pytest.raises(SystemExit) as exc:
        run("--version")
    assert exc.value.code == 0
    assert "PDF Workbench" in capsys.readouterr().out


def test_deps_status(capsys):
    assert run("deps") == 0
    assert "pypdf" in capsys.readouterr().out


def test_scan(assets, capsys):
    assert run("scan", assets) == 0
    out = capsys.readouterr().out
    assert "001_invoice.pdf" in out
    assert "008_anim.gif" in out


def test_scan_empty(tmp_path, capsys):
    assert run("scan", tmp_path) == 1


def test_combine(assets, tmp_path, capsys):
    out = tmp_path / "packet.pdf"
    assert run("combine", assets, "-o", out) == 0
    assert npages(out) == ASSET_PAGE_COUNT
    assert (tmp_path / "packet_audit.csv").exists()


def test_combine_with_cover(assets, tmp_path):
    out = tmp_path / "packet.pdf"
    assert run("combine", assets, "-o", out, "--add-cover",
               "--title", "Weekly Packet", "--field", "Owner=Sam") == 0
    assert npages(out) == ASSET_PAGE_COUNT + 1
    first = page_text(out, 0)
    assert "Weekly Packet" in first and "Sam" in first


def test_merge(invoice_pdf, receipt_pdf, tmp_path):
    out = tmp_path / "m.pdf"
    assert run("merge", receipt_pdf, invoice_pdf, "-o", out, "--no-audit") == 0
    assert npages(out) == 8
    assert "RECEIPT_P1" in page_text(out, 0)


def test_manifest_and_build(assets, tmp_path):
    csv_out = tmp_path / "m.csv"
    assert run("manifest", assets, "-o", csv_out) == 0
    assert csv_out.exists()
    pdf_out = tmp_path / "built.pdf"
    assert run("build", csv_out, "-o", pdf_out) == 0
    assert npages(pdf_out) == ASSET_PAGE_COUNT


def test_extract(invoice_pdf, tmp_path):
    out = tmp_path / "ex.pdf"
    assert run("extract", invoice_pdf, "-p", "last-1", "-o", out) == 0
    assert "INVOICE_P5" in page_text(out, 0)


def test_extract_requires_pages(invoice_pdf, capsys):
    with pytest.raises(SystemExit) as exc:
        run("extract", invoice_pdf)
    assert exc.value.code == 2


def test_delete(invoice_pdf, tmp_path):
    out = tmp_path / "d.pdf"
    assert run("delete", invoice_pdf, "-p", "1,5", "-o", out) == 0
    assert npages(out) == 3


def test_rotate(invoice_pdf, tmp_path):
    out = tmp_path / "r.pdf"
    assert run("rotate", invoice_pdf, "-p", "all", "-d", "180", "-o", out) == 0
    assert PdfReader(str(out)).pages[0].rotation == 180


def test_split(invoice_pdf, tmp_path):
    assert run("split", invoice_pdf, "--every", "2", "-O", tmp_path / "parts") == 0
    assert len(list((tmp_path / "parts").glob("*.pdf"))) == 3


def test_insert(invoice_pdf, receipt_pdf, tmp_path):
    out = tmp_path / "i.pdf"
    assert run("insert", invoice_pdf, receipt_pdf, "--at", "1", "-o", out) == 0
    assert "RECEIPT_P1" in page_text(out, 0)


def test_interleave(invoice_pdf, receipt_pdf, tmp_path):
    out = tmp_path / "il.pdf"
    assert run("interleave", invoice_pdf, receipt_pdf, "-o", out) == 0
    assert "RECEIPT_P1" in page_text(out, 1)


def test_nup(invoice_pdf, tmp_path):
    out = tmp_path / "n.pdf"
    assert run("nup", invoice_pdf, "-n", "4", "-o", out) == 0
    assert npages(out) == 2


def test_crop(invoice_pdf, tmp_path):
    out = tmp_path / "c.pdf"
    assert run("crop", invoice_pdf, "--margins", "0.5", "-o", out) == 0
    assert page_size(out, 0) == (612.0 - 72.0, 792.0 - 72.0)


def test_scale(invoice_pdf, tmp_path):
    out = tmp_path / "s.pdf"
    assert run("scale", invoice_pdf, "--size", "a4", "-o", out) == 0
    w, _h = page_size(out, 0)
    assert round(w) == 595


def test_images_to_pdf(photo_jpg, tmp_path):
    out = tmp_path / "photo.pdf"
    assert run("images-to-pdf", photo_jpg, "-o", out) == 0
    assert npages(out) == 1


def test_pdf_to_images(invoice_pdf, tmp_path):
    pytest.importorskip("pypdfium2")
    assert run("pdf-to-images", invoice_pdf, "-O", tmp_path / "imgs",
               "-p", "1-2", "--dpi", "72") == 0
    assert len(list((tmp_path / "imgs").glob("*.png"))) == 2


def test_text_to_stdout(invoice_pdf, capsys):
    assert run("text", invoice_pdf, "-p", "2") == 0
    assert "INVOICE_P2" in capsys.readouterr().out


def test_text_to_file(invoice_pdf, tmp_path):
    out = tmp_path / "t.txt"
    assert run("text", invoice_pdf, "-o", out) == 0
    assert "INVOICE_P4" in out.read_text(encoding="utf-8")


def test_extract_images(photo_jpg, tmp_path):
    src = tmp_path / "photo.pdf"
    run("images-to-pdf", photo_jpg, "-o", src)
    assert run("extract-images", src, "-O", tmp_path / "imgs") == 0
    assert len(list((tmp_path / "imgs").iterdir())) >= 1


def test_watermark(invoice_pdf, tmp_path):
    out = tmp_path / "w.pdf"
    assert run("watermark", invoice_pdf, "--text", "TOPSECRET",
               "--angle", "0", "-o", out) == 0
    assert "TOPSECRET" in page_text(out, 0)


def test_pagenum(invoice_pdf, tmp_path):
    out = tmp_path / "n.pdf"
    assert run("pagenum", invoice_pdf, "-o", out) == 0
    assert "Page 1 of 5" in page_text(out, 0)


def test_bates_alias(invoice_pdf, tmp_path):
    out = tmp_path / "b.pdf"
    assert run("bates", invoice_pdf, "--template", "{bates}",
               "--bates-prefix", "X-", "-o", out) == 0
    assert "X-000001" in page_text(out, 0)


def test_stamp(invoice_pdf, photo_jpg, tmp_path):
    out = tmp_path / "st.pdf"
    assert run("stamp", invoice_pdf, "--image", photo_jpg, "-p", "1", "-o", out) == 0
    assert len(PdfReader(str(out)).pages[0].images) == 1


def test_cover(tmp_path):
    out = tmp_path / "cover.pdf"
    assert run("cover", "-o", out, "--title", "Case File",
               "--field", "Case=12-B", "--field", "Court=District 9") == 0
    text = page_text(out, 0)
    assert "Case File" in text and "District 9" in text


def test_cover_bad_field(tmp_path, capsys):
    assert run("cover", "-o", tmp_path / "c.pdf", "--field", "nolabel") == 1
    assert "LABEL=VALUE" in capsys.readouterr().err


def test_encrypt_decrypt(invoice_pdf, tmp_path):
    enc = tmp_path / "e.pdf"
    assert run("encrypt", invoice_pdf, "--set-password", "pw123", "-o", enc) == 0
    assert PdfReader(str(enc)).is_encrypted
    dec = tmp_path / "d.pdf"
    assert run("decrypt", enc, "--password", "pw123", "-o", dec) == 0
    assert not PdfReader(str(dec)).is_encrypted
    assert "INVOICE_P1" in page_text(dec, 0)


def test_encrypt_with_allow(invoice_pdf, tmp_path):
    out = tmp_path / "e.pdf"
    assert run("encrypt", invoice_pdf, "--set-password", "pw",
               "--allow", "print,copy", "-o", out) == 0


def test_encrypt_prompts_when_password_value_is_omitted(invoice_pdf, tmp_path):
    out = tmp_path / "prompted.pdf"
    with patch("pdfworkbench.cli.getpass.getpass", side_effect=["pw123", "pw123"]):
        assert run("encrypt", invoice_pdf, "--set-password", "-o", out) == 0
    reader = PdfReader(str(out))
    assert reader.is_encrypted
    assert reader.decrypt("pw123") != 0


def test_encrypt_rejects_mismatched_prompted_passwords(invoice_pdf, tmp_path, capsys):
    out = tmp_path / "mismatch.pdf"
    with patch("pdfworkbench.cli.getpass.getpass", side_effect=["first", "second"]):
        assert run("encrypt", invoice_pdf, "--set-password", "-o", out) == 1
    assert "Passwords do not match" in capsys.readouterr().err
    assert not out.exists()


def test_meta_show_and_set(invoice_pdf, tmp_path, capsys):
    assert run("info", invoice_pdf) == 0
    assert "Pages:       5" in capsys.readouterr().out
    out = tmp_path / "m.pdf"
    assert run("meta", invoice_pdf, "--set", "title=Hello", "-o", out) == 0
    assert run("info", out) == 0
    assert "Hello" in capsys.readouterr().out


def test_bookmarks_list_and_add(assets, invoice_pdf, tmp_path, capsys):
    run("combine", assets, "-o", tmp_path / "c.pdf", "--no-audit")
    assert run("bookmarks", tmp_path / "c.pdf") == 0
    assert "001_invoice" in capsys.readouterr().out
    csv_path = tmp_path / "bm.csv"
    csv_path.write_text("title,page,level\nStart,1,0\nDeep,2,1\n", encoding="utf-8")
    out = tmp_path / "bm.pdf"
    assert run("bookmarks", invoice_pdf, "--add-csv", csv_path, "-o", out) == 0
    assert run("bookmarks", out) == 0
    assert "Deep" in capsys.readouterr().out


def test_attachments_cli(invoice_pdf, tmp_path, capsys):
    note = tmp_path / "note.txt"
    note.write_text("hi", encoding="utf-8")
    out = tmp_path / "with.pdf"
    assert run("attachments", invoice_pdf, "--add", note, "-o", out) == 0
    assert run("attachments", out) == 0
    assert "note.txt" in capsys.readouterr().out
    assert run("attachments", out, "--extract-to", tmp_path / "x") == 0
    assert (tmp_path / "x" / "note.txt").read_text(encoding="utf-8") == "hi"


def test_forms_cli(form_pdf, tmp_path, capsys):
    assert run("forms", form_pdf) == 0
    assert "full_name" in capsys.readouterr().out
    out = tmp_path / "f.pdf"
    assert run("forms", form_pdf, "--fill", "full_name=CLI User", "-o", out) == 0
    assert PdfReader(str(out)).get_fields()["full_name"].get("/V") == "CLI User"


def test_forms_fill_json(form_pdf, tmp_path):
    jf = tmp_path / "v.json"
    jf.write_text(json.dumps({"full_name": "From JSON"}), encoding="utf-8")
    out = tmp_path / "f.pdf"
    assert run("forms", form_pdf, "--fill-json", jf, "-o", out) == 0
    assert PdfReader(str(out)).get_fields()["full_name"].get("/V") == "From JSON"


def test_optimize(invoice_pdf, tmp_path, capsys):
    out = tmp_path / "o.pdf"
    assert run("optimize", invoice_pdf, "-o", out) == 0
    assert "Size:" in capsys.readouterr().out
    assert npages(out) == 5


def test_error_paths_return_1(tmp_path, capsys):
    assert run("info", tmp_path / "ghost.pdf") == 1
    assert "Error:" in capsys.readouterr().err
    assert run("combine", tmp_path) == 1  # empty folder


def test_unknown_command_exits_2():
    with pytest.raises(SystemExit) as exc:
        run("frobnicate")
    assert exc.value.code == 2


def test_output_autonumbering(invoice_pdf, tmp_path):
    out = tmp_path / "same.pdf"
    assert run("extract", invoice_pdf, "-p", "1", "-o", out) == 0
    assert run("extract", invoice_pdf, "-p", "1", "-o", out) == 0
    assert (tmp_path / "same_2.pdf").exists()
    assert run("extract", invoice_pdf, "-p", "1", "-o", out, "--overwrite") == 0
    assert not (tmp_path / "same_3.pdf").exists()
