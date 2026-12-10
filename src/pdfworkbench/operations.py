"""Page-level PDF operations: combine, extract, delete, rotate, split,
insert, interleave, n-up, crop, scale, optimize, extract-images."""
from __future__ import annotations

import copy
import math
import os
import shutil
import tempfile
from pathlib import Path
from typing import Dict, Iterable, Iterator, List, Optional, Sequence, Tuple

from pypdf import PdfReader, PdfWriter, Transformation

from .audit import AuditRow, write_audit_csv
from .errors import WorkbenchError
from .imaging import ImageOptions, add_image_pages, count_image_frames
from .pagespec import parse_page_spec
from .pdfio import atomic_pdf_output, clone_writer, get_pdf_reader, write_pdf
from .utils import (
    IMAGE_EXTS,
    PDF_EXTS,
    normalize_rotation,
    numbered_output_paths,
    resolve_page_size,
    safe_pdf,
)


def add_pdf_page(writer: PdfWriter, reader: PdfReader, page_num: int, rotation: int = 0) -> None:
    if page_num < 1 or page_num > len(reader.pages):
        raise WorkbenchError(f"Page {page_num} is outside range 1-{len(reader.pages)}")
    page = copy.copy(reader.pages[page_num - 1])
    if rotation:
        page.rotate(rotation)
    writer.add_page(page)


def _flat_page(reader: PdfReader, page_num: int, scratch: PdfWriter):
    """A copy of a page with its /Rotate baked into the content, so it can
    be merged onto other pages without surprising orientation. The copy is
    attached to ``scratch`` because pypdf only supports rewriting content
    streams on writer-owned pages."""
    page = scratch.add_page(copy.copy(reader.pages[page_num - 1]))
    try:
        if page.rotation % 360 != 0:
            page.transfer_rotation_to_content()
    except Exception:
        pass
    return page


# ---------- combine / merge ----------

def combine_files(files: Sequence[Path], output: Path, opts: Optional[ImageOptions] = None,
                  ask_password: bool = True, action: str = "combine",
                  bookmarks: bool = True, audit: bool = True,
                  password_cache: Optional[Dict[str, str]] = None,
                  ) -> Tuple[Path, Optional[Path]]:
    """Concatenate PDFs and images into one PDF, in the order given.

    Adds an outline bookmark at each source file's first page (so the
    combined packet stays navigable) and writes an audit CSV by default.
    """
    if not files:
        raise WorkbenchError("No input files to combine.")
    opts = opts or ImageOptions()
    writer = PdfWriter()
    audit_rows: List[AuditRow] = []
    pw_cache: Dict[str, str] = password_cache if password_cache is not None else {}
    out_page = 0
    for path in files:
        path = Path(path)
        ext = path.suffix.lower()
        first_page_index = out_page
        if ext in PDF_EXTS:
            reader = get_pdf_reader(path, pw_cache, ask_password)
            for p in range(1, len(reader.pages) + 1):
                add_pdf_page(writer, reader, p)
                out_page += 1
                audit_rows.append(AuditRow(out_page, str(path.resolve()), str(p), "pdf"))
        elif ext in IMAGE_EXTS:
            frames = count_image_frames(path)
            add_image_pages(writer, path, opts)
            for f in range(1, frames + 1):
                out_page += 1
                audit_rows.append(AuditRow(out_page, str(path.resolve()), str(f), "image"))
        else:
            raise WorkbenchError(f"Unsupported file type: {path}")
        if bookmarks:
            try:
                writer.add_outline_item(title=path.stem, page_number=first_page_index)
            except Exception:
                pass
    write_pdf(writer, output)
    audit_path = write_audit_csv(output, audit_rows, action) if audit else None
    return output, audit_path


def merge_files(files: Sequence[Path], output: Path, **kwargs) -> Tuple[Path, Optional[Path]]:
    """Merge an explicit list of PDF/image files (combine with order given
    on the command line rather than discovered from a folder)."""
    missing = [str(f) for f in files if not Path(f).exists()]
    if missing:
        raise WorkbenchError("Input file(s) not found: " + ", ".join(missing))
    kwargs.setdefault("action", "merge")
    return combine_files([Path(f) for f in files], output, **kwargs)


# ---------- single-document page edits ----------

