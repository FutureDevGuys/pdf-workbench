import inspect
import json
from contextlib import closing

import pytest
from pypdf import PdfReader, PdfWriter
from pypdf.generic import (
    ArrayObject,
    BooleanObject,
    ContentStream,
    DecodedStreamObject,
    DictionaryObject,
    NameObject,
    NumberObject,
    TextStringObject,
)
from reportlab.lib.colors import black, white
from reportlab.pdfgen import canvas as rl_canvas

from pdfworkbench.cli import main
from pdfworkbench.errors import WorkbenchError
from pdfworkbench.forms import fill_form, list_form_fields, load_fill_values

CHOICE_SELECTION = ["Alpha", "Béta"]
CHOICE_LITERAL = repr(CHOICE_SELECTION)


@pytest.mark.parametrize("value", ["", "  First line\r\n\r\nSecond line = literal\nLast line  "])
@pytest.mark.parametrize("use_json", [False, True])
def test_interactive_text_fills_preserve_literal_value_and_line_breaks(
    value, use_json, tmp_path, capsys,
):
    source = tmp_path / "source.pdf"
    canvas = rl_canvas.Canvas(str(source), pagesize=(420, 280))
    canvas.drawString(20, 250, "Notes")
    canvas.acroForm.textfield(
        name="notes", value="Original draft", fieldFlags="multiline",
        x=20, y=80, width=300, height=150, fontSize=11,
    )
    canvas.acroForm.textfield(
        name="other", value="Unchanged", x=20, y=30, width=140, height=22,
    )
    canvas.showPage()
    canvas.save()
    original_bytes = source.read_bytes()
    output = tmp_path / "filled.pdf"
    if use_json:
        values = tmp_path / "values.json"
        values.write_text(json.dumps({"notes": value}), encoding="utf-8")
        args = ["--fill-json", str(values)]
    else:
        args = ["--fill", f"notes={value}"]

    assert main(["forms", str(source), *args, "-o", str(output)]) == 0
    capsys.readouterr()
    assert main(["forms", str(output), "--json"]) == 0
    displayed = json.loads(capsys.readouterr().out)
    assert displayed["notes"] == {"type": "Tx", "value": value, "states": []}
    assert displayed["other"]["value"] == "Unchanged"
    assert source.read_bytes() == original_bytes

    filled = PdfReader(output)
    original = PdfReader(source)
    assert filled.get_fields()["notes"]["/V"] == value
    widget, sibling = (ref.get_object() for ref in filled.pages[0]["/Annots"])
    assert (widget["/T"], widget["/FT"], widget["/V"]) == ("notes", "/Tx", value)
    assert widget["/Ff"] == original.pages[0]["/Annots"][0].get_object()["/Ff"]
    assert sibling["/AP"]["/N"].get_data() == (
        original.pages[0]["/Annots"][1].get_object()["/AP"]["/N"].get_data()
    )
    appearance = ContentStream(widget["/AP"]["/N"], filled)
    lines = [str(arguments[0]) for arguments, op in appearance.operations if op == b"Tj"]
    if value:
        assert lines == value.splitlines()
    else:
        assert not any(lines)


@pytest.fixture
def choice_form_pdf(form_pdf, tmp_path):
    writer = PdfWriter(clone_from=PdfReader(form_pdf))
    page = writer.pages[0]
    fields = writer._root_object["/AcroForm"]["/Fields"]
    annotations = page["/Annots"]
    cases = [
        ("multi", "/Ch", ArrayObject([TextStringObject(value) for value in CHOICE_SELECTION]), True),
        ("empty", "/Ch", ArrayObject(), True),
        ("literal", "/Ch", TextStringObject(CHOICE_LITERAL), False),
        ("missing", "/Ch", None, True),
        # A PDF name resembles a Python str but is not a decoded PDF text value.
        ("unsupported", "/Ch", ArrayObject([TextStringObject("Alpha"), NameObject("/NotText")]), True),
        ("nonchoice_array", "/Tx", ArrayObject([TextStringObject("Alpha")]), False),
    ]
    for offset, (name, field_type, value, multiselect) in enumerate(cases):
        bottom = 470 - 45 * offset
        entries = {
            "/Type": NameObject("/Annot"), "/Subtype": NameObject("/Widget"),
            "/FT": NameObject(field_type), "/T": TextStringObject(name),
            "/Rect": ArrayObject([NumberObject(n) for n in (72, bottom, 250, bottom + 24)]),
        }
        if field_type == "/Ch":
            entries["/Opt"] = ArrayObject([
                TextStringObject(option) for option in [*CHOICE_SELECTION, CHOICE_LITERAL]
            ])
        if multiselect:
            entries["/Ff"] = NumberObject(1 << 21)
        if name == "multi":
            entries["/I"] = ArrayObject([NumberObject(0), NumberObject(1)])
        if value is not None:
            entries["/V"] = value
        field = DictionaryObject({NameObject(key): val for key, val in entries.items()})
        ref = writer._add_object(field)
        fields.append(ref)
        annotations.append(ref)
    path = tmp_path / "choices.pdf"
    with path.open("wb") as stream:
        writer.write(stream)
    original = path.read_bytes(), path.stat().st_mtime_ns
    yield path
    assert (path.read_bytes(), path.stat().st_mtime_ns) == original
    assert set(tmp_path.iterdir()) == {path}


