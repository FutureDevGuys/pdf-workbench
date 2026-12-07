import pytest
from pypdf import PdfReader, PdfWriter

from pdfworkbench.cli import main

PASSWORD = "synthetic-bookmark-split-password"


@pytest.fixture
def locked_outline(pdf_factory, tmp_path):
    plain = pdf_factory(tmp_path / "plain.pdf", n_pages=4, label="OUTLINE")
    reader = PdfReader(plain)
    writer = PdfWriter()
    for page in reader.pages:
        writer.add_page(page)
    chapter_a = writer.add_outline_item(title="Chapter A", page_number=1)
    writer.add_outline_item(title="Child bookmark", page_number=2, parent=chapter_a)
    writer.add_outline_item(title="Duplicate start", page_number=1)
    writer.add_outline_item(title="Chapter B", page_number=3)
    writer.encrypt(PASSWORD, algorithm="AES-256")
    result = tmp_path / "locked.pdf"
    with result.open("wb") as stream:
        writer.write(stream)
    return result


@pytest.mark.parametrize("explicit_password", [False, True])
def test_encrypted_bookmark_split_answers_password_at_most_once(
    locked_outline, tmp_path, monkeypatch, explicit_password,
):
    prompts = []

    def getpass(prompt):
        prompts.append(prompt)
        return PASSWORD

    monkeypatch.setattr("getpass.getpass", getpass)
    folder = tmp_path / "Chapter files"
    args = ["split", str(locked_outline), "--by-bookmarks", "-O", str(folder)]
    if explicit_password:
        args += ["--password", PASSWORD]

    assert main(args) == 0
    assert prompts == ([] if explicit_password else ["Password (blank to skip): "])

    expected = {
        "01_front_matter.pdf": [1],
        "02_Chapter_A.pdf": [2, 3],
        "03_Chapter_B.pdf": [4],
    }
    assert {path.name for path in folder.iterdir()} == expected.keys()
    for name, page_numbers in expected.items():
        pages = PdfReader(folder / name).pages
        assert [page.extract_text().splitlines()[-1] for page in pages] == [
            f"OUTLINE_P{page}" for page in page_numbers
        ]