def select_pages(input_pdf: Path, output: Path, spec: str, audit: bool = True,
                 password: Optional[str] = None) -> Tuple[Path, Optional[Path]]:
    """Extract and/or reorder pages according to a page spec."""
    reader = get_pdf_reader(input_pdf, ask_password=True, password=password)
    pages = parse_page_spec(spec, len(reader.pages))
    writer = PdfWriter()
    audit_rows: List[AuditRow] = []
    for out_page, p in enumerate(pages, 1):
        add_pdf_page(writer, reader, p)
        audit_rows.append(AuditRow(out_page, str(input_pdf.resolve()), str(p), "pdf",
                                   note=f"page_spec={spec}"))
    write_pdf(writer, output)
    audit_path = write_audit_csv(output, audit_rows, "extract-reorder") if audit else None
    return output, audit_path


def delete_pages(input_pdf: Path, output: Path, spec: str, audit: bool = True,
                 password: Optional[str] = None) -> Tuple[Path, Optional[Path]]:
    reader = get_pdf_reader(input_pdf, ask_password=True, password=password)
    to_delete = set(parse_page_spec(spec, len(reader.pages)))
    keep = [p for p in range(1, len(reader.pages) + 1) if p not in to_delete]
    if not keep:
        raise WorkbenchError("Delete spec removes every page.")
    writer = PdfWriter()
    audit_rows: List[AuditRow] = []
    for out_page, p in enumerate(keep, 1):
        add_pdf_page(writer, reader, p)
        audit_rows.append(AuditRow(out_page, str(input_pdf.resolve()), str(p), "pdf",
                                   note=f"deleted={spec}"))
    write_pdf(writer, output)
    audit_path = write_audit_csv(output, audit_rows, "delete-pages") if audit else None
    return output, audit_path


def rotate_pages(input_pdf: Path, output: Path, spec: str, degrees: int,
                 audit: bool = True, password: Optional[str] = None) -> Tuple[Path, Optional[Path]]:
    rot = normalize_rotation(degrees)
    if rot == 0:
        raise WorkbenchError("Use 90, 180, or 270 degrees.")
    reader = get_pdf_reader(input_pdf, ask_password=True, password=password)
    targets = set(parse_page_spec(spec, len(reader.pages)))
    # Clone keeps bookmarks/attachments/metadata; rotation happens in place.
    writer = clone_writer(reader)
    audit_rows: List[AuditRow] = []
    for p in range(1, len(writer.pages) + 1):
        page_rot = rot if p in targets else 0
        if page_rot:
            writer.pages[p - 1].rotate(page_rot)
        audit_rows.append(AuditRow(p, str(input_pdf.resolve()), str(p), "pdf", rotation=page_rot))
    write_pdf(writer, output)
    audit_path = write_audit_csv(output, audit_rows, "rotate-pages") if audit else None
    return output, audit_path


def _numbered_part_names(input_pdf: Path, count: int) -> Iterator[str]:
    for i in range(1, count + 1):
        yield f"{input_pdf.stem}_part{i:02d}.pdf"


def _split_outputs(input_pdf: Path, folder: Path, names: Iterable[str],
                   overwrite: bool) -> Iterator[Path]:
    """Protect the source before publishing any part, including a late alias."""
    if overwrite:
        names = list(names)
        source = input_pdf.stat()
        for name in names:
            dest = folder / name
            try:
                existing = dest.stat()
            except FileNotFoundError:
                continue
            # Match filesystem identity, including symlinks and case-insensitive aliases.
            if os.path.samestat(source, existing):
                raise WorkbenchError(f"Split output {dest} would overwrite the input PDF. "
                                     "Choose a different output folder or omit --overwrite. "
                                     "No split PDFs were written.")
    # Without --overwrite, choose the next free name at the time each part is written.
    for name in names:
        yield safe_pdf(folder / name, overwrite)


