import csv
from pathlib import Path

import pytest
from pypdf import PdfReader

from pdfworkbench.cli import main
from pdfworkbench.utils import looks_like_generated_output


@pytest.mark.parametrize(("command", "generated_stem"), [
    ("watermark", "source_watermarked"),
    ("split", "source_part01"),
])
def test_discovery_after_repeating_pdf_operation(pdf_factory, tmp_path, command, generated_stem):
    folder = tmp_path / "sources"
    folder.mkdir()
    src = pdf_factory(folder / "source.pdf", n_pages=1, label="SOURCE")
    numbered_input = pdf_factory(folder / "invoice_2.pdf", n_pages=1, label="INVOICE")

    export = [command, str(src)]
    if command == "watermark":
        export += ["--text", "DRAFT"]
    else:
        export += ["--every", "1", "-O", str(folder)]
    assert main(export) == 0
    assert main(export) == 0

    originals = {src.name, numbered_input.name}
    generated = {f"{generated_stem}.pdf", f"{generated_stem}_2.pdf"}
    assert {p.name for p in folder.iterdir()} == originals | generated  # no audit sidecars

    for include_generated in (False, True):
        scan_args = [str(folder)]
        if include_generated:
            scan_args.append("--include-generated")
        output = tmp_path / f"combined-{include_generated}.pdf"
        manifest = tmp_path / f"manifest-{include_generated}.csv"
        assert main(["combine", *scan_args, "-o", str(output)]) == 0
        assert main(["manifest", *scan_args, "-o", str(manifest)]) == 0
        expected = originals | generated if include_generated else originals

        with manifest.open(encoding="utf-8-sig", newline="") as stream:
            sources = [Path(row["source_file"]).name for row in csv.DictReader(stream)]
        assert sorted(sources) == sorted(expected)
        assert len(PdfReader(output).pages) == len(expected)


@pytest.mark.parametrize(("name", "generated"), [
    ("source_watermarked_2.pdf", True),
    ("Book_ROTATED_9999.PDF", True),
    ("scan_part03_3.pdf", True),
    ("source_watermarked_1.pdf", False),
    ("source_watermarked_02.pdf", False),
    ("source_watermarked_10000.pdf", False),
    ("source_watermarked_２.pdf", False),
    ("source_watermarked_2_3.pdf", False),
    ("source_watermarked_notes_2.pdf", False),
    ("source_part01_02.pdf", False),
    ("invoice_2.pdf", False),
    ("photo_rotated_2.png", False),
])
def test_classifier_only_matches_canonical_numbered_pdf_outputs(tmp_path, name, generated):
    assert looks_like_generated_output(tmp_path / name) is generated


def test_numbered_custom_name_requires_its_own_audit_sibling(tmp_path):
    (tmp_path / "packet_audit.csv").touch()
    numbered = tmp_path / "packet_2.pdf"
    assert not looks_like_generated_output(numbered)
    (tmp_path / "packet_2_audit.csv").touch()
    assert looks_like_generated_output(numbered)
