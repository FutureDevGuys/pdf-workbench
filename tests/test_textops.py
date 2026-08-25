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
