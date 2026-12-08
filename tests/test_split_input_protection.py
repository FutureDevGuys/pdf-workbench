"""Generated split part names must not replace the PDF being split."""
import os

import pytest
from pypdf import PdfReader
from reportlab.pdfgen import canvas

from pdfworkbench.cli import main


def chapters(path):
    doc = canvas.Canvas(str(path), pageCompression=0)
    for page in range(1, 5):
        doc.setPageSize((100 + page, 150))
        if page in (1, 3):
            bookmark = "Alpha" if page == 1 else "Beta"
            doc.bookmarkPage(bookmark)
            doc.addOutlineEntry(bookmark, bookmark)
        # Each standalone page fits 7 KiB but two of these streams do not.
        doc.drawString(1, 100, "Chapter " + str(page) + " x" * 2048)
        doc.showPage()
    doc.save()
    return path


def widths(path):
    return [int(page.mediabox.width) for page in PdfReader(path).pages]


@pytest.mark.parametrize("input_name", ["01_Alpha.pdf", "02_Beta.pdf"])
def test_bookmark_split_will_not_replace_its_input(tmp_path, capsys, input_name):
    source = chapters(tmp_path / input_name)
    original = source.read_bytes()
    other = tmp_path / ("02_Beta.pdf" if input_name == "01_Alpha.pdf" else "01_Alpha.pdf")
    other.write_bytes(b"previous output")
    args = ["split", str(source), "--by-bookmarks", "-O", str(tmp_path)]
    assert main([*args, "--overwrite"]) == 1
    msg = capsys.readouterr().err
    assert "input PDF" in msg and input_name in msg
    assert source.read_bytes() == original
    assert other.read_bytes() == b"previous output"
    assert set(tmp_path.iterdir()) == {source, other}

    # Ordinary safe-output naming still splits this same book successfully.
    assert main(args) == 0
    assert source.read_bytes() == original
    assert other.read_bytes() == b"previous output"
    assert widths(tmp_path / "01_Alpha_2.pdf") == [101, 102]
    assert widths(tmp_path / "02_Beta_2.pdf") == [103, 104]


@pytest.mark.parametrize(("mode", "part1", "part2"), [
    ([], "book_part01", "book_part02"),
    (["--every", "2"], "book_part01", "book_part02"),
    (["--groups", "1-2;3-4"], "book_part01", "book_part02"),
    (["--by-bookmarks"], "01_Alpha", "02_Beta"),
    (["--max-mb", str(7 / 1024)], "book_part01", "book_part02"),
])
def test_late_link_to_input_is_checked_before_writing_any_part(tmp_path, mode, part1, part2):
    source = chapters(tmp_path / "book.pdf")
    original = source.read_bytes()
    folder = tmp_path / "parts"
    folder.mkdir()
    first, second = folder / f"{part1}.pdf", folder / f"{part2}.pdf"
    first.write_bytes(b"previous output")
    try:
        second.symlink_to(source)
    except (OSError, NotImplementedError) as exc:
        pytest.skip(f"cannot make a symlink: {exc}")

    args = ["split", str(source), *mode, "-O", str(folder), "--overwrite"]
    assert main(args) == 1
    assert source.read_bytes() == original
    assert first.read_bytes() == b"previous output"
    assert second.is_symlink() and second.samefile(source)
    assert set(folder.iterdir()) == {first, second}

    # --overwrite is still effective for unrelated existing outputs.
    second.unlink()
    second.write_bytes(b"previous second output")
    assert main(args) == 0
    assert source.read_bytes() == original
    assert [w for part in sorted(folder.glob("*.pdf")) for w in widths(part)] == [101, 102, 103, 104]


def test_late_hard_link_to_input_does_not_publish_first_part(tmp_path):
    source = chapters(tmp_path / "book.pdf")
    original = source.read_bytes()
    first = tmp_path / "book_part01.pdf"
    late = tmp_path / "book_part02.pdf"
    try:
        os.link(source, late)
    except (OSError, NotImplementedError) as exc:
        pytest.skip(f"cannot make a hard link: {exc}")
    assert main(["split", str(source), "--every", "2", "-O", str(tmp_path), "--overwrite"]) == 1
    assert not first.exists()
    assert source.read_bytes() == original
    assert late.samefile(source)
