"""Interactive menu.

Design notes:
- Actions are grouped on one screen; pick by number OR by keyword
  ("watermark", "split", ...). Blank input re-shows the menu.
- Any prompt accepts 'q' to cancel back to the menu, and offers a
  sensible default shown in [brackets] (Enter accepts it).
- The session remembers the last folder and last PDF you used and
  offers them as defaults for the next action.
"""
from __future__ import annotations

import os
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from . import TOOL_NAME, __version__, deps
from .errors import WorkbenchError
from .utils import PAGE_SIZES, clean_path_text, open_default

USE_COLOR = sys.stdout.isatty() and not os.environ.get("NO_COLOR")


def _c(code: str, text: str) -> str:
    return f"\033[{code}m{text}\033[0m" if USE_COLOR else text


class Cancelled(Exception):
    """User typed 'q' at a prompt: return to the menu quietly."""


@dataclass
class Session:
    last_folder: Path = field(default_factory=Path.cwd)
    last_pdf: Optional[Path] = None
    password_cache: Dict[str, str] = field(default_factory=dict)


# ---------- prompt helpers ----------

def ask(prompt: str, default: Optional[str] = None) -> str:
    suffix = f" [{default}]" if default not in (None, "") else ""
    raw = input(f"{prompt}{suffix}: ").strip()
    if raw.lower() == "q":
        raise Cancelled()
    return raw if raw else (default or "")


def ask_yes_no(prompt: str, default: bool = False) -> bool:
    label = "Y/n" if default else "y/N"
    while True:
        raw = input(f"{prompt} ({label}): ").strip().lower()
        if raw == "q":
            raise Cancelled()
        if not raw:
            return default
        if raw in {"y", "yes"}:
            return True
        if raw in {"n", "no"}:
            return False
        print("Please answer y or n (or q to cancel).")


def ask_path(prompt: str, default: Optional[Path] = None, must_exist: bool = False,
             folder: bool = False) -> Path:
    while True:
        raw = ask(prompt, str(default) if default else None)
        if not raw:
            print("A path is needed (or q to cancel).")
            continue
        path = Path(clean_path_text(raw)).expanduser()
        if must_exist and not path.exists():
            print(f"Not found: {path}")
            continue
        if folder and path.exists() and not path.is_dir():
            print(f"That is not a folder: {path}")
            continue
        return path


def ask_int(prompt: str, default: Optional[int] = None, lo: Optional[int] = None,
            hi: Optional[int] = None) -> int:
    while True:
        raw = ask(prompt, str(default) if default is not None else None)
        try:
            value = int(raw)
        except ValueError:
            print("Please enter a whole number (or q to cancel).")
            continue
        if (lo is not None and value < lo) or (hi is not None and value > hi):
            print(f"Value must be between {lo} and {hi}.")
            continue
        return value


def ask_float(prompt: str, default: float) -> float:
    while True:
        raw = ask(prompt, str(default))
        try:
            return float(raw)
        except ValueError:
            print("Please enter a number (or q to cancel).")


def ask_choice(prompt: str, choices: List[str], default: str) -> str:
    label = "/".join(choices)
    while True:
        raw = ask(f"{prompt} ({label})", default).lower()
        if raw in choices:
            return raw
        print(f"Choose one of: {label}")


def _folder(session: Session, prompt: str = "Folder") -> Path:
    path = ask_path(prompt, session.last_folder, must_exist=True, folder=True)
    session.last_folder = path
    return path


def _pdf(session: Session, prompt: str = "Input PDF") -> Path:
    path = ask_path(prompt, session.last_pdf, must_exist=True)
    session.last_pdf = path
    return path


def _out_pdf(prompt: str, default: Path) -> Path:
    from .utils import safe_pdf
    path = ask_path(prompt, default)
    candidate = path if path.suffix.lower() == ".pdf" else path.with_suffix(".pdf")
    overwrite = candidate.exists() and ask_yes_no("Output exists. Overwrite it", False)
    return safe_pdf(path, overwrite)


def _out_csv(prompt: str, default: Path) -> Path:
    from .utils import safe_csv
    path = ask_path(prompt, default)
    candidate = path if path.suffix.lower() == ".csv" else path.with_suffix(".csv")
    overwrite = candidate.exists() and ask_yes_no("Output exists. Overwrite it", False)
    return safe_csv(path, overwrite)


def _pagespec(total: int, prompt: str = "Pages", default: str = "all") -> str:
    from .pagespec import describe_spec_help, parse_page_spec
    print(_c("2", describe_spec_help(total)))
    while True:
        spec = ask(prompt, default)
        try:
            pages = parse_page_spec(spec, total)
            print(_c("2", f"  -> {len(pages)} page(s) selected"))
            return spec
        except WorkbenchError as exc:
            print(f"Problem: {exc}")


