"""AcroForm support: list fields, fill them, optionally flatten."""
from __future__ import annotations

import inspect
import json
from pathlib import Path
from typing import Dict, Optional

from pypdf import PdfWriter

from .errors import WorkbenchError
from .pdfio import get_pdf_reader, write_pdf


def list_form_fields(path: Path, password: Optional[str] = None) -> Dict[str, Dict]:
    """Return {field_name: {type, value, states}} for every form field."""
    reader = get_pdf_reader(path, ask_password=True, password=password)
    fields = reader.get_fields() or {}
    result: Dict[str, Dict] = {}
    for name, field in fields.items():
        info = {
            "type": str(field.get("/FT", "")).lstrip("/") or "?",
            "value": field.get("/V", ""),
        }
        states = field.get("/_States_")
        if states:
            info["states"] = [str(s) for s in states]
        result[str(name)] = info
    return result


def load_fill_values(pairs=None, json_file: Optional[Path] = None) -> Dict[str, str]:
    """Build fill values from NAME=VALUE pairs and/or a JSON object file."""
    from .utils import parse_kv_pairs
    values: Dict[str, str] = {}
    if json_file is not None:
        try:
            data = json.loads(Path(json_file).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise WorkbenchError(f"Could not read fill JSON: {json_file}\n{exc}") from exc
        if not isinstance(data, dict):
            raise WorkbenchError("Fill JSON must be an object of {field: value}.")
        values.update({str(k): str(v) for k, v in data.items()})
    values.update(parse_kv_pairs(pairs, what="form field"))
    return values


def fill_form(input_pdf: Path, output: Path, values: Dict[str, str],
              flatten: bool = False, password: Optional[str] = None) -> Path:
    """Fill form fields by name. ``flatten`` bakes values into the page
    so they are no longer editable."""
    if not values:
        raise WorkbenchError("No form values given.")
    reader = get_pdf_reader(input_pdf, ask_password=True, password=password)
    known = set(str(k) for k in (reader.get_fields() or {}))
    unknown = set(values) - known
    if unknown:
        raise WorkbenchError(
            "Unknown form field(s): " + ", ".join(sorted(unknown))
            + (". Available: " + ", ".join(sorted(known)) if known else
               ". This PDF has no form fields."))
    writer = PdfWriter()
    writer.append(reader)
    kwargs = {"auto_regenerate": False}
    if "flatten" in inspect.signature(writer.update_page_form_field_values).parameters:
        kwargs["flatten"] = flatten
    elif flatten:
        raise WorkbenchError("This pypdf version cannot flatten forms; "
                             "upgrade pypdf to 5.0 or newer.")
    try:
        writer.update_page_form_field_values(None, values, **kwargs)
    except TypeError:
        for page in writer.pages:
            try:
                writer.update_page_form_field_values(page, values, **kwargs)
            except Exception:
                continue
    return write_pdf(writer, output)