def split_pdf(input_pdf: Path, output_folder: Path, groups: Optional[str] = None,
              every: Optional[int] = None, overwrite: bool = False,
              password: Optional[str] = None) -> List[Path]:
    """Split into per-page files, fixed-size chunks (every=N), or explicit
    semicolon-separated groups like '1-3;4-5;6-last'."""
    group_specs = None
    if groups is not None:
        group_specs = [group for group in groups.split(";") if group.strip()]
        if not group_specs:
            raise WorkbenchError("Split groups cannot be blank. Supply at least one page "
                                 "spec or omit --groups to split one PDF per page.")

    reader = get_pdf_reader(input_pdf, ask_password=True, password=password)
    total = len(reader.pages)
    if group_specs is not None:
        page_groups = [parse_page_spec(group, total) for group in group_specs]
    elif every is not None:
        if every < 1:
            raise WorkbenchError("--every must be at least 1.")
        page_groups = [list(range(s, min(s + every, total + 1)))
                       for s in range(1, total + 1, every)]
    else:
        page_groups = [[p] for p in range(1, total + 1)]
    output_folder.mkdir(parents=True, exist_ok=True)
    outputs: List[Path] = []
    names = _numbered_part_names(input_pdf, len(page_groups))
    for pages, out in zip(page_groups, _split_outputs(input_pdf, output_folder, names, overwrite)):
        writer = PdfWriter()
        for p in pages:
            add_pdf_page(writer, reader, p)
        write_pdf(writer, out)
        outputs.append(out)
    return outputs


def insert_pdf(target: Path, source: Path, output: Path, at: Optional[int] = None,
               pages: str = "all", audit: bool = True,
               password: Optional[str] = None) -> Tuple[Path, Optional[Path]]:
    """Insert pages from ``source`` into ``target`` before page ``at``
    (1-based). ``at=None`` or past the end appends."""
    pw_cache: Dict[str, str] = {}
    t_reader = get_pdf_reader(target, pw_cache, True, password)
    s_reader = get_pdf_reader(source, pw_cache, True, password)
    t_total = len(t_reader.pages)
    position = t_total + 1 if at is None else at
    if position < 1 or position > t_total + 1:
        raise WorkbenchError(f"Insert position must be 1-{t_total + 1} (got {at}).")
    src_pages = parse_page_spec(pages, len(s_reader.pages))
    writer = PdfWriter()
    audit_rows: List[AuditRow] = []
    out_page = 0

    def emit(reader, path: Path, p: int, note: str) -> None:
        nonlocal out_page
        add_pdf_page(writer, reader, p)
        out_page += 1
        audit_rows.append(AuditRow(out_page, str(path.resolve()), str(p), "pdf", note=note))

    for p in range(1, position):
        emit(t_reader, target, p, "")
    for p in src_pages:
        emit(s_reader, source, p, f"inserted at {position}")
    for p in range(position, t_total + 1):
        emit(t_reader, target, p, "")
    write_pdf(writer, output)
    audit_path = write_audit_csv(output, audit_rows, "insert") if audit else None
    return output, audit_path


def interleave_pdfs(first: Path, second: Path, output: Path, reverse_second: bool = False,
                    audit: bool = True, password: Optional[str] = None,
                    ) -> Tuple[Path, Optional[Path]]:
    """Collate two PDFs page by page: A1, B1, A2, B2, ...

    With ``reverse_second`` the second file is taken last-page-first -
    exactly what you need after scanning double-sided originals as
    "all fronts" then "all backs in reverse".
    """
    pw_cache: Dict[str, str] = {}
    a_reader = get_pdf_reader(first, pw_cache, True, password)
    b_reader = get_pdf_reader(second, pw_cache, True, password)
    a_pages = list(range(1, len(a_reader.pages) + 1))
    b_pages = list(range(1, len(b_reader.pages) + 1))
    if reverse_second:
        b_pages.reverse()
    writer = PdfWriter()
    audit_rows: List[AuditRow] = []
    out_page = 0
    for i in range(max(len(a_pages), len(b_pages))):
        for reader, path, pages in ((a_reader, first, a_pages), (b_reader, second, b_pages)):
            if i < len(pages):
                add_pdf_page(writer, reader, pages[i])
                out_page += 1
                audit_rows.append(AuditRow(out_page, str(path.resolve()),
                                           str(pages[i]), "pdf", note="interleave"))
    write_pdf(writer, output)
    audit_path = write_audit_csv(output, audit_rows, "interleave") if audit else None
    return output, audit_path


# ---------- layout transforms ----------