def _image_opts(simple: bool = True):
    from .config import default_image_options, load_config
    from .imaging import ImageOptions
    cfg = load_config()
    summary = f"{cfg['page_size']}, {cfg['margin_in']}in margin"
    if simple and ask_yes_no(f"Use standard image settings ({summary})", True):
        return default_image_options()
    size = ask_choice("Image page size", sorted(PAGE_SIZES) + ["auto"], cfg["page_size"])
    margin = ask_float("Image margin in inches", cfg["margin_in"])
    dpi = ask_float("DPI for auto page size", float(cfg["dpi"])) if size == "auto" \
        else float(cfg["dpi"])
    auto = ask_yes_no("Auto-orient image pages between portrait/landscape",
                      cfg["auto_orient"])
    return ImageOptions(size, margin * 72, auto, dpi)


def _done(output: Path, audit: Optional[Path] = None, offer_open: bool = True) -> None:
    print(_c("32", f"\nCreated: {output}"))
    if audit:
        print(f"Audit log: {audit}")
    if offer_open and ask_yes_no("Open it now", False):
        open_default(output)


def _scan_and_confirm(session: Session, folder: Path) -> Optional[List[Path]]:
    from .pdfio import count_source_pages
    from .utils import discover_supported_files, rel_or_abs
    recursive = ask_yes_no("Include subfolders", False)
    include_generated = ask_yes_no("Include previous output PDFs", False)
    files = discover_supported_files(folder, recursive, include_generated)
    if not files:
        print("No supported files found.")
        return None
    print(f"\nFiles in combine order ({len(files)}):")
    for i, p in enumerate(files, 1):
        try:
            pages = str(count_source_pages(p, session.password_cache, ask_password=False))
        except WorkbenchError:
            pages = "?"
        print(f"{i:>3}  {pages:>4}p  {rel_or_abs(p, folder)}")
    return files


# ---------- action handlers ----------

def act_scan(session: Session) -> None:
    _scan_and_confirm(session, _folder(session, "Folder to scan"))


def act_combine(session: Session) -> None:
    from .operations import combine_files
    folder = _folder(session, "Folder containing PDFs/images")
    files = _scan_and_confirm(session, folder)
    if not files or not ask_yes_no("Combine in this order", True):
        return
    opts = _image_opts()
    out = _out_pdf("Output PDF", folder / f"{folder.name}_combined.pdf")
    import shutil
    import tempfile
    td = Path(tempfile.mkdtemp(prefix="pdf_workbench_combine_"))
    try:
        prepend: List[Path] = []
        if ask_yes_no("Add a cover sheet at the front", False):
            from .cover import create_cover_sheet
            cover = td / "cover_sheet.pdf"
            create_cover_sheet(cover, **_cover_inputs(), overwrite=True)
            prepend.append(cover)
        if ask_yes_no("Add a table-of-contents page", False):
            from .cover import create_toc_pdf, toc_page_count
            from .pdfio import count_source_pages
            counts = [count_source_pages(f, session.password_cache, ask_password=True)
                      for f in files]
            cover_pages = sum(count_source_pages(f) for f in prepend)
            offset = toc_page_count(len(files)) + cover_pages
            entries, running = [], 0
            for f, count in zip(files, counts):
                entries.append((f.stem, offset + running + 1))
                running += count
            toc = td / "table_of_contents.pdf"
            create_toc_pdf(toc, entries)
            prepend.append(toc)
        output, audit = combine_files(prepend + files, out, opts,
                                      password_cache=session.password_cache)
    finally:
        shutil.rmtree(td, ignore_errors=True)
    _done(output, audit)


def act_merge(session: Session) -> None:
    from .operations import merge_files
    print("Enter files one per line, in order. Blank line to finish.")
    files: List[Path] = []
    while True:
        raw = input(f"  file {len(files) + 1}: ").strip()
        if raw.lower() == "q":
            raise Cancelled()
        if not raw:
            break
        path = Path(clean_path_text(raw)).expanduser()
        if not path.exists():
            print(f"  Not found: {path}")
            continue
        files.append(path)
    if len(files) < 1:
        print("Nothing to merge.")
        return
    out = _out_pdf("Output PDF", files[0].parent / "merged.pdf")
    output, audit = merge_files(files, out, opts=_image_opts(),
                                password_cache=session.password_cache)
    _done(output, audit)


