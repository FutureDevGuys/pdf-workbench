"""Document inspection and metadata editing."""
from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import Dict, Optional

from pypdf import PdfReader
from pypdf.generic import ArrayObject, DictionaryObject, IndirectObject, StreamObject

from .errors import WorkbenchError
from .pdfio import clone_writer, get_pdf_reader, write_pdf
from .utils import human_size

METADATA_KEYS = {
    "title": "/Title",
    "author": "/Author",
    "subject": "/Subject",
    "keywords": "/Keywords",
    "creator": "/Creator",
    "producer": "/Producer",
}


def _count_outline(items) -> int:
    count = 0
    for item in items or []:
        if isinstance(item, list):
            count += _count_outline(item)
        else:
            count += 1
    return count


def _resolve_object(value):
    return value.get_object() if isinstance(value, IndirectObject) else value


def _count_embedded_files(reader: PdfReader) -> int:
    """Count attachment name-tree entries without fetching their file contents."""
    catalog = getattr(reader, "root_object", None)
    if catalog is None:  # pypdf 4.0 exposes the catalog through the trailer.
        catalog = reader.trailer["/Root"]
    names = _resolve_object(catalog.get("/Names"))
    if not isinstance(names, DictionaryObject):
        return 0

    count = 0
    pending = [names.get("/EmbeddedFiles")]
    visited = set()
    while pending:
        node = _resolve_object(pending.pop())
        if not isinstance(node, DictionaryObject) or id(node) in visited:
            continue
        visited.add(id(node))

        # Entries alternate between their primary name and their file specification.
        # Repeated names and alternative names in a file specification don't change the count.
        entries = _resolve_object(node.get("/Names"))
        if isinstance(entries, ArrayObject):
            for index in range(1, len(entries), 2):
                if not isinstance(_resolve_object(entries[index - 1]), (str, bytes)):
                    continue
                spec = _resolve_object(entries[index])
                if isinstance(spec, DictionaryObject):
                    streams = _resolve_object(spec.get("/EF"))
                    if isinstance(streams, DictionaryObject) and any(
                        isinstance(value, (IndirectObject, StreamObject))
                        for value in streams.values()
                    ):
                        count += 1

        kids = _resolve_object(node.get("/Kids"))
        if isinstance(kids, ArrayObject):
            pending.extend(kids)
    return count


def pdf_info(path: Path, password: Optional[str] = None) -> Dict:
    """Collect a one-stop summary of a PDF: pages, sizes, security,
    metadata, and structure counts."""
    reader = get_pdf_reader(path, ask_password=True, password=password)
    sizes = Counter()
    for page in reader.pages:
        box = page.mediabox
        w_in, h_in = float(box.width) / 72.0, float(box.height) / 72.0
        if page.rotation % 180 == 90:
            w_in, h_in = h_in, w_in
        sizes[(round(w_in, 2), round(h_in, 2))] += 1
    meta = {}
    try:
        for label, key in METADATA_KEYS.items():
            value = (reader.metadata or {}).get(key)
            if value:
                meta[label] = str(value)
    except Exception:
        pass
    try:
        outline_count = _count_outline(reader.outline)
    except Exception:
        outline_count = 0
    try:
        attachment_count = _count_embedded_files(reader)
    except Exception:
        attachment_count = 0
    try:
        field_count = len(reader.get_fields() or {})
    except Exception:
        field_count = 0
    return {
        "path": str(Path(path).resolve()),
        "file_size": Path(path).stat().st_size,
        "pdf_version": getattr(reader, "pdf_header", "") or "",
        "pages": len(reader.pages),
        "page_sizes": sizes.most_common(),
        "encrypted": reader.is_encrypted,
        "metadata": meta,
        "bookmarks": outline_count,
        "attachments": attachment_count,
        "form_fields": field_count,
    }


def format_info(info: Dict) -> str:
    lines = [
        f"File:        {info['path']}",
        f"Size:        {human_size(info['file_size'])}",
        f"PDF version: {info['pdf_version'] or 'unknown'}",
        f"Pages:       {info['pages']}",
    ]
    for (w, h), count in info["page_sizes"]:
        lines.append(f"  {count:>4} page(s) at {w} x {h} in")
    lines.append(f"Encrypted:   {'yes' if info['encrypted'] else 'no'}")
    lines.append(f"Bookmarks:   {info['bookmarks']}")
    lines.append(f"Attachments: {info['attachments']}")
    lines.append(f"Form fields: {info['form_fields']}")
    if info["metadata"]:
        lines.append("Metadata:")
        for key, value in info["metadata"].items():
            lines.append(f"  {key:<9} {value}")
    else:
        lines.append("Metadata:    (none)")
    return "\n".join(lines)


def set_metadata(input_pdf: Path, output: Path, updates: Dict[str, str],
                 clear: bool = False, password: Optional[str] = None) -> Path:
    """Set document Info fields. ``clear`` drops existing Info, not other metadata."""
    unknown = set(k.lower() for k in updates) - set(METADATA_KEYS)
    if unknown:
        raise WorkbenchError(
            "Unknown metadata field(s): " + ", ".join(sorted(unknown))
            + ". Choose from: " + ", ".join(sorted(METADATA_KEYS)))
    reader = get_pdf_reader(input_pdf, ask_password=True, password=password)
    if clear:
        try:
            # Exclude the old Info object from the clone rather than copy its
            # entries and rely on a metadata setter absent in older pypdf.
            reader.trailer.pop("/Info", None)
            if "/Info" in reader.trailer:
                raise ValueError("The trailer still contains /Info")
            writer = clone_writer(reader)
            if isinstance(writer._info, IndirectObject):
                # pypdf 4.0/4.1 kept the constructor's reference when cloning
                # without /Info. It may now refer to the cloned page tree.
                writer._info = writer._add_object(DictionaryObject())
            info = _resolve_object(writer._info)
            if info is not None and (not isinstance(info, DictionaryObject) or info):
                raise ValueError("The cloned document does not have empty Info")
        except Exception as exc:
            raise WorkbenchError("Could not clear document Info metadata; no output was written.") from exc
    else:
        writer = clone_writer(reader)
    writer.add_metadata({METADATA_KEYS[k.lower()]: v for k, v in updates.items()})
    return write_pdf(writer, output)
