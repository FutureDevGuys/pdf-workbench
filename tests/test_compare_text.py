from types import SimpleNamespace

import pytest

from pdfworkbench import compare
from pdfworkbench.cli import main
from pdfworkbench.errors import WorkbenchError


class FakePage:
    def __init__(self, text="", *, extraction_fails=False):
        self.text = text
        self.extraction_fails = extraction_fails

    def extract_text(self):
        if self.extraction_fails:
            raise ValueError("synthetic extraction failure")
        return self.text


def fake_readers(monkeypatch, tmp_path, first_pages, second_pages):
    first, second = (tmp_path / "first.pdf").resolve(), (tmp_path / "second.pdf").resolve()
    readers = {first: SimpleNamespace(pages=first_pages), second: SimpleNamespace(pages=second_pages)}
    monkeypatch.setattr(compare, "get_pdf_reader", lambda path, **_kwargs: readers[path])
    return first, second


def test_compare_successful_blank_pages_are_identical(monkeypatch, tmp_path):
    first, second = fake_readers(monkeypatch, tmp_path, [FakePage(None)], [FakePage("")])
    result = compare.compare_pdfs(first, second)
    assert result["identical"]
    assert result["differing_pages"] == []
    assert result["diffs"] == {}


@pytest.mark.parametrize("bad_side,page", [(0, 1), (1, 2)])
def test_compare_reports_failed_extraction_instead_of_a_match(
        monkeypatch, tmp_path, capsys, bad_side, page):
    blank_pages = [[FakePage(), FakePage()], [FakePage(), FakePage()]]
    blank_pages[bad_side][page - 1] = FakePage(extraction_fails=True)
    paths = fake_readers(monkeypatch, tmp_path, *blank_pages)
    expected = f"Could not extract text from {paths[bad_side]} (page {page})."
    with pytest.raises(WorkbenchError) as raised:
        compare.compare_pdfs(*paths)
    assert str(raised.value) == expected
    assert isinstance(raised.value.__cause__, ValueError)

    def reject_visual(*_args, **_kwargs):
        pytest.fail("comparison failure must not render a visual overlay")

    monkeypatch.setattr(compare, "render_visual_diffs", reject_visual)
    folder = tmp_path / "overlays"
    for options in ([], ["--json", "--visual", "-O", str(folder)]):
        assert main(["compare", *map(str, paths), *options]) == 1
        output = capsys.readouterr()
        assert output.out == ""
        assert output.err == f"Error: {expected}\n"
    assert not folder.exists()