def act_manifest(session: Session) -> None:
    from .manifest import DEFAULT_MANIFEST_NAME, create_manifest
    folder = _folder(session, "Folder containing PDFs/images")
    manifest = _out_csv("Manifest CSV to create", folder / DEFAULT_MANIFEST_NAME)
    out = create_manifest(folder, manifest, ask_yes_no("Include subfolders", False),
                          ask_yes_no("Include previous output PDFs", False),
                          overwrite=True)
    print(_c("32", f"Created manifest: {out}"))
    print("Open it in a spreadsheet: move rows to reorder, set include=no to drop")
    print("pages, set rotation to 90/180/270. Save as CSV, then use 'Build from manifest'.")
    if ask_yes_no("Open the manifest now", True):
        open_default(out)


def act_build(session: Session) -> None:
    from .manifest import DEFAULT_MANIFEST_NAME, build_from_manifest
    manifest = ask_path("Manifest CSV", session.last_folder / DEFAULT_MANIFEST_NAME,
                        must_exist=True)
    out = _out_pdf("Output PDF", manifest.parent / f"{manifest.stem}_built.pdf")
    sort_by_order = ask_yes_no("Sort by the 'order' column instead of row order", False)
    output, audit = build_from_manifest(manifest, out, _image_opts(), sort_by_order)
    _done(output, audit)


def act_extract(session: Session) -> None:
    from .operations import select_pages
    from .pdfio import count_pdf_pages
    pdf = _pdf(session)
    total = count_pdf_pages(pdf, session.password_cache, ask_password=True)
    spec = _pagespec(total, "New page order / pages to keep")
    out = _out_pdf("Output PDF", pdf.with_name(f"{pdf.stem}_reordered.pdf"))
    output, audit = select_pages(pdf, out, spec)
    _done(output, audit)


def act_delete(session: Session) -> None:
    from .operations import delete_pages
    from .pdfio import count_pdf_pages
    pdf = _pdf(session)
    total = count_pdf_pages(pdf, session.password_cache, ask_password=True)
    spec = _pagespec(total, "Pages to delete", default="")
    out = _out_pdf("Output PDF", pdf.with_name(f"{pdf.stem}_deleted_pages.pdf"))
    output, audit = delete_pages(pdf, out, spec)
    _done(output, audit)


def act_rotate(session: Session) -> None:
    from .operations import rotate_pages
    from .pdfio import count_pdf_pages
    pdf = _pdf(session)
    total = count_pdf_pages(pdf, session.password_cache, ask_password=True)
    spec = _pagespec(total, "Pages to rotate")
    degrees = ask_int("Rotate clockwise degrees (90/180/270)", 90)
    out = _out_pdf("Output PDF", pdf.with_name(f"{pdf.stem}_rotated.pdf"))
    output, audit = rotate_pages(pdf, out, spec, degrees)
    _done(output, audit)


def act_split(session: Session) -> None:
    from .operations import split_pdf, split_pdf_by_bookmarks, split_pdf_by_size
    from .pdfio import count_pdf_pages
    pdf = _pdf(session)
    total = count_pdf_pages(pdf, session.password_cache, ask_password=True)
    print(f"PDF has {total} pages.")
    print(_c("2", "pages = one PDF per page | every = fixed chunks | groups = custom"
              " ranges | bookmarks = at top-level bookmarks | size = parts under a"
              " size limit"))
    mode = ask_choice("Split by", ["pages", "every", "groups", "bookmarks", "size"],
                      "pages")
    folder = ask_path("Output folder", pdf.parent / f"{pdf.stem}_split")
    if mode == "bookmarks":
        outs = split_pdf_by_bookmarks(pdf, folder)
    elif mode == "size":
        outs = split_pdf_by_size(pdf, folder, ask_float("Max part size in MB", 10.0))
    else:
        groups = every = None
        if mode == "every":
            every = ask_int("Pages per part", 2, lo=1)
        elif mode == "groups":
            groups = ask("Groups, semicolon separated (e.g. 1-3;4-5;6-last)")
        outs = split_pdf(pdf, folder, groups, every)
    print(_c("32", f"Created {len(outs)} split PDF(s):"))
    for x in outs:
        print(f"  {x}")


def act_insert(session: Session) -> None:
    from .operations import insert_pdf
    from .pdfio import count_pdf_pages
    target = _pdf(session, "Target PDF (receives pages)")
    t_total = count_pdf_pages(target, session.password_cache, ask_password=True)
    source = ask_path("Source PDF (provides pages)", must_exist=True)
    s_total = count_pdf_pages(source, session.password_cache, ask_password=True)
    spec = _pagespec(s_total, "Source pages to insert")
    print(f"Target has {t_total} pages. Position 1 = front, {t_total + 1} = end.")
    at = ask_int("Insert before target page", t_total + 1, lo=1, hi=t_total + 1)
    out = _out_pdf("Output PDF", target.with_name(f"{target.stem}_inserted.pdf"))
    output, audit = insert_pdf(target, source, out, at, spec)
    _done(output, audit)