# pages-per-sheet -> (columns, rows, use landscape sheet)
_NUP_LAYOUTS = {2: (2, 1, True), 4: (2, 2, False), 6: (3, 2, True),
                9: (3, 3, False), 16: (4, 4, False)}


def nup_pdf(input_pdf: Path, output: Path, per_sheet: int = 2, sheet_size: str = "letter",
            margin_pts: float = 18.0, password: Optional[str] = None) -> Path:
    """Place N source pages per sheet (2, 4, 6, 9, or 16) in reading order."""
    if per_sheet not in _NUP_LAYOUTS:
        raise WorkbenchError("Pages per sheet must be one of: 2, 4, 6, 9, 16.")
    cols, rows, landscape = _NUP_LAYOUTS[per_sheet]
    sheet_w, sheet_h = resolve_page_size(sheet_size)
    if landscape:
        sheet_w, sheet_h = sheet_h, sheet_w
    reader = get_pdf_reader(input_pdf, ask_password=True, password=password)
    total = len(reader.pages)
    writer = PdfWriter()
    scratch = PdfWriter()
    cell_w = (sheet_w - 2 * margin_pts) / cols
    cell_h = (sheet_h - 2 * margin_pts) / rows
    for start in range(0, total, per_sheet):
        sheet = writer.add_blank_page(width=sheet_w, height=sheet_h)
        for offset in range(min(per_sheet, total - start)):
            page = _flat_page(reader, start + offset + 1, scratch)
            box = page.mediabox
            pw, ph = float(box.width), float(box.height)
            scale = min(cell_w / pw, cell_h / ph) * 0.96
            col, row = offset % cols, offset // cols
            tx = margin_pts + col * cell_w + (cell_w - pw * scale) / 2 - float(box.left) * scale
            ty = (sheet_h - margin_pts - (row + 1) * cell_h
                  + (cell_h - ph * scale) / 2 - float(box.bottom) * scale)
            sheet.merge_transformed_page(page, Transformation().scale(scale).translate(tx, ty))
    return write_pdf(writer, output)


def crop_pdf(input_pdf: Path, output: Path, margins_pts: Tuple[float, float, float, float],
             spec: str = "all", password: Optional[str] = None) -> Path:
    """Trim (top, right, bottom, left) points off the selected pages'
    visible area. Margins are removed from the current crop box."""
    top, right, bottom, left = margins_pts
    reader = get_pdf_reader(input_pdf, ask_password=True, password=password)
    targets = set(parse_page_spec(spec, len(reader.pages)))
    # Clone keeps bookmarks/attachments/metadata; boxes change in place.
    writer = clone_writer(reader)
    for p in targets:
        page = writer.pages[p - 1]
        box = page.cropbox
        new_left = float(box.left) + left
        new_bottom = float(box.bottom) + bottom
        new_right = float(box.right) - right
        new_top = float(box.top) - top
        if new_right - new_left < 36 or new_top - new_bottom < 36:
            raise WorkbenchError(
                f"Page {p}: crop margins leave less than half an inch of page.")
        for target_box in (page.mediabox, page.cropbox):
            target_box.lower_left = (new_left, new_bottom)
            target_box.upper_right = (new_right, new_top)
    return write_pdf(writer, output)


def scale_pdf(input_pdf: Path, output: Path, size: str = "letter", spec: str = "all",
              password: Optional[str] = None) -> Path:
    """Resize selected pages onto a uniform target size, scaled
    proportionally and centered (mixed-size documents become consistent)."""
    target_w, target_h = resolve_page_size(size)
    reader = get_pdf_reader(input_pdf, ask_password=True, password=password)
    targets = set(parse_page_spec(spec, len(reader.pages)))
    writer = PdfWriter()
    scratch = PdfWriter()
    for p in range(1, len(reader.pages) + 1):
        if p not in targets:
            writer.add_page(copy.copy(reader.pages[p - 1]))
            continue
        page = _flat_page(reader, p, scratch)
        box = page.mediabox
        pw, ph = float(box.width), float(box.height)
        out_w, out_h = (target_w, target_h) if (pw <= ph) == (target_w <= target_h) \
            else (target_h, target_w)
        scale = min(out_w / pw, out_h / ph)
        tx = (out_w - pw * scale) / 2 - float(box.left) * scale
        ty = (out_h - ph * scale) / 2 - float(box.bottom) * scale
        blank = writer.add_blank_page(width=out_w, height=out_h)
        blank.merge_transformed_page(page, Transformation().scale(scale).translate(tx, ty))
    return write_pdf(writer, output)


