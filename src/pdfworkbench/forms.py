"""AcroForm support: list fields, fill them, optionally flatten."""
from __future__ import annotations

import inspect
import json
from math import isfinite
from pathlib import Path
from typing import Dict, Optional

from pypdf import PdfWriter
from pypdf.constants import AnnotationFlag, FieldDictionaryAttributes
from pypdf.generic import ArrayObject, DictionaryObject, NameObject, StreamObject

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


def _flatten_targets(writer: PdfWriter, values: Dict[str, str]):
    fields = writer.get_fields() or {}
    selected = {}
    widgets = {}
    for name in values:
        field = fields[name].indirect_reference.get_object()
        field_type = field.get("/FT")
        if field_type not in ("/Tx", "/Ch", "/Btn") or (
            field_type == "/Btn"
            and int(field.get("/Ff", 0)) & FieldDictionaryAttributes.FfBits.Pushbutton
        ):
            raise WorkbenchError(f"Cannot flatten field {name!r}: unsupported field type.")
        children = field.get("/Kids")
        children = children.get_object() if children is not None else ArrayObject()
        if not isinstance(children, ArrayObject):
            raise WorkbenchError(f"Cannot flatten field {name!r}: invalid widget list.")
        if field.get("/Subtype") == "/Widget" and not children:
            own_widgets = [field]
        elif field.get("/Subtype") != "/Widget" and children:
            own_widgets = [child.get_object() for child in children]
            if any(
                widget.get("/Subtype") != "/Widget"
                or "/T" in widget
                or "/TM" in widget
                or widget.get("/Parent") is None
                or widget["/Parent"] is not field
                for widget in own_widgets
            ):
                raise WorkbenchError(f"Cannot flatten field {name!r}: not a terminal form field.")
        else:
            raise WorkbenchError(f"Cannot flatten field {name!r}: no usable widgets.")
        selected[name] = field
        for widget in own_widgets:
            if id(widget) in widgets:
                raise WorkbenchError(f"Cannot flatten field {name!r}: ambiguous widget reference.")
            widgets[id(widget)] = name
    return selected, widgets


def _box_has_area(box) -> bool:
    box = box.get_object() if box is not None else None
    if not isinstance(box, ArrayObject) or len(box) != 4:
        return False
    left, bottom, right, top = (float(n) for n in box)
    return all(map(isfinite, (left, bottom, right, top))) and left < right and bottom < top


def _copy_page_drawing_resources(page) -> DictionaryObject:
    # pypdf mutates the resource maps (and sometimes the contents array) in place.
    # Isolate these from other pages that share or inherit them.
    inherited = page.get_inherited("/Resources")
    resources = DictionaryObject(inherited.get_object()) if inherited else DictionaryObject()
    for key in ("/Font", "/XObject"):
        if key in resources:
            resources[NameObject(key)] = DictionaryObject(resources[key])
    page[NameObject("/Resources")] = resources
    contents = page.get("/Contents")
    if contents is not None and isinstance(contents.get_object(), ArrayObject):
        page[NameObject("/Contents")] = ArrayObject(contents.get_object())
    return resources.setdefault(NameObject("/XObject"), DictionaryObject())


def _paint_widget(writer: PdfWriter, page, ref, name: str, value: str,
                  field_type: str, xobjects: DictionaryObject) -> NameObject:
    widget = ref.get_object()
    hidden = AnnotationFlag.INVISIBLE | AnnotationFlag.HIDDEN | AnnotationFlag.NO_VIEW
    if int(widget.get("/F", 0)) & hidden or not _box_has_area(widget.get("/Rect")):
        raise WorkbenchError(f"Cannot flatten field {name!r}: widget is hidden or has no area.")
    if field_type != "/Btn":
        # pypdf replaces existing text appearance streams in-place, which can
        # also change an unrelated widget sharing that stream. Allocate a new one.
        widget.pop(NameObject("/AP"), None)
    existing = set(xobjects)
    annots_key = NameObject("/Annots")
    original = page.raw_get(annots_key)
    try:
        # pypdf also matches the unqualified /T. Present only the exact selected
        # widget so a short name cannot modify another field with the same name.
        page[annots_key] = ArrayObject([ref])
        writer.update_page_form_field_values(
            page, {name: value}, auto_regenerate=None, flatten=True,
        )
    finally:
        page[annots_key] = original
    added = set(xobjects) - existing
    if len(added) == 1:
        name_added = added.pop()
        appearance = xobjects[name_added]
        if (
            isinstance(appearance, StreamObject)
            and appearance.get("/Subtype") == "/Form"
            and _box_has_area(appearance.get("/BBox"))
            and appearance.get_data()
        ):
            return name_added
    raise WorkbenchError(f"Cannot flatten field {name!r}: no distinct usable appearance was drawn.")


