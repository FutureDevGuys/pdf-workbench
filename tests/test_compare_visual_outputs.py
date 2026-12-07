import pytest
from PIL import Image
from reportlab.pdfgen import canvas

from pdfworkbench.cli import main

pytest.importorskip("pypdfium2", reason="optional render dependency")


@pytest.fixture
def compared_pdfs(tmp_path):
    paths = (tmp_path / "before.pdf", tmp_path / "after.pdf")
    for index, path in enumerate(paths):
        doc = canvas.Canvas(str(path), pagesize=(96, 96))
        for page in (1, 2, 3):
            if page == 2:
                doc.drawString(8, 80, "Unchanged")
            else:
                doc.drawString(8, 80, f"Version {index}")
                if index:
                    doc.rect(8, 8, 16, 16, stroke=0, fill=1)
            doc.showPage()
        doc.save()
    return paths


def test_compare_visual_numbers_existing_outputs_across_runs(compared_pdfs, tmp_path, capsys):
    folder = tmp_path / "diffs"
    folder.mkdir()
    occupied = {}
    for name, color in (("diff_page001.png", "orange"), ("diff_page001_2.png", "green")):
        path = folder / name
        Image.new("RGB", (2, 2), color).save(path)
        occupied[path] = path.read_bytes()

    first, second = compared_pdfs
    args = ["compare", str(first), str(second), "--visual", "--summary", "-O", str(folder)]
    batches = [
        ("diff_page001_3.png", "diff_page003.png"),
        ("diff_page001_4.png", "diff_page003_2.png"),
    ]
    rendered = None
    for names in batches:
        assert main(args) == 1
        report = capsys.readouterr().out
        assert "Pages with text differences: 1, 3" in report
        assert f"Visual diff image(s): 2 in {folder}" in report
        assert {path: path.read_bytes() for path in occupied} == occupied

        outputs = [folder / name for name in names]
        data = [path.read_bytes() for path in outputs]
        if rendered is None:
            rendered = data
        assert data == rendered
        for path in outputs:
            with Image.open(path) as diff:
                assert diff.format == "PNG"
                assert diff.getpixel((16, 80)) == (220, 30, 30)
                assert diff.getpixel((32, 60)) == (255, 255, 255)
        occupied.update(zip(outputs, data))
        assert set(folder.iterdir()) == set(occupied)


def test_identical_visual_comparison_does_not_create_outputs(compared_pdfs, tmp_path, capsys):
    first, second = compared_pdfs
    second.write_bytes(first.read_bytes())
    folder = tmp_path / "diffs"
    assert main(["compare", str(first), str(second), "--visual", "-O", str(folder)]) == 0
    report = capsys.readouterr().out
    assert "identical at the text level" in report
    assert "Visual diff image(s)" not in report
    assert not folder.exists()