# ---------- optimize / extract images ----------

def optimize_pdf(input_pdf: Path, output: Path, image_quality: Optional[int] = None,
                 password: Optional[str] = None) -> Path:
    """Losslessly compress content streams and deduplicate objects.
    With ``image_quality`` (1-95), also re-encode embedded images as JPEG
    at that quality - much smaller, slightly lossy."""
    reader = get_pdf_reader(input_pdf, ask_password=True, password=password)
    writer = clone_writer(reader)
    for page in writer.pages:
        try:
            page.compress_content_streams()
        except Exception:
            pass
    if image_quality is not None:
        if not 1 <= image_quality <= 95:
            raise WorkbenchError("Image quality must be between 1 and 95.")
        for page in writer.pages:
            try:
                images = page.images
            except Exception:
                continue
            for img in images:
                try:
                    img.replace(img.image, quality=image_quality)
                except Exception:
                    continue
    try:
        writer.compress_identical_objects()
    except Exception:
        pass
    return write_pdf(writer, output)


def repair_pdf(input_pdf: Path, output: Path,
               password: Optional[str] = None) -> Tuple[Path, int, List[int]]:
    """Best-effort rebuild of a damaged PDF: salvage every page that can
    still be parsed. Returns (output, pages_recovered, pages_skipped)."""
    reader = get_pdf_reader(input_pdf, ask_password=True, password=password)
    writer = PdfWriter()
    skipped: List[int] = []
    try:
        total = len(reader.pages)
    except Exception as exc:
        raise WorkbenchError(f"Could not read the page tree of {input_pdf}\n{exc}") from exc
    for p in range(1, total + 1):
        try:
            writer.add_page(reader.pages[p - 1])
        except Exception:
            skipped.append(p)
    if len(writer.pages) == 0:
        raise WorkbenchError(f"No pages could be recovered from {input_pdf}")
    write_pdf(writer, output)
    return output, total - len(skipped), skipped


def _safe_part_name(title: str, index: int) -> str:
    import re
    cleaned = re.sub(r"[^\w\- ]", "", str(title)).strip().replace(" ", "_")
    return cleaned[:48] or f"part{index:02d}"


def split_pdf_by_bookmarks(input_pdf: Path, output_folder: Path,
                           overwrite: bool = False,
                           password: Optional[str] = None) -> List[Path]:
    """Split at every top-level bookmark; parts are named after the
    bookmark titles. Pages before the first bookmark become a
    'front_matter' part."""
    from .bookmarks import _list_bookmarks_from_reader
    reader = get_pdf_reader(input_pdf, ask_password=True, password=password)
    total = len(reader.pages)
    tops: List[Tuple[str, int]] = []
    seen_pages = set()
    for level, title, page in _list_bookmarks_from_reader(reader):
        if level == 0 and page and page not in seen_pages:
            tops.append((title, page))
            seen_pages.add(page)
    if not tops:
        raise WorkbenchError(f"{input_pdf} has no top-level bookmarks to split by.")
    tops.sort(key=lambda item: item[1])
    if tops[0][1] > 1:
        tops.insert(0, ("front_matter", 1))
    output_folder.mkdir(parents=True, exist_ok=True)
    outputs: List[Path] = []
    names = (f"{i:02d}_{_safe_part_name(title, i)}.pdf" for i, (title, _) in enumerate(tops, 1))
    for i, out in enumerate(_split_outputs(input_pdf, output_folder, names, overwrite)):
        start = tops[i][1]
        end = tops[i + 1][1] - 1 if i + 1 < len(tops) else total
        writer = PdfWriter()
        for p in range(start, end + 1):
            add_pdf_page(writer, reader, p)
        write_pdf(writer, out)
        outputs.append(out)
    return outputs


class _ByteCounter:
    """Count a pypdf writer's bytes without buffering page data in RAM."""

    def __init__(self) -> None:
        self.size = 0

    def write(self, data: bytes) -> int:
        self.size += len(data)
        return len(data)

    def tell(self) -> int:
        return self.size

    def flush(self) -> None:
        pass