def act_interleave(session: Session) -> None:
    from .operations import interleave_pdfs
    print("Collate two PDFs page by page - e.g. scanned fronts + scanned backs.")
    first = _pdf(session, "First PDF (page 1, 3, 5, ...)")
    second = ask_path("Second PDF (page 2, 4, 6, ...)", must_exist=True)
    reverse = ask_yes_no("Is the second PDF in reverse order (backs scanned backwards)", False)
    out = _out_pdf("Output PDF", first.with_name(f"{first.stem}_interleaved.pdf"))
    output, audit = interleave_pdfs(first, second, out, reverse)
    _done(output, audit)


def act_nup(session: Session) -> None:
    from .operations import nup_pdf
    pdf = _pdf(session)
    per_sheet = ask_int("Pages per sheet (2/4/6/9/16)", 2)
    size = ask_choice("Sheet size", sorted(PAGE_SIZES), "letter")
    out = _out_pdf("Output PDF", pdf.with_name(f"{pdf.stem}_nup.pdf"))
    _done(nup_pdf(pdf, out, per_sheet, size))


def act_crop(session: Session) -> None:
    from .operations import crop_pdf
    from .pdfio import count_pdf_pages
    from .utils import parse_margins
    pdf = _pdf(session)
    total = count_pdf_pages(pdf, session.password_cache, ask_password=True)
    margins = parse_margins(ask("Margins to trim, inches (one value or top,right,bottom,left)", "0.5"))
    spec = _pagespec(total, "Pages to crop")
    out = _out_pdf("Output PDF", pdf.with_name(f"{pdf.stem}_cropped.pdf"))
    _done(crop_pdf(pdf, out, margins, spec))


def act_scale(session: Session) -> None:
    from .operations import scale_pdf
    pdf = _pdf(session)
    size = ask_choice("Target page size", sorted(PAGE_SIZES), "letter")
    out = _out_pdf("Output PDF", pdf.with_name(f"{pdf.stem}_scaled.pdf"))
    _done(scale_pdf(pdf, out, size))


def act_images_to_pdf(session: Session) -> None:
    from .imaging import images_to_pdfs
    src = ask_path("Image file or folder", session.last_folder, must_exist=True)
    if src.is_dir():
        session.last_folder = src
    out_folder = ask_path("Output folder",
                          (src / "converted_image_pdfs") if src.is_dir() else src.parent)
    recursive = src.is_dir() and ask_yes_no("Include subfolders", False)
    outs = images_to_pdfs(src, out_folder, _image_opts(), recursive)
    print(_c("32", f"Created {len(outs)} PDF(s):"))
    for x in outs:
        print(f"  {x}")


def act_pdf_to_images(session: Session) -> None:
    from .pdfio import count_pdf_pages
    from .render import pdf_to_images
    pdf = _pdf(session)
    total = count_pdf_pages(pdf, session.password_cache, ask_password=True)
    spec = _pagespec(total, "Pages to render")
    dpi = ask_float("DPI", 150.0)
    fmt = ask_choice("Format", ["png", "jpg"], "png")
    folder = ask_path("Output folder", pdf.parent / f"{pdf.stem}_images")
    outs = pdf_to_images(pdf, folder, dpi, fmt, spec)
    print(_c("32", f"Created {len(outs)} image(s):"))
    for x in outs:
        print(f"  {x}")


def act_text(session: Session) -> None:
    from .pdfio import count_pdf_pages
    from .textops import extract_text, write_text
    pdf = _pdf(session)
    total = count_pdf_pages(pdf, session.password_cache, ask_password=True)
    spec = _pagespec(total, "Pages to extract text from")
    pages = extract_text(pdf, spec)
    out = ask_path("Output .txt file", pdf.with_suffix(".txt"))
    from .utils import safe_path
    out = safe_path(out, ".txt", out.exists() and ask_yes_no("Output exists. Overwrite it", False))
    write_text(pages, out)
    chars = sum(len(t) for _n, t in pages)
    print(_c("32", f"Created: {out} ({chars} characters)"))
    if chars == 0:
        print("No text found - scanned pages need OCR software, which this tool does not do.")


def act_extract_images(session: Session) -> None:
    from .operations import extract_images
    from .pdfio import count_pdf_pages
    pdf = _pdf(session)
    total = count_pdf_pages(pdf, session.password_cache, ask_password=True)
    spec = _pagespec(total, "Pages to pull images from")
    folder = ask_path("Output folder", pdf.parent / f"{pdf.stem}_extracted_images")
    outs = extract_images(pdf, folder, spec)
    print(_c("32", f"Extracted {len(outs)} image(s) to {folder}"))


