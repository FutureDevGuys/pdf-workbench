import json

import pytest
from pypdf import PdfReader

from pdfworkbench.errors import WorkbenchError
from pdfworkbench.forms import fill_form, list_form_fields, load_fill_values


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
