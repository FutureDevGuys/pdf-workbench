"""One-page form fields whose widgets require distinct page drawings."""

import inspect
from contextlib import closing
from importlib.util import find_spec

import pytest
from pypdf import PdfReader, PdfWriter
from pypdf.generic import (
    ArrayObject,
    DecodedStreamObject,
    DictionaryObject,
    NameObject,
    NumberObject,
    TextStringObject,
)
from reportlab.lib.colors import black, white
from reportlab.pdfgen.canvas import Canvas

from pdfworkbench.cli import main

pytestmark = pytest.mark.skipif(
    "flatten" not in inspect.signature(PdfWriter.update_page_form_field_values).parameters,
    reason="this dependency cannot bake appearances",
)

PAGE = (300, 220)
BUTTONS = (("Alpha", 54, 152), ("Beta", 54, 98))
SIZE = 22
LEGACY_ALIAS = NameObject("/Fm_choice")
MARKER = b"0 g 0 0 12 12 re f\n"


def _drawn_forms(page):
    resources = page["/Resources"]["/XObject"]
    return [
        (operands[0], resources[operands[0]])
        for operands, operator in page.get_contents().operations
        if operator == b"Do"
    ]


@pytest.fixture
def same_page_radio(tmp_path):
    raw = tmp_path / "radio.pdf"
    canvas = Canvas(str(raw), pagesize=PAGE)
    for index, (label, x, y) in enumerate(BUTTONS):
        canvas.drawString(x + SIZE + 7, y + 6, label)
        canvas.acroForm.radio(
            name="choice", value=label, selected=index == 0, x=x, y=y, size=SIZE,
            fillColor=white, textColor=black, borderColor=black,
        )
    canvas.acroForm.textfield(name="retained", value="Still editable", x=130, y=42, width=110)
    canvas.textAnnotation("Retained note", Rect=(247, 125, 264, 142))
    canvas.save()

    # Exercise a real, already drawn page resource named like pypdf's legacy stamp.
    writer = PdfWriter(clone_from=raw)
    page = writer.pages[0]
    marker = DecodedStreamObject()
    marker.update({
        NameObject("/Type"): NameObject("/XObject"),
        NameObject("/Subtype"): NameObject("/Form"),
        NameObject("/BBox"): ArrayObject(NumberObject(n) for n in (0, 0, 12, 12)),
    })
    marker.set_data(MARKER)
    page["/Resources"].setdefault(NameObject("/XObject"), DictionaryObject())[LEGACY_ALIAS] = (
        writer._add_object(marker)
    )
    content = page.get_contents()
    content.set_data(content.get_data() + b"\nq 1 0 0 1 253 42 cm /Fm_choice Do Q\n")
    page.replace_contents(content)
    source = tmp_path / "with-existing-drawing.pdf"
    writer.write(source)
    return source


def _assert_radio_pixels(path, selected):
    if find_spec("pypdfium2") is None:
        return
    import pypdfium2

    with closing(pypdfium2.PdfDocument(str(path))) as document:
        with closing(document[0]) as page, closing(page.render(scale=2, draw_annots=False)) as bmp:
            image = bmp.to_pil().convert("L")
    samples = [(label, x + SIZE // 2, y + SIZE // 2) for label, x, y in BUTTONS]
    for label, x, y in [*samples, ("marker", 259, 48)]:
        cx, cy = 2 * x, 2 * (PAGE[1] - y)
        pixel = image.crop((cx - 4, cy - 4, cx + 4, cy + 4))
        shade = 0 if label in (selected, "marker") else 255
        assert pixel.getextrema() == (shade, shade), label


@pytest.mark.parametrize("selected", ["Alpha", "Beta"])
def test_flatten_same_page_radio_preserves_each_appearance(same_page_radio, tmp_path, selected):
    previous = same_page_radio.read_bytes()
    original = PdfReader(same_page_radio)
    originals = [ref.get_object() for ref in original.pages[0]["/Annots"]]
    expected = []
    for label, x, y in BUTTONS:
        widget = next(ref for ref in originals if tuple(ref["/Rect"][:2]) == (x, y))
        state = f"/{label}" if label == selected else "/Off"
        expected.append(widget["/AP"]["/N"][state].get_data())
    assert expected[0] != expected[1]

    out = tmp_path / "flattened-radio.pdf"
    args = ["forms", str(same_page_radio), "--fill", f"choice=/{selected}", "--flatten"]
    assert main([*args, "-o", str(out)]) == 0
    assert same_page_radio.read_bytes() == previous
    flattened = PdfReader(out)
    fields = flattened.get_fields()
    assert {name: field["/V"] for name, field in fields.items()} == {"retained": "Still editable"}
    page = flattened.pages[0]
    retained, note = [ref.get_object() for ref in page["/Annots"]]
    assert (retained["/Subtype"], retained["/T"], retained["/V"]) == (
        "/Widget", "retained", "Still editable",
    )
    assert (note["/Subtype"], note["/Contents"]) == ("/Text", "Retained note")
    drawn = _drawn_forms(page)
    assert [form.get_data() for name, form in drawn if name == LEGACY_ALIAS] == [MARKER]
    stamped = [(name, form.get_data()) for name, form in drawn if name != LEGACY_ALIAS]
    assert len({name for name, _ in stamped}) == 2
    assert [data for _, data in stamped] == expected
    _assert_radio_pixels(out, selected)


def test_flatten_same_page_text_widgets_with_different_widths(tmp_path):
    raw = tmp_path / "text-widgets.pdf"
    canvas = Canvas(str(raw), pagesize=PAGE)
    canvas.drawString(42, 195, "Two widths")
    for name, y, width in (("narrow", 140, 60), ("wide", 100, 130)):
        canvas.acroForm.textfield(name=name, x=54, y=y, width=width, height=20)
    canvas.save()

    writer = PdfWriter(clone_from=raw)
    fields = writer.root_object["/AcroForm"]["/Fields"]
    children = ArrayObject(fields)
    parent = DictionaryObject({
        NameObject(key): children[0].get_object()[key] for key in ("/FT", "/Ff", "/V", "/DA")
    })
    parent[NameObject("/T")] = TextStringObject("name")
    parent[NameObject("/Kids")] = children
    parent_ref = writer._add_object(parent)
    for ref in children:
        widget = ref.get_object()
        for key in ("/FT", "/Ff", "/T", "/V", "/DV", "/DA"):
            widget.pop(NameObject(key), None)
        widget[NameObject("/Parent")] = parent_ref
    fields[:] = [parent_ref]
    source = tmp_path / "shared-text-field.pdf"
    writer.write(source)

    out = tmp_path / "flattened-text.pdf"
    assert main(["forms", str(source), "--fill", "name=Baked", "--flatten", "-o", str(out)]) == 0
    flattened = PdfReader(out)
    assert not flattened.get_fields()
    page = flattened.pages[0]
    assert not page.get("/Annots")
    drawn = _drawn_forms(page)
    assert len({name for name, _ in drawn}) == 2
    assert [tuple(form["/BBox"]) for _, form in drawn] == [(0, 0, 60, 20), (0, 0, 130, 20)]
    assert page.extract_text().count("Baked") == 2