def act_watermark(session: Session) -> None:
    from .pdfio import count_pdf_pages
    from .stamp import watermark_pdf
    pdf = _pdf(session)
    total = count_pdf_pages(pdf, session.password_cache, ask_password=True)
    text = ask("Watermark text", "DRAFT")
    spec = _pagespec(total, "Pages to watermark")
    opacity = ask_float("Opacity 0-1", 0.15)
    angle = ask_float("Angle in degrees", 45.0)
    out = _out_pdf("Output PDF", pdf.with_name(f"{pdf.stem}_watermarked.pdf"))
    _done(watermark_pdf(pdf, out, text, spec, opacity, angle))


def act_pagenum(session: Session) -> None:
    from .pdfio import count_pdf_pages
    from .stamp import number_pages
    pdf = _pdf(session)
    total = count_pdf_pages(pdf, session.password_cache, ask_password=True)
    print("Template placeholders: {n} = number, {total} = page count, {bates} = Bates stamp.")
    template = ask("Template", "Page {n} of {total}")
    position = ask_choice("Position",
                          ["bottom-left", "bottom-center", "bottom-right",
                           "top-left", "top-center", "top-right"], "bottom-center")
    start = ask_int("First number", 1)
    spec = _pagespec(total, "Pages to number")
    kwargs = {}
    if "{bates}" in template:
        kwargs["bates_prefix"] = ask("Bates prefix", "")
        kwargs["bates_start"] = ask_int("Bates start", 1)
        kwargs["bates_width"] = ask_int("Bates digits", 6)
    out = _out_pdf("Output PDF", pdf.with_name(f"{pdf.stem}_numbered.pdf"))
    _done(number_pages(pdf, out, template, position, spec, start, **kwargs))


def act_stamp(session: Session) -> None:
    from .pdfio import count_pdf_pages
    from .stamp import stamp_image_pdf
    pdf = _pdf(session)
    total = count_pdf_pages(pdf, session.password_cache, ask_password=True)
    image = ask_path("Stamp image (logo/signature)", must_exist=True)
    position = ask_choice("Position",
                          ["bottom-left", "bottom-center", "bottom-right", "middle-center",
                           "top-left", "top-center", "top-right"], "bottom-right")
    width = ask_float("Stamp width in inches", 1.5)
    spec = _pagespec(total, "Pages to stamp")
    out = _out_pdf("Output PDF", pdf.with_name(f"{pdf.stem}_stamped.pdf"))
    _done(stamp_image_pdf(pdf, out, image, position, width, spec=spec))


def _cover_inputs() -> dict:
    title = ask("Cover title", "Document Cover Sheet")
    print("Add labeled lines (e.g. 'Vendor: Acme'). Blank label to finish.")
    fields: List[Tuple[str, str]] = []
    while True:
        label = input(f"  label {len(fields) + 1}: ").strip()
        if label.lower() == "q":
            raise Cancelled()
        if not label:
            break
        value = input(f"  {label}: ").strip()
        fields.append((label, value))
    return {"title": title, "fields": fields}


def act_cover(session: Session) -> None:
    from .cover import create_cover_sheet
    out = _out_pdf("Cover sheet output PDF", session.last_folder / "cover_sheet.pdf")
    _done(create_cover_sheet(out, **_cover_inputs(), overwrite=True))


def act_encrypt(session: Session) -> None:
    import getpass

    from .security import encrypt_pdf
    pdf = _pdf(session)
    pw = getpass.getpass("New password to set: ")
    if not pw:
        print("No password entered - nothing done.")
        return
    confirm = getpass.getpass("Repeat password: ")
    if pw != confirm:
        print("Passwords do not match - nothing done.")
        return
    allow = None
    if not ask_yes_no("Allow readers to print/copy/modify (full permissions)", True):
        raw = ask("Allowed actions, comma separated (print,copy,modify,annotate,forms)", "print")
        allow = [a.strip() for a in raw.split(",") if a.strip()]
    out = _out_pdf("Output PDF", pdf.with_name(f"{pdf.stem}_encrypted.pdf"))
    _done(encrypt_pdf(pdf, out, pw, allow=allow))


def act_decrypt(session: Session) -> None:
    from .security import decrypt_pdf
    pdf = _pdf(session)
    out = _out_pdf("Output PDF", pdf.with_name(f"{pdf.stem}_decrypted.pdf"))
    _done(decrypt_pdf(pdf, out))