def split_pdf_by_size(input_pdf: Path, output_folder: Path, max_mb: float,
                      overwrite: bool = False,
                      password: Optional[str] = None) -> List[Path]:
    """Split at page boundaries; every published file is at most ``max_mb`` MiB."""
    if not math.isfinite(max_mb) or max_mb <= 0:
        raise WorkbenchError("--max-mb must be positive and finite.")
    numerator, denominator = max_mb.as_integer_ratio()
    limit = numerator * 1048576 // denominator
    if not limit:
        raise WorkbenchError("--max-mb must allow at least one byte.")
    reader = get_pdf_reader(input_pdf, ask_password=True, password=password)
    total = len(reader.pages)

    def writer_for(pages: range) -> PdfWriter:
        writer = PdfWriter()
        for page in pages:
            add_pdf_page(writer, reader, page)
        return writer

    with tempfile.TemporaryDirectory(prefix="pdfworkbench-split-") as scratch:
        parts: List[Path] = []

        def prepare(pages: range) -> None:
            part = Path(scratch) / f"{len(parts) + 1}.pdf"
            write_pdf(writer_for(pages), part)
            size = part.stat().st_size
            if size <= limit:
                parts.append(part)
                return
            if len(pages) == 1:
                raise WorkbenchError(
                    f"Page {pages.start} needs {size:,} bytes as a standalone PDF; "
                    f"the limit is {limit:,} bytes. Increase the limit or shrink the page. "
                    "No split PDFs were written.")
            part.unlink()
            middle = len(pages) // 2
            prepare(pages[:middle])
            prepare(pages[middle:])

        # Standalone sizes are cheap estimates for grouping, not the size contract.
        start, estimated = 1, 0
        for page in range(1, total + 1):
            counter = _ByteCounter()
            writer_for(range(page, page + 1)).write(counter)
            if start < page and estimated + counter.size > limit:
                prepare(range(start, page))
                start, estimated = page, 0
            estimated += counter.size
        if start <= total:
            prepare(range(start, total + 1))

        # Publish the very same metadata-stamped bytes that passed preflight.
        # A late indivisible page therefore never creates or overwrites any part.
        output_folder.mkdir(parents=True, exist_ok=True)
        outputs: List[Path] = []
        names = _numbered_part_names(input_pdf, len(parts))
        for part, out in zip(parts, _split_outputs(input_pdf, output_folder, names, overwrite)):
            with part.open("rb") as source, atomic_pdf_output(out) as dest:
                shutil.copyfileobj(source, dest)
            outputs.append(out)
        return outputs


def extract_images(input_pdf: Path, output_folder: Path, spec: str = "all",
                   password: Optional[str] = None) -> List[Path]:
    """Save embedded images in page order, numbering already occupied names."""
    def write_image(path: Path, data: bytes) -> Path:
        for candidate in numbered_output_paths(path):
            try:
                stream = candidate.open("xb")
            except FileExistsError:
                continue
            owned = None
            try:
                with stream:
                    owned = os.fstat(stream.fileno())
                    stream.write(data)
            except BaseException:
                # An interrupted export must not leave a partial image or
                # remove a different file now occupying the reserved name.
                try:
                    if owned is not None and os.path.samestat(owned, candidate.lstat()):
                        candidate.unlink()
                except OSError:
                    pass
                raise
            return candidate
        raise WorkbenchError(f"Could not find an unused output name for {path}")

    reader = get_pdf_reader(input_pdf, ask_password=True, password=password)
    pages = parse_page_spec(spec, len(reader.pages))
    output_folder.mkdir(parents=True, exist_ok=True)
    outputs: List[Path] = []
    for p in pages:
        try:
            images = reader.pages[p - 1].images
        except Exception:
            continue
        for i, img in enumerate(images, 1):
            suffix = Path(img.name).suffix or ".png"
            out = output_folder / f"{input_pdf.stem}_p{p:03d}_img{i:02d}{suffix}"
            try:
                data = img.data
            except Exception:
                continue
            try:
                outputs.append(write_image(out, data))
            except OSError as exc:
                raise WorkbenchError(f"Could not save embedded image {out}: {exc}") from exc
    if not outputs:
        raise WorkbenchError("No extractable embedded images found on the selected pages.")
    return outputs
