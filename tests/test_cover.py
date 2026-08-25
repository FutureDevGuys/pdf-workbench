from helpers import npages, page_text

from pdfworkbench.cover import create_cover_sheet, wrap_text


def test_cover_sheet_fields_rendered(tmp_path):
    out = create_cover_sheet(tmp_path / "cover.pdf", title="Submission Packet",
                             fields=[("Vendor", "Acme Corp"),
                                     ("Reference", "REF-9919"),
                                     ("Amount", "$1,234.56")])
    text = page_text(out, 0)
    assert "Submission Packet" in text
    assert "Vendor" in text and "Acme Corp" in text
    assert "REF-9919" in text


def test_cover_sheet_long_values_wrap(tmp_path):
    long_value = "word " * 120
    out = create_cover_sheet(tmp_path / "cover.pdf",
                             fields=[(f"Field{i}", long_value) for i in range(10)])
    assert npages(out) >= 2  # overflows onto a second page rather than clipping


def test_cover_autonumbers_instead_of_clobbering(tmp_path):
    first = create_cover_sheet(tmp_path / "c.pdf")
    second = create_cover_sheet(tmp_path / "c.pdf")
    assert first != second
    assert second.name == "c_2.pdf"
    third = create_cover_sheet(tmp_path / "c.pdf", overwrite=True)
    assert third == first


def test_wrap_text():
    assert wrap_text("") == []
    assert wrap_text("one two", max_chars=80) == ["one two"]
    lines = wrap_text("aaa bbb ccc", max_chars=7)
    assert lines == ["aaa bbb", "ccc"]