def act_meta(session: Session) -> None:
    from .docinfo import METADATA_KEYS, format_info, pdf_info, set_metadata
    pdf = _pdf(session)
    print(format_info(pdf_info(pdf)))
    if not ask_yes_no("\nEdit metadata", False):
        return
    updates = {}
    for key in METADATA_KEYS:
        value = input(f"  {key} (blank = leave as is): ").strip()
        if value.lower() == "q":
            raise Cancelled()
        if value:
            updates[key] = value
    if not updates:
        print("No changes.")
        return
    out = _out_pdf("Output PDF", pdf.with_name(f"{pdf.stem}_with_meta.pdf"))
    _done(set_metadata(pdf, out, updates))


def act_info(session: Session) -> None:
    from .docinfo import format_info, pdf_info
    print(format_info(pdf_info(_pdf(session))))


def act_bookmarks(session: Session) -> None:
    from .bookmarks import add_bookmarks, list_bookmarks, read_bookmarks_csv
    pdf = _pdf(session)
    entries = list_bookmarks(pdf)
    if entries:
        print(f"{len(entries)} bookmark(s):")
        for level, title, page in entries:
            print(f"{'  ' * level}{title}  ->  p.{page if page else '?'}")
    else:
        print("No bookmarks.")
    if ask_yes_no("\nAdd bookmarks from a CSV (columns: title,page,level)", False):
        csv_path = ask_path("Bookmark CSV", must_exist=True)
        out = _out_pdf("Output PDF", pdf.with_name(f"{pdf.stem}_bookmarked.pdf"))
        _done(add_bookmarks(pdf, out, read_bookmarks_csv(csv_path)))


def act_attachments(session: Session) -> None:
    from .attachments import add_attachments, extract_attachments, list_attachments
    from .utils import human_size
    pdf = _pdf(session)
    items = list_attachments(pdf)
    if items:
        print(f"{len(items)} attachment(s):")
        for name, size in items:
            print(f"  {name}  ({human_size(size)})")
    else:
        print("No attachments.")
    action = ask_choice("Action", ["extract", "add", "done"], "done")
    if action == "extract":
        if not items:
            print("Nothing to extract.")
            return
        folder = ask_path("Extract to folder", pdf.parent / f"{pdf.stem}_attachments")
        outs = extract_attachments(pdf, folder)
        print(_c("32", f"Extracted {len(outs)} file(s) to {folder}"))
    elif action == "add":
        files = []
        print("Files to embed, one per line. Blank line to finish.")
        while True:
            raw = input(f"  file {len(files) + 1}: ").strip()
            if raw.lower() == "q":
                raise Cancelled()
            if not raw:
                break
            path = Path(clean_path_text(raw)).expanduser()
            if not path.exists():
                print(f"  Not found: {path}")
                continue
            files.append(path)
        if not files:
            return
        out = _out_pdf("Output PDF", pdf.with_name(f"{pdf.stem}_attached.pdf"))
        _done(add_attachments(pdf, out, files))


def act_forms(session: Session) -> None:
    from .forms import fill_form, list_form_fields
    pdf = _pdf(session)
    fields = list_form_fields(pdf)
    if not fields:
        print("This PDF has no form fields.")
        return
    print(f"{len(fields)} form field(s):")
    for name, info in fields.items():
        line = f"  {name}  [{info['type']}]"
        if info.get("value"):
            line += f" = {info['value']}"
        if info.get("states"):
            line += f"  options: {', '.join(info['states'])}"
        print(line)
    if not ask_yes_no("\nFill fields now", False):
        return
    values = {}
    for name in fields:
        value = input(f"  {name} (blank = skip): ").strip()
        if value.lower() == "q":
            raise Cancelled()
        if value:
            values[name] = value
    if not values:
        print("No values entered.")
        return
    flatten = ask_yes_no("Flatten (make fields permanent, no longer editable)", False)
    suffix = "_flattened" if flatten else "_filled"
    out = _out_pdf("Output PDF", pdf.with_name(f"{pdf.stem}{suffix}.pdf"))
    _done(fill_form(pdf, out, values, flatten))


def act_optimize(session: Session) -> None:
    from .operations import optimize_pdf
    from .utils import human_size
    pdf = _pdf(session)
    quality = None
    if ask_yes_no("Also recompress embedded images (smaller file, slight quality loss)", False):
        quality = ask_int("JPEG quality 1-95", 75, lo=1, hi=95)
    out = _out_pdf("Output PDF", pdf.with_name(f"{pdf.stem}_optimized.pdf"))
    before = pdf.stat().st_size
    output = optimize_pdf(pdf, out, quality)
    after = output.stat().st_size
    print(f"Size: {human_size(before)} -> {human_size(after)}")
    _done(output)