@pytest.mark.parametrize(("field", "expected"), [("multi", CHOICE_SELECTION), ("empty", [])])
def test_forms_json_exposes_selected_values_for_choice_arrays(choice_form_pdf, field, expected, capsys):
    assert main(["forms", str(choice_form_pdf), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload[field]["selected_values"] == expected


def test_forms_choices_keep_legacy_values_and_human_listing(choice_form_pdf, capsys):
    assert main(["forms", str(choice_form_pdf), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["multi"]["value"] == payload["literal"]["value"] == CHOICE_LITERAL
    options = [*CHOICE_SELECTION, CHOICE_LITERAL]
    assert payload["multi"]["states"] == payload["literal"]["states"] == options
    assert payload["empty"]["value"] == payload["missing"]["value"] == ""
    for field in ("literal", "missing", "unsupported", "nonchoice_array", "full_name", "agree"):
        assert "selected_values" not in payload[field]

    assert main(["forms", str(choice_form_pdf)]) == 0
    report = capsys.readouterr().out
    assert f"  multi  [Ch] = {CHOICE_LITERAL}" in report
    assert f"  literal  [Ch] = {CHOICE_LITERAL}" in report
    assert "selected_values" not in report


def test_list_fields(form_pdf):
    fields = list_form_fields(form_pdf)
    assert set(fields) == {"full_name", "agree"}
    assert fields["full_name"]["type"] == "Tx"
    assert fields["agree"]["type"] == "Btn"


def test_fill_text_field(form_pdf, tmp_path):
    out = fill_form(form_pdf, tmp_path / "filled.pdf", {"full_name": "Jane Doe"})
    value = PdfReader(str(out)).get_fields()["full_name"].get("/V")
    assert value == "Jane Doe"


def test_fill_unknown_field(form_pdf, tmp_path):
    with pytest.raises(WorkbenchError, match="Unknown form field"):
        fill_form(form_pdf, tmp_path / "x.pdf", {"nickname": "JD"})


def test_fill_no_values(form_pdf, tmp_path):
    with pytest.raises(WorkbenchError, match="No form values"):
        fill_form(form_pdf, tmp_path / "x.pdf", {})


def test_fill_pdf_without_form(invoice_pdf, tmp_path):
    with pytest.raises(WorkbenchError, match="no form fields"):
        fill_form(invoice_pdf, tmp_path / "x.pdf", {"full_name": "X"})


@pytest.fixture
def repeated_widget_form(tmp_path):
    """One terminal text field with a widget on each page, plus unrelated controls."""
    raw = tmp_path / "unlinked.pdf"
    canvas = rl_canvas.Canvas(str(raw), pagesize=(612, 792))
    for index in range(2):
        canvas.drawString(72, 700, f"Form page {index + 1}")
        canvas.acroForm.textfield(
            name=f"widget_{index}", x=72, y=600, width=220, height=24,
            fillColor=white, borderColor=black, textColor=black,
        )
        if index == 0:
            canvas.acroForm.checkbox(name="agree", x=72, y=550)
            canvas.textAnnotation("Retained note", Rect=(330, 540, 360, 570))
        canvas.showPage()
    canvas.save()

    writer = PdfWriter(clone_from=PdfReader(raw))
    fields = writer._root_object["/AcroForm"]["/Fields"]
    refs = [
        next(ref for ref in page["/Annots"] if ref.get_object().get("/T") == f"widget_{index}")
        for index, page in enumerate(writer.pages)
    ]
    first = refs[0].get_object()
    field = DictionaryObject({NameObject(key): first[key] for key in ("/FT", "/Ff", "/V", "/DA")})
    field[NameObject("/T")] = TextStringObject("full_name")
    field[NameObject("/Kids")] = ArrayObject(refs)
    field_ref = writer._add_object(field)
    for ref in refs:
        widget = ref.get_object()
        for key in ("/FT", "/Ff", "/T", "/V", "/DV", "/DA"):
            widget.pop(NameObject(key), None)
        widget[NameObject("/Parent")] = field_ref
    fields[:] = [ref for ref in fields if ref not in refs] + [field_ref]

    path = tmp_path / "form-with-repeated-widgets.pdf"
    with path.open("wb") as stream:
        writer.write(stream)
    original = path.read_bytes(), path.stat().st_mtime_ns
    yield path
    assert (path.read_bytes(), path.stat().st_mtime_ns) == original


def annotation_identity(ref):
    annotation = ref.get_object()
    subtype = annotation["/Subtype"]
    if subtype != "/Widget":
        return subtype, annotation.get("/Contents")
    field = annotation.get("/Parent", annotation).get_object()
    return subtype, annotation.get("/T", field.get("/T"))


def annotation_summary(reader):
    return [[annotation_identity(ref) for ref in page.get("/Annots", [])] for page in reader.pages]


def fill_by_cli(source, output, value, *, flatten=False):
    args = ["forms", str(source), "--fill", f"full_name={value}", "-o", str(output)]
    return main([*args, "--flatten"] if flatten else args)


def flatten_supported():
    return "flatten" in inspect.signature(PdfWriter.update_page_form_field_values).parameters


def test_flatten_multiline_text_treats_crlf_as_one_line_break(tmp_path):
    if not flatten_supported():
        pytest.skip("Installed pypdf does not support flattening.")
    source = tmp_path / "notes.pdf"
    canvas = rl_canvas.Canvas(str(source), pagesize=(420, 200))
    canvas.drawString(20, 178, "Notes")
    canvas.acroForm.textfield(
        name="notes", value="Draft", fieldFlags="multiline",
        x=20, y=78, width=300, height=30, fontSize=11,
    )
    canvas.acroForm.textfield(name="other", value="Unchanged", x=20, y=30, width=140, height=22)
    canvas.showPage()
    canvas.save()
    original = source.read_bytes()
    values = tmp_path / "values.json"
    values.write_text(json.dumps({"notes": "Alpha\r\nBravo"}), encoding="utf-8")
    output = tmp_path / "flattened.pdf"

    assert main([
        "forms", str(source), "--fill-json", str(values), "--flatten", "-o", str(output),
    ]) == 0
    filled = PdfReader(output)
    fields = filled.get_fields()
    assert set(fields) == {"other"}
    assert fields["other"]["/V"] == "Unchanged"
    appearances = filled.pages[0]["/Resources"]["/XObject"]
    assert len(appearances) == 1
    appearance = ContentStream(next(iter(appearances.values())).get_object(), filled)
    lines = [str(args[0]) for args, op in appearance.operations if op == b"Tj"]
    assert lines == ["Alpha", "Bravo"]
    assert source.read_bytes() == original


def test_flatten_removes_only_filled_field_and_widgets(repeated_widget_form, tmp_path, capsys):
    out = tmp_path / "flattened.pdf"
    result = fill_by_cli(repeated_widget_form, out, "Baked In", flatten=True)
    if not flatten_supported():
        report = capsys.readouterr()
        assert result != 0
        assert "cannot flatten" in report.err
        assert not report.out
        assert not out.exists()
        return

    assert result == 0
    flattened = PdfReader(out)
    # Appearance is in each page's content, not merely the still-editable form value.
    assert all("Baked In" in page.extract_text() for page in flattened.pages)
    assert annotation_summary(flattened) == [[("/Widget", "agree"), ("/Text", "Retained note")], []]
    fields = flattened.get_fields() or {}
    assert set(fields) == {"agree"}
    assert fields["agree"]["/V"] == "/Off"


def test_fill_without_flatten_keeps_fields_editable(repeated_widget_form, tmp_path):
    out = tmp_path / "filled.pdf"
    assert fill_by_cli(repeated_widget_form, out, "Baked In") == 0
    filled = PdfReader(out)
    assert filled.get_fields()["full_name"]["/V"] == "Baked In"
    assert annotation_summary(filled) == [
        [("/Widget", "full_name"), ("/Widget", "agree"), ("/Text", "Retained note")],
        [("/Widget", "full_name")],
    ]
    assert all("Baked In" not in page.extract_text() for page in filled.pages)
    refilled = tmp_path / "refilled.pdf"
    assert fill_by_cli(out, refilled, "Still Editable") == 0
    assert PdfReader(refilled).get_fields()["full_name"]["/V"] == "Still Editable"


def test_flatten_draws_text_with_annotations_hidden(repeated_widget_form, tmp_path):
    if not flatten_supported():
        pytest.skip("this dependency cannot bake appearances")
    pdfium = pytest.importorskip("pypdfium2", reason="optional render dependency")
    out = tmp_path / "rasterized-flattened.pdf"
    assert fill_by_cli(repeated_widget_form, out, "Baked In", flatten=True) == 0
    for path, baked in ((repeated_widget_form, False), (out, True)):
        with closing(pdfium.PdfDocument(str(path))) as document:
            for page_index in range(len(document)):
                with closing(document[page_index]) as page:
                    with closing(page.get_textpage()) as text:
                        assert ("Baked In" in text.get_text_range()) == baked
                    with closing(page.render(scale=2, draw_annots=False)) as bitmap:
                        # Crop just inside the text rectangle, excluding its border.
                        interior = bitmap.to_pil().crop((156, 348, 572, 372)).convert("L")
                        assert (interior.getextrema()[0] < 255) == baked


def test_flatten_preserves_a_namesake_in_a_nested_group(tmp_path):
    if not flatten_supported():
        pytest.skip("this dependency cannot bake appearances")

    raw = tmp_path / "unlinked-namesake.pdf"
    canvas = rl_canvas.Canvas(str(raw), pagesize=(612, 792))
    canvas.drawString(72, 700, "Nested form")
    canvas.acroForm.textfield(name="full_name", x=72, y=600, width=220, height=24)
    canvas.acroForm.textfield(
        name="nested_widget", value="Original Nested Value", x=72, y=550, width=220, height=24,
    )
    canvas.textAnnotation("Retained note", Rect=(330, 540, 360, 570))
    canvas.save()

    writer = PdfWriter(clone_from=PdfReader(raw))
    fields = writer._root_object["/AcroForm"]["/Fields"]
    nested_ref = next(ref for ref in fields if ref.get_object().get("/T") == "nested_widget")
    group = DictionaryObject({
        NameObject("/T"): TextStringObject("group"),
        NameObject("/Kids"): ArrayObject([nested_ref]),
    })
    group_ref = writer._add_object(group)
    nested = nested_ref.get_object()
    nested[NameObject("/T")] = TextStringObject("full_name")
    nested[NameObject("/Parent")] = group_ref
    fields[fields.index(nested_ref)] = group_ref

    source = tmp_path / "form-with-nested-namesake.pdf"
    with source.open("wb") as stream:
        writer.write(stream)
    original = source.read_bytes(), source.stat().st_mtime_ns
    assert PdfReader(source).get_fields()["group.full_name"]["/V"] == "Original Nested Value"

    out = tmp_path / "flattened-namesake.pdf"
    assert fill_by_cli(source, out, "Baked In", flatten=True) == 0
    assert (source.read_bytes(), source.stat().st_mtime_ns) == original
    flat = PdfReader(out)
    retained = flat.get_fields() or {}
    assert retained["group.full_name"]["/V"] == "Original Nested Value"
    assert "full_name" not in retained
    root_fields = flat.trailer["/Root"]["/AcroForm"]["/Fields"]
    assert [ref.get_object()["/T"] for ref in root_fields] == ["group"]
    group_children = root_fields[0].get_object()["/Kids"]
    assert len(group_children) == 1
    page = flat.pages[0]
    assert "Baked In" in page.extract_text()
    assert annotation_summary(flat) == [[("/Widget", "full_name"), ("/Text", "Retained note")]]
    remaining_widget_ref = page["/Annots"][0]
    assert remaining_widget_ref == group_children[0]


def test_flatten_draws_the_checked_checkbox_appearance(form_pdf, tmp_path):
    if not flatten_supported():
        pytest.skip("this dependency cannot bake appearances")

    original = PdfReader(form_pdf)
    checkbox = next(
        ref.get_object() for ref in original.pages[0]["/Annots"] if ref.get_object()["/T"] == "agree"
    )
    checked_appearance = checkbox["/AP"]["/N"]["/Yes"].get_data()
    out = tmp_path / "checked.pdf"
    assert main(["forms", str(form_pdf), "--fill", "agree=/Yes", "--flatten", "-o", str(out)]) == 0
    flat = PdfReader(out)
    page = flat.pages[0]
    rendered = page["/Resources"]["/XObject"]
    assert any(
        rendered[operands[0]].get_data() == checked_appearance
        for operands, operator in page.get_contents().operations if operator == b"Do"
    )
    assert annotation_summary(flat) == [[("/Widget", "full_name")]]
    assert set(flat.get_fields() or {}) == {"full_name"}


@pytest.fixture
def off_origin_checkbox_form(form_pdf, tmp_path):
    writer = PdfWriter(clone_from=PdfReader(form_pdf))
    checkbox = next(
        ref.get_object() for ref in writer.pages[0]["/Annots"] if ref.get_object()["/T"] == "agree"
    )
    appearance = DecodedStreamObject()
    appearance[NameObject("/Type")] = NameObject("/XObject")
    appearance[NameObject("/Subtype")] = NameObject("/Form")
    appearance[NameObject("/BBox")] = ArrayObject(NumberObject(n) for n in (1000, 1000, 1020, 1020))
    appearance[NameObject("/Matrix")] = ArrayObject(NumberObject(n) for n in (1, 0, 0, 1, 0, 0))
    appearance.set_data(b"0 g\n1000 1000 20 20 re f\n")
    checkbox["/AP"]["/N"][NameObject("/Yes")] = writer._add_object(appearance)

    path = tmp_path / "off-origin-checkbox.pdf"
    with path.open("wb") as stream:
        writer.write(stream)
    original = path.read_bytes(), path.stat().st_mtime_ns
    yield path
    assert (path.read_bytes(), path.stat().st_mtime_ns) == original


def test_fill_renders_off_origin_checkbox_as_a_live_widget(off_origin_checkbox_form, tmp_path):
    pdfium = pytest.importorskip("pypdfium2", reason="optional render dependency")
    out = tmp_path / "filled.pdf"
    assert main(["forms", str(off_origin_checkbox_form), "--fill", "agree=/Yes", "-o", str(out)]) == 0
    assert PdfReader(out).get_fields()["agree"]["/V"] == "/Yes"
    with closing(pdfium.PdfDocument(str(out))) as document:
        document.init_forms()
        with closing(document[0]) as page, closing(page.render(draw_annots=True)) as bitmap:
            # Normal widgets map the shifted black box into the original checkbox rectangle.
            interior = bitmap.to_pil().crop((77, 227, 87, 237)).convert("L")
            assert interior.getextrema() == (0, 0)


@pytest.mark.parametrize("overwrite", [False, True], ids=["new", "overwrite"])
def test_flatten_rejects_off_origin_appearance_without_writing(
    off_origin_checkbox_form, tmp_path, capsys, overwrite,
):
    if not flatten_supported():
        pytest.skip("this dependency cannot bake appearances")

    out = tmp_path / "flattened.pdf"
    args = ["forms", str(off_origin_checkbox_form), "--fill", "agree=/Yes", "--flatten", "-o", str(out)]
    if overwrite:
        out.write_bytes(b"previous output\n")
        prior = out.read_bytes(), out.stat().st_mtime_ns
        args.append("--overwrite")

    assert main(args) == 1
    report = capsys.readouterr()
    assert not report.out
    assert "agree" in report.err
    assert "unsupported appearance placement" in report.err.lower()
    assert set(tmp_path.glob("flattened*.pdf")) == ({out} if overwrite else set())
    if overwrite:
        assert (out.read_bytes(), out.stat().st_mtime_ns) == prior


def test_flatten_draws_at_widget_after_existing_page_transform(form_pdf, tmp_path):
    if not flatten_supported():
        pytest.skip("this dependency cannot bake appearances")
    pdfium = pytest.importorskip("pypdfium2", reason="optional render dependency")

    writer = PdfWriter(clone_from=PdfReader(form_pdf))
    page = writer.pages[0]
    contents = DecodedStreamObject()
    # Leave a valid translation active at the end of the original page.
    contents.set_data(page.get_contents().get_data() + b"\n1 0 0 1 600 0 cm\n")
    page[NameObject("/Contents")] = writer._add_object(contents)
    source = tmp_path / "page-with-translation.pdf"
    with source.open("wb") as stream:
        writer.write(stream)
    original = source.read_bytes(), source.stat().st_mtime_ns

    prior = tmp_path / "flattened.pdf"
    prior.write_bytes(b"existing output\n")
    prior_content = prior.read_bytes(), prior.stat().st_mtime_ns
    assert main(["forms", str(source), "--fill", "agree=/Yes", "--flatten", "-o", str(prior)]) == 0
    assert (source.read_bytes(), source.stat().st_mtime_ns) == original
    assert (prior.read_bytes(), prior.stat().st_mtime_ns) == prior_content
    out = tmp_path / "flattened_2.pdf"
    flattened = PdfReader(out)
    assert annotation_summary(flattened) == [[("/Widget", "full_name")]]
    assert set(flattened.get_fields() or {}) == {"full_name"}
    assert "FORM PAGE" in flattened.pages[0].extract_text()

    def render_content(path):
        with closing(pdfium.PdfDocument(str(path))) as document:
            with closing(document[0]) as pdf_page:
                with closing(pdf_page.render(draw_annots=False)) as bitmap:
                    return bitmap.to_pil().convert("L")

    before = render_content(source)
    after = render_content(out)
    heading = (60, 70, 200, 103)
    assert before.crop(heading).getextrema()[0] < 255
    assert before.crop(heading).tobytes() == after.crop(heading).tobytes()
    checkbox_interior = (77, 227, 87, 237)
    assert before.crop(checkbox_interior).getextrema() == (255, 255)
    assert after.crop(checkbox_interior).getextrema()[0] < 100


@pytest.fixture
def interactive_namesake_form(tmp_path):
    raw = tmp_path / "unlinked-interactive.pdf"
    canvas = rl_canvas.Canvas(str(raw), pagesize=(612, 792))
    canvas.drawString(72, 700, "Interactive form")
    for name, value, y in (
        ("full_name", "Original Root", 600),
        ("nested_name", "Original Nested", 500),
        ("nested_other", "Original Root", 450),
    ):
        canvas.acroForm.textfield(name=name, value=value, x=72, y=y, width=220, height=24)
    canvas.acroForm.checkbox(name="agree", x=72, y=550)
    canvas.textAnnotation("Retained note", Rect=(330, 540, 360, 570))
    canvas.save()

    writer = PdfWriter(clone_from=PdfReader(raw))
    fields = writer._root_object["/AcroForm"]["/Fields"]
    refs = {ref.get_object()["/T"]: ref for ref in fields}
    namesake, other = refs["nested_name"], refs["nested_other"]
    section = DictionaryObject({
        NameObject("/T"): TextStringObject("section"),
        NameObject("/Kids"): ArrayObject([namesake, other]),
    })
    section_ref = writer._add_object(section)
    for ref, name in ((namesake, "full_name"), (other, "other")):
        widget = ref.get_object()
        widget[NameObject("/T")] = TextStringObject(name)
        widget[NameObject("/Parent")] = section_ref
    fields[:] = [ref for ref in fields if ref not in (namesake, other)] + [section_ref]
    # Two fields with the same original value legitimately share their stream.
    root_appearance = refs["full_name"].get_object()["/AP"].raw_get(NameObject("/N"))
    other.get_object()["/AP"][NameObject("/N")] = root_appearance

    path = tmp_path / "interactive-namesakes.pdf"
    with path.open("wb") as stream:
        writer.write(stream)
    original = path.read_bytes(), path.stat().st_mtime_ns
    yield path
    assert (path.read_bytes(), path.stat().st_mtime_ns) == original


def interactive_widgets(reader):
    widgets = {}
    for ref in reader.pages[0]["/Annots"]:
        annotation = ref.get_object()
        if annotation["/Subtype"] == "/Widget":
            name = annotation["/T"]
            parent = annotation.get("/Parent")
            if parent is not None:
                name = f"{parent.get_object()['/T']}.{name}"
            widgets[name] = annotation
    return widgets


def fill_interactively(source, output, updates):
    args = ["forms", str(source), "-o", str(output)]
    for name, value in updates:
        args.extend(("--fill", f"{name}={value}"))
    return main(args)


def normal_appearance_text(widget, reader):
    stream = ContentStream(widget["/AP"]["/N"], reader)
    return "".join(str(operands[0]) for operands, op in stream.operations if op == b"Tj")


@pytest.mark.parametrize(
    "updates",
    [
        pytest.param((("full_name", "Updated Root"),), id="top-only"),
        pytest.param((("section.full_name", "Updated Nested"),), id="qualified-only"),
        pytest.param(
            (("full_name", "Updated Root"), ("section.full_name", "Updated Nested")), id="top-first",
        ),
        pytest.param(
            (("section.full_name", "Updated Nested"), ("full_name", "Updated Root")), id="nested-first",
        ),
    ],
)
def test_interactive_fill_updates_exact_names_and_keeps_widgets(
    interactive_namesake_form, tmp_path, updates,
):
    source = PdfReader(interactive_namesake_form)
    out = tmp_path / "interactive-filled.pdf"
    assert fill_interactively(interactive_namesake_form, out, updates) == 0
    filled = PdfReader(out)
    fields = filled.get_fields()
    assert set(fields) == set(source.get_fields())
    expected = {"full_name": "Original Root", "section.full_name": "Original Nested"}
    expected.update(updates)
    assert {name: fields[name]["/V"] for name in expected} == expected
    assert fields["agree"]["/V"] == "/Off"
    assert annotation_summary(filled) == annotation_summary(source)
    assert "Updated" not in filled.pages[0].extract_text()

    widgets = interactive_widgets(filled)
    originals = interactive_widgets(source)
    assert widgets.keys() == originals.keys()
    for name in widgets:
        assert widgets[name]["/Rect"] == originals[name]["/Rect"]
        assert widgets[name].get("/Ff", 0) == originals[name].get("/Ff", 0)
    assert {name: normal_appearance_text(widgets[name], filled) for name in expected} == expected


def test_interactive_fill_preserves_unselected_shared_appearance(interactive_namesake_form, tmp_path):
    source = PdfReader(interactive_namesake_form)
    originals = interactive_widgets(source)
    top, other = (originals[name]["/AP"] for name in ("full_name", "section.other"))
    assert top.raw_get(NameObject("/N")) == other.raw_get(NameObject("/N"))
    original_stream = other["/N"].get_data()
    out = tmp_path / "interactive-shared.pdf"
    assert fill_interactively(interactive_namesake_form, out, [("full_name", "Updated Root")]) == 0
    filled = PdfReader(out)
    widgets = interactive_widgets(filled)
    assert filled.get_fields()["section.other"]["/V"] == "Original Root"
    assert widgets["section.other"]["/AP"]["/N"].get_data() == original_stream
    assert normal_appearance_text(widgets["full_name"], filled) == "Updated Root"


def test_interactive_fill_only_changes_selected_widget_render(interactive_namesake_form, tmp_path):
    pdfium = pytest.importorskip("pypdfium2", reason="optional render dependency")
    out = tmp_path / "interactive-render.pdf"
    assert fill_interactively(
        interactive_namesake_form, out, [("full_name", "Updated Root")],
    ) == 0

    def live_form(path):
        with closing(pdfium.PdfDocument(str(path))) as document:
            document.init_forms()
            with closing(document[0]) as page, closing(page.render(draw_annots=True)) as bitmap:
                return bitmap.to_pil().convert("RGB")

    before, after = map(live_form, (interactive_namesake_form, out))
    changed = set()
    for name, widget in interactive_widgets(PdfReader(interactive_namesake_form)).items():
        left, bottom, right, top = map(int, widget["/Rect"])
        rect = (left, before.height - top, right, before.height - bottom)
        if before.crop(rect).tobytes() != after.crop(rect).tobytes():
            changed.add(name)
    assert changed == {"full_name"}


@pytest.mark.skipif(hasattr(PdfWriter, "get_fields"), reason="legacy pypdf fill compatibility")
def test_legacy_interactive_fill_preserves_inherited_text_type(form_pdf, tmp_path):
    writer = PdfWriter(clone_from=PdfReader(form_pdf))
    form = writer._root_object["/AcroForm"]
    fields = form["/Fields"]
    ref = next(ref for ref in fields if ref.get_object().get("/T") == "full_name")
    widget = ref.get_object()
    section = DictionaryObject({
        NameObject("/T"): TextStringObject("section"),
        NameObject("/FT"): widget.pop(NameObject("/FT")),
        NameObject("/Kids"): ArrayObject([ref]),
    })
    section_ref = writer._add_object(section)
    widget[NameObject("/Parent")] = section_ref
    widget[NameObject("/V")] = TextStringObject("Original Value")
    widget.pop(NameObject("/AP"))
    fields[fields.index(ref)] = section_ref
    form[NameObject("/NeedAppearances")] = BooleanObject(True)
    source = tmp_path / "inherited-text.pdf"
    with source.open("wb") as stream:
        writer.write(stream)
    original = source.read_bytes(), source.stat().st_mtime_ns

    out = tmp_path / "inherited-filled.pdf"
    name, update = "section.full_name", "Different New Text"
    assert fill_interactively(source, out, [(name, update)]) == 0
    filled = PdfReader(out)
    assert filled.get_fields()[name]["/V"] == update
    widget = interactive_widgets(filled)[name]
    assert "/FT" not in widget
    assert widget["/Parent"]["/FT"] == "/Tx"
    assert widget["/V"] == update
    # Legacy versions may leave the appearance to the viewer. When an
    # appearance is written, it must draw the updated text.
    if "/AP" in widget:
        assert normal_appearance_text(widget, filled) == update
    assert (source.read_bytes(), source.stat().st_mtime_ns) == original


def test_load_fill_values_pairs_and_json(tmp_path):
    jf = tmp_path / "values.json"
    jf.write_text(json.dumps({"a": 1, "b": "two"}), encoding="utf-8")
    values = load_fill_values(["b=override", "c=3"], jf)
    assert values == {"a": "1", "b": "override", "c": "3"}


def test_load_fill_values_bad_json(tmp_path):
    jf = tmp_path / "bad.json"
    jf.write_text("[1,2,3]", encoding="utf-8")
    with pytest.raises(WorkbenchError, match="must be an object"):
        load_fill_values(None, jf)
    jf.write_text("{not json", encoding="utf-8")
    with pytest.raises(WorkbenchError, match="Could not read"):
        load_fill_values(None, jf)


@pytest.fixture
def geometry_text_form(tmp_path):
    """Two normal text widgets; mutate only the selected target before filling."""
    template = tmp_path / "template.pdf"
    canvas = rl_canvas.Canvas(str(template), pagesize=(400, 240))
    canvas.drawString(20, 224, "Synthetic form")
    for name, y in (("target", 140), ("neighbor", 83)):
        canvas.acroForm.textfield(name=name, value="Before", x=20, y=y, width=250, height=26)
    canvas.showPage()
    canvas.save()

    def make(case):
        reader = PdfReader(template)
        writer = PdfWriter()
        writer.clone_document_from_reader(reader)
        target = writer.pages[0]["/Annots"][0].get_object()
        left, bottom, right, top = target["/Rect"]
        coordinates = {
            "width": (left, bottom, left, top),
            "height": (left, bottom, right, bottom),
            "reversed": (right, top, left, bottom),
        }.get(case, (left, bottom, left, top))
        target[NameObject("/Rect")] = ArrayObject(coordinates)
        if case in ("hidden", "no-view", "annotation-readonly"):
            annotation_flags = {"hidden": 2, "no-view": 32, "annotation-readonly": 64}
            target[NameObject("/F")] = NumberObject(annotation_flags[case])
        if case == "readonly":
            target[NameObject("/Ff")] = NumberObject(1)
        if case == "inherited-readonly":
            target.pop(NameObject("/Ff"), None)
            reference = writer.pages[0]["/Annots"][0]
            parent = writer._add_object(DictionaryObject({
                NameObject("/T"): TextStringObject("group"),
                NameObject("/Ff"): NumberObject(1),
                NameObject("/Kids"): ArrayObject([reference]),
            }))
            target[NameObject("/Parent")] = parent
            writer._root_object["/AcroForm"]["/Fields"][0] = parent
        path = tmp_path / f"{case}.pdf"
        with path.open("wb") as file:
            writer.write(file)
        return path

    return make


@pytest.mark.parametrize("dimension", ["width", "height"])
def test_fill_refuses_zero_area_visible_text_without_publishing(
    geometry_text_form, tmp_path, capsys, dimension,
):
    source = geometry_text_form(dimension)
    before = source.read_bytes()
    output = tmp_path / "refused.pdf"
    status = main([
        "forms", str(source), "--fill", "neighbor=Would be written",
        "--fill", "target=Not drawable", "-o", str(output),
    ])
    report = capsys.readouterr()
    assert (status, "Created:" in report.out, output.exists()) == (1, False, False)
    assert "target" in report.err and "zero-area rectangle" in report.err
    assert source.read_bytes() == before

    # The same broken widget is irrelevant when only its valid neighbor is selected.
    control = tmp_path / "neighbor.pdf"
    assert main(["forms", str(source), "--fill", "neighbor=Visible", "-o", str(control)]) == 0
    reader = PdfReader(control)
    assert reader.get_fields()["target"]["/V"] == "Before"
    assert reader.get_fields()["neighbor"]["/V"] == "Visible"
    annotation = reader.pages[0]["/Annots"][1].get_object()
    assert normal_appearance_text(annotation, reader) == "Visible"
    assert source.read_bytes() == before


@pytest.mark.parametrize(
    "case", ["reversed", "hidden", "no-view", "readonly", "inherited-readonly", "annotation-readonly"],
)
def test_fill_keeps_existing_canonical_behavior_outside_visible_zero_area(
    geometry_text_form, tmp_path, case,
):
    source = geometry_text_form(case)
    output = tmp_path / "updated.pdf"
    name = "group.target" if case == "inherited-readonly" else "target"
    assert main(["forms", str(source), "--fill", f"{name}=Updated", "-o", str(output)]) == 0
    before = PdfReader(source)
    after = PdfReader(output)
    assert after.get_fields()[name]["/V"] == "Updated"
    assert after.get_fields()["neighbor"]["/V"] == "Before"
    a = before.pages[0]["/Annots"][0].get_object()
    b = after.pages[0]["/Annots"][0].get_object()
    for key in ("/F", "/Ff", "/Rect"):
        assert a.get(key) == b.get(key)



def test_zero_area_check_does_not_round_pdf_integer_coordinates():
    from pdfworkbench.forms import _has_visible_zero_area

    left = 2**55
    rect = ArrayObject(NumberObject(n) for n in (left, 30, left + 1, 60))
    widget = DictionaryObject({NameObject("/Rect"): rect})
    assert not _has_visible_zero_area(widget, widget)
    rect[2] = NumberObject(left)
    assert _has_visible_zero_area(widget, widget)
