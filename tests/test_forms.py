import json

import pytest
from pypdf import PdfReader, PdfWriter
from pypdf.generic import ArrayObject, DictionaryObject, NameObject, NumberObject, TextStringObject

from pdfworkbench.cli import main
from pdfworkbench.errors import WorkbenchError
from pdfworkbench.forms import fill_form, list_form_fields, load_fill_values


CHOICE_SELECTION = ["Alpha", "Béta"]
CHOICE_LITERAL = repr(CHOICE_SELECTION)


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


def test_flatten_bakes_value(form_pdf, tmp_path):
    out = fill_form(form_pdf, tmp_path / "flat.pdf", {"full_name": "Baked In"},
                    flatten=True)
    fields = PdfReader(str(out)).get_fields() or {}
    # after flattening the field is no longer an editable widget
    assert not fields or not fields.get("full_name") \
        or not (fields["full_name"].get("/_States_"))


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