def act_ocr(session: Session) -> None:
    from .ocr import ocr_pdf, ocrmypdf_available
    if not ocrmypdf_available():
        from .ocr import INSTALL_HINT
        print(INSTALL_HINT)
        return
    pdf = _pdf(session)
    language = ask("OCR language code(s) (e.g. eng, deu, eng+fra)", "eng")
    force = ask_yes_no("Re-OCR pages that already contain text", False)
    out = _out_pdf("Output PDF", pdf.with_name(f"{pdf.stem}_searchable.pdf"))
    print("Running OCR (this can take a while)...")
    _done(ocr_pdf(pdf, out, language, force))


def act_compare(session: Session) -> None:
    from .compare import compare_pdfs, format_compare, render_visual_diffs
    first = _pdf(session, "First PDF")
    second = ask_path("Second PDF", must_exist=True)
    result = compare_pdfs(first, second)
    print(format_compare(result, show_diffs=ask_yes_no("Show text diffs", False))
          if not result["identical"] else format_compare(result))
    if not result["identical"] and ask_yes_no(
            "Write visual difference images (needs pypdfium2)", False):
        folder = ask_path("Output folder",
                          first.parent / f"{first.stem}_vs_{second.stem}_diff")
        outs = render_visual_diffs(first, second, folder,
                                   result["differing_pages"][:50])
        print(_c("32", f"Created {len(outs)} diff image(s) in {folder}"))


def act_repair(session: Session) -> None:
    from .operations import repair_pdf
    pdf = _pdf(session, "Damaged PDF")
    out = _out_pdf("Output PDF", pdf.with_name(f"{pdf.stem}_repaired.pdf"))
    output, recovered, skipped = repair_pdf(pdf, out)
    print(_c("32", f"Recovered {recovered} page(s)."))
    if skipped:
        print(f"Could not recover page(s): {', '.join(map(str, skipped))}")
    _done(output)


def act_remove_blanks(session: Session) -> None:
    from .operations import delete_pages
    from .pdfio import count_pdf_pages
    from .render import find_blank_pages
    pdf = _pdf(session)
    blanks = find_blank_pages(pdf)
    if not blanks:
        print("No blank pages found.")
        return
    total = count_pdf_pages(pdf, session.password_cache, ask_password=True)
    print(f"Blank page(s): {', '.join(map(str, blanks))} (of {total})")
    if len(blanks) >= total:
        print("Every page looks blank - refusing to delete them all.")
        return
    if not ask_yes_no("Remove them", True):
        return
    out = _out_pdf("Output PDF", pdf.with_name(f"{pdf.stem}_no_blanks.pdf"))
    output, audit = delete_pages(pdf, out, ",".join(map(str, blanks)))
    _done(output, audit)


def act_deps(session: Session) -> None:
    print(deps.status_text())
    missing = deps.missing_required()
    if ask_yes_no("Install/repair requirements now", bool(missing)):
        upgrade = ask_yes_no("Upgrade all packages too", False)
        optional = ask_yes_no("Include optional render package (pdf-to-images)", False)
        deps.install(missing_only=not upgrade, upgrade=upgrade, include_optional=optional)


def act_open(session: Session) -> None:
    open_default(ask_path("File to open", must_exist=True))


def act_reference(session: Session) -> None:
    from .cli import build_parser
    build_parser().print_help()
    print("\nEach command has its own help, e.g.:  pdf-workbench watermark --help")


# ---------- menu table ----------

@dataclass
class Item:
    number: int
    label: str
    keywords: Tuple[str, ...]
    handler: Callable[[Session], None]
    needs_deps: bool = True