def _remove_flattened_fields(form, selected) -> None:
    removed = set()
    for name, field in selected.items():
        while field is not None:
            parent = field.get("/Parent")
            parent = parent.get_object() if parent is not None else None
            siblings = form["/Fields"] if parent is None else parent["/Kids"]
            remaining = [ref for ref in siblings if ref.get_object() is not field]
            if id(field) in removed or len(remaining) != len(siblings) - 1:
                raise WorkbenchError(f"Cannot flatten field {name!r}: inconsistent form hierarchy.")
            removed.add(id(field))
            siblings[:] = remaining
            if parent is None or siblings or parent.get("/Subtype") == "/Widget":
                break
            # Keep a nonterminal ancestor only while it still has a field/widget.
            field = parent
    calculation_order = form.get("/CO")
    if calculation_order is not None:
        order = calculation_order.get_object()
        order[:] = [ref for ref in order if id(ref.get_object()) not in removed]


def _flatten_form_fields(writer: PdfWriter, values: Dict[str, str]) -> None:
    form = writer.root_object["/AcroForm"]
    if "/XFA" in form:
        raise WorkbenchError("Cannot flatten XFA forms.")
    selected, widgets = _flatten_targets(writer, values)
    selected_ids = {id(field) for field in selected.values()}
    placed = set()
    painted_pages = []
    button_states = set()
    for page in writer.pages:
        refs = page.get("/Annots")
        if refs is None:
            continue
        refs = refs.get_object()
        if not isinstance(refs, ArrayObject):
            continue
        drawn = set()
        to_remove = set()
        xobjects = None
        for ref in refs:
            widget = ref.get_object()
            identifier = id(widget)
            if identifier not in widgets:
                if isinstance(widget, DictionaryObject) and widget.get("/Subtype") == "/Widget":
                    parent = widget.get("/Parent")
                    if parent is not None and id(parent.get_object()) in selected_ids:
                        raise WorkbenchError("Cannot flatten a field with an unregistered widget.")
                continue
            name = widgets[identifier]
            if identifier in placed:
                raise WorkbenchError(f"Cannot flatten field {name!r}: widget is placed more than once.")
            if xobjects is None:
                xobjects = _copy_page_drawing_resources(page)
            drawn.add(_paint_widget(
                writer, page, ref, name, values[name], selected[name]["/FT"], xobjects,
            ))
            to_remove.add(identifier)
            placed.add(identifier)
            if widget.get("/AS") == values[name]:
                button_states.add(name)
        if drawn:
            content = page.get_contents()
            invoked = {
                operands[0] for operands, op in content.operations
                if op == b"Do" and len(operands) == 1
            } if content is not None else set()
            if not drawn <= invoked:
                raise WorkbenchError("Cannot flatten forms: page content is missing a widget drawing.")
            painted_pages.append((refs, to_remove))

    if missing := set(widgets) - placed:
        names = ", ".join(sorted({widgets[widget] for widget in missing}))
        raise WorkbenchError(f"Cannot flatten form field(s) without a page widget: {names}.")
    for name, field in selected.items():
        if field.get("/FT") == "/Btn" and name not in button_states:
            raise WorkbenchError(f"Cannot flatten field {name!r}: unknown button appearance state.")

    for refs, to_remove in painted_pages:
        refs[:] = [ref for ref in refs if id(ref.get_object()) not in to_remove]
    _remove_flattened_fields(form, selected)
    if set(values) & (writer.get_fields() or {}).keys():
        raise WorkbenchError("Cannot flatten forms: another field has the same qualified name.")


def fill_form(input_pdf: Path, output: Path, values: Dict[str, str],
              flatten: bool = False, password: Optional[str] = None) -> Path:
    """Fill form fields by name. ``flatten`` bakes values into the page
    so they are no longer editable."""
    if not values:
        raise WorkbenchError("No form values given.")
    reader = get_pdf_reader(input_pdf, ask_password=True, password=password)
    try:
        known = set(str(k) for k in (reader.get_fields() or {}))
    except Exception as exc:
        if not flatten:
            raise
        raise WorkbenchError(f"Could not inspect form fields in {input_pdf}: {exc}") from exc
    unknown = set(values) - known
    if unknown:
        raise WorkbenchError(
            "Unknown form field(s): " + ", ".join(sorted(unknown))
            + (". Available: " + ", ".join(sorted(known)) if known else
               ". This PDF has no form fields."))
    writer = PdfWriter()
    supports_flatten = "flatten" in inspect.signature(writer.update_page_form_field_values).parameters
    if flatten:
        if not supports_flatten:
            raise WorkbenchError("This pypdf version cannot flatten forms; "
                                 "upgrade pypdf to a version that supports form flattening.")
        try:
            writer.clone_document_from_reader(reader)
            _flatten_form_fields(writer, values)
        except WorkbenchError:
            raise
        except Exception as exc:
            raise WorkbenchError(f"Could not flatten form in {input_pdf}: {exc}") from exc
        return write_pdf(writer, output)

    writer.append(reader)
    kwargs = {"auto_regenerate": False}
    if supports_flatten:
        kwargs["flatten"] = False
    try:
        writer.update_page_form_field_values(None, values, **kwargs)
    except TypeError:
        for page in writer.pages:
            try:
                writer.update_page_form_field_values(page, values, **kwargs)
            except Exception:
                continue
    return write_pdf(writer, output)
