"""AcroForm support: list fields, fill them, optionally flatten."""
from __future__ import annotations

import inspect
import json
from math import isclose, isfinite
from pathlib import Path
from typing import Dict, Optional, Tuple

from pypdf import PdfWriter
from pypdf.constants import AnnotationFlag, FieldDictionaryAttributes
from pypdf.generic import (
    ArrayObject,
    ContentStream,
    DictionaryObject,
    NameObject,
    NullObject,
    StreamObject,
    TextStringObject,
)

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


def _coordinates(obj, count: int) -> Optional[Tuple[float, ...]]:
    obj = obj.get_object() if obj is not None else None
    if not isinstance(obj, ArrayObject) or len(obj) != count:
        return None
    if not all(isinstance(n, (int, float)) for n in obj):
        return None
    try:
        values = tuple(float(n) for n in obj)
    except OverflowError:
        return None
    return values if all(map(isfinite, values)) else None


def _box_coordinates(box) -> Optional[Tuple[float, ...]]:
    coords = _coordinates(box, 4)
    if coords is None or coords[0] >= coords[2] or coords[1] >= coords[3]:
        return None
    return coords


def _can_translate_appearance(appearance: StreamObject, rect: Tuple[float, ...]) -> bool:
    # An interactive viewer maps the transformed appearance box to the widget
    # rectangle; pypdf's page stamp only translates to the widget's origin.
    matrix = appearance.get("/Matrix")
    if matrix is not None and _coordinates(matrix, 6) != (1, 0, 0, 1, 0, 0):
        return False
    box = _box_coordinates(appearance.get("/BBox"))
    expected = (0, 0, rect[2] - rect[0], rect[3] - rect[1])
    return box is not None and all(
        isclose(actual, target, rel_tol=0.0, abs_tol=0.01)
        for actual, target in zip(box, expected)
    )


def _isolate_page_graphics(writer: PdfWriter, page, page_number: int) -> None:
    key = NameObject("/Contents")
    raw = page.get(key)
    original = raw.get_object() if raw is not None else None
    if original is None or isinstance(original, NullObject):
        page.pop(key, None)
        return
    if (
        not isinstance(original, (ArrayObject, StreamObject))
        or isinstance(original, ArrayObject)
        and any(not isinstance(ref.get_object(), (StreamObject, NullObject)) for ref in original)
    ):
        raise WorkbenchError(f"Cannot flatten forms: invalid page content (page {page_number}).")
    content = page.get_contents()
    if content is None:
        raise WorkbenchError(f"Cannot flatten forms: invalid page content (page {page_number}).")

    # Verify we can restore the original graphics state before pypdf appends a
    # drawing. A widget is normally unaffected by the page's final clip or CTM.
    data = content.get_data()
    depth = 0
    unbalanced = WorkbenchError(
        f"Cannot flatten forms: unbalanced page graphics state (page {page_number})."
    )
    for operands, op in content.operations:
        if op in (b"q", b"Q"):
            depth += 1 if op == b"q" else -1
            if operands or depth < 0:
                raise unbalanced
    if depth:
        raise unbalanced

    fresh = ContentStream(None, writer)
    fresh.set_data(data)
    fresh.isolate_graphics_state()
    # Detach before replacing: pypdf may otherwise nullify or overwrite the
    # original content objects, which other pages are allowed to share.
    del page[key]
    page.replace_contents(fresh)


def _copy_page_drawing_resources(page) -> DictionaryObject:
    # pypdf mutates these resource maps in place; other pages may share them.
    inherited = page.get_inherited("/Resources")
    resources = DictionaryObject(inherited.get_object()) if inherited else DictionaryObject()
    for key in ("/Font", "/XObject"):
        if key in resources:
            resources[NameObject(key)] = DictionaryObject(resources[key])
    page[NameObject("/Resources")] = resources
    return resources.setdefault(NameObject("/XObject"), DictionaryObject())


def _widget_mapping_name(xobjects: DictionaryObject) -> str:
    # pypdf uses the mapping name as the suffix of its page-local /Fm_ resource.
    index = len(xobjects)
    while True:
        name = f"pdfworkbench_widget_{index}"
        if NameObject(f"/Fm_{name}") not in xobjects:
            return name
        index += 1


def _paint_widget(writer: PdfWriter, page, ref, name: str, value: str,
                  field: DictionaryObject, xobjects: DictionaryObject) -> NameObject:
    widget = ref.get_object()
    hidden = AnnotationFlag.INVISIBLE | AnnotationFlag.HIDDEN | AnnotationFlag.NO_VIEW
    rect = _box_coordinates(widget.get("/Rect"))
    if int(widget.get("/F", 0)) & hidden or rect is None:
        raise WorkbenchError(f"Cannot flatten field {name!r}: widget is hidden or has no area.")
    if field.get("/FT") != "/Btn":
        # pypdf replaces existing text appearance streams in-place, which can
        # also change an unrelated widget sharing that stream. Allocate a new one.
        widget.pop(NameObject("/AP"), None)
    existing = set(xobjects)
    annots_key = NameObject("/Annots")
    original = page.raw_get(annots_key)
    mapping_key = NameObject("/TM")
    mapping_name = _widget_mapping_name(xobjects)
    owners = (field,) if field is widget else (field, widget)
    mappings = [owner.raw_get(mapping_key) if mapping_key in owner else None for owner in owners]
    try:
        # The native writer reuses existing /Fm_ names. Give each selected
        # widget its own temporary mapping name without changing its real /T.
        # Older pypdf derives a text stamp's name from the widget itself.
        for owner in owners:
            owner[mapping_key] = TextStringObject(mapping_name)
        # pypdf also matches the unqualified /T. Present only the exact selected
        # widget so a short name cannot modify another field with the same name.
        page[annots_key] = ArrayObject([ref])
        writer.update_page_form_field_values(
            page, {mapping_name: value}, auto_regenerate=None, flatten=True,
        )
    finally:
        page[annots_key] = original
        for owner, previous in zip(owners, mappings):
            if previous is None:
                owner.pop(mapping_key, None)
            else:
                owner[mapping_key] = previous
    added = set(xobjects) - existing
    if len(added) == 1:
        name_added = added.pop()
        appearance = xobjects[name_added]
        if (
            isinstance(appearance, StreamObject)
            and appearance.get("/Subtype") == "/Form"
            and appearance.get_data()
        ):
            if not _can_translate_appearance(appearance, rect):
                raise WorkbenchError(f"Cannot flatten field {name!r}: unsupported appearance placement.")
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
    for page_number, page in enumerate(writer.pages, 1):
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
                _isolate_page_graphics(writer, page, page_number)
                xobjects = _copy_page_drawing_resources(page)
            drawn.add(_paint_widget(
                writer, page, ref, name, values[name], selected[name], xobjects,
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