MENU_GROUPS: List[Tuple[str, List[Item]]] = [
    ("Build & combine", [
        Item(1, "Scan folder (preview order)", ("scan",), act_scan),
        Item(2, "Combine a folder", ("combine",), act_combine),
        Item(3, "Merge specific files", ("merge",), act_merge),
        Item(4, "Create manifest CSV", ("manifest",), act_manifest),
        Item(5, "Build PDF from manifest", ("build",), act_build),
    ]),
    ("Edit pages", [
        Item(6, "Extract / reorder pages", ("extract", "reorder"), act_extract),
        Item(7, "Delete pages", ("delete",), act_delete),
        Item(8, "Rotate pages", ("rotate",), act_rotate),
        Item(9, "Split into parts", ("split",), act_split),
        Item(10, "Insert PDF into PDF", ("insert",), act_insert),
        Item(11, "Interleave fronts/backs", ("interleave", "collate"), act_interleave),
        Item(12, "N-up (multiple per sheet)", ("nup", "n-up"), act_nup),
        Item(13, "Crop margins", ("crop",), act_crop),
        Item(14, "Scale pages to a size", ("scale", "resize"), act_scale),
    ]),
    ("Convert & extract", [
        Item(15, "Images -> PDFs", ("images", "img2pdf"), act_images_to_pdf),
        Item(16, "PDF -> images", ("render", "pdf2img"), act_pdf_to_images),
        Item(17, "Extract text", ("text",), act_text),
        Item(18, "Extract embedded images", ("extract-images",), act_extract_images),
        Item(19, "OCR (make searchable)", ("ocr", "searchable"), act_ocr),
    ]),
    ("Stamp & decorate", [
        Item(20, "Text watermark", ("watermark",), act_watermark),
        Item(21, "Page numbers / Bates", ("pagenum", "numbers", "bates"), act_pagenum),
        Item(22, "Image stamp (logo)", ("stamp", "logo"), act_stamp),
        Item(23, "Cover sheet", ("cover",), act_cover),
    ]),
    ("Secure & inspect", [
        Item(24, "Encrypt (set password)", ("encrypt", "protect"), act_encrypt),
        Item(25, "Decrypt (remove password)", ("decrypt", "unlock"), act_decrypt),
        Item(26, "View / edit metadata", ("meta", "metadata"), act_meta),
        Item(27, "Document info", ("info",), act_info),
        Item(28, "Bookmarks", ("bookmarks", "outline"), act_bookmarks),
        Item(29, "Attachments", ("attachments",), act_attachments),
        Item(30, "Form fields (list / fill)", ("forms", "form"), act_forms),
        Item(31, "Compare two PDFs", ("compare", "diff"), act_compare),
    ]),
    ("Maintain", [
        Item(32, "Optimize / compress", ("optimize", "compress"), act_optimize),
        Item(33, "Repair a damaged PDF", ("repair",), act_repair),
        Item(34, "Remove blank pages", ("blanks", "remove-blanks"), act_remove_blanks),
        Item(35, "Check / install requirements", ("deps", "requirements"), act_deps, False),
        Item(36, "Open a file", ("open",), act_open, False),
        Item(37, "CLI quick reference", ("cli", "help", "reference"), act_reference, False),
    ]),
]

ALL_ITEMS: Dict[str, Item] = {}
for _group, _items in MENU_GROUPS:
    for _item in _items:
        ALL_ITEMS[str(_item.number)] = _item
        for _kw in _item.keywords:
            ALL_ITEMS[_kw] = _item


def print_menu() -> None:
    ready = not deps.missing_required()
    status = _c("32", "ready") if ready else _c("31", "missing requirements - run option 35")
    print()
    print(_c("1", f"{TOOL_NAME} {__version__}") + f"  [{status}]")
    for group, items in MENU_GROUPS:
        print(_c("36;1", f"\n {group}"))
        for left, right in zip(items[0::2], items[1::2] + [None] * (len(items) % 2)):
            cell = f"  {left.number:>3}) {left.label}"
            if right:
                cell = f"{cell:<38}{right.number:>3}) {right.label}"
            print(cell)
    print(_c("2", "\n Type a number or a word (e.g. 'watermark'). 'q' quits; "
              "'q' inside any prompt cancels it."))


def _enable_path_completion() -> None:
    """Tab-completes filesystem paths at menu prompts where available."""
    try:
        import glob
        import readline

        def complete(text, state):
            expanded = os.path.expanduser(text)
            matches = sorted(glob.glob(expanded + "*"))
            matches = [m + os.sep if os.path.isdir(m) else m for m in matches]
            return matches[state] if state < len(matches) else None

        readline.set_completer_delims(" \t\n")
        readline.set_completer(complete)
        readline.parse_and_bind("tab: complete")
    except Exception:
        pass


def run() -> None:
    _enable_path_completion()
    session = Session()
    while True:
        print_menu()
        try:
            choice = input("\nChoose an action: ").strip().lower()
        except EOFError:
            print("Done.")
            return
        if choice in {"q", "0", "quit", "exit"}:
            print("Done.")
            return
        if not choice:
            continue
        item = ALL_ITEMS.get(choice)
        if item is None:
            matches = {i.number: i for k, i in ALL_ITEMS.items()
                       if not k.isdigit() and k.startswith(choice)}
            if len(matches) == 1:
                item = next(iter(matches.values()))
            elif matches:
                print("Did you mean: " + ", ".join(
                    f"{i.keywords[0]} ({i.number})" for i in matches.values()) + "?")
                continue
            else:
                print("Unknown option. Type a number from the menu or a keyword.")
                continue
        try:
            if item.needs_deps:
                deps.ensure_required()
            item.handler(session)
        except Cancelled:
            print("(cancelled)")
        except WorkbenchError as exc:
            print(_c("31", f"\nProblem: {exc}"))
        except KeyboardInterrupt:
            print("\n(cancelled)")
        except EOFError:
            print("Done.")
            return
        except Exception as exc:  # keep the menu alive on unexpected errors
            print(_c("31", f"\nUnexpected error: {exc}"))
