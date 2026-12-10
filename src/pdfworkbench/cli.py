"""Command-line interface: one subcommand per operation.

Run with no arguments (or ``menu``) for the interactive menu.
Feature modules are imported lazily inside handlers so that ``deps``
and ``menu`` keep working even when requirements are missing.
"""
from __future__ import annotations

import argparse
import getpass
import json
import sys
from pathlib import Path
from typing import Optional, Sequence

from . import TOOL_NAME, __version__, deps
from .config import load_config
from .errors import WorkbenchError
from .utils import (
    PAGE_SIZES,
    numbered_output_paths,
    parse_kv_pairs,
    parse_margins,
    safe_path,
    safe_pdf,
)

PROG = "pdf-workbench"


# ---------- shared option groups ----------

def _add_output(p, what="PDF"):
    p.add_argument("-o", "--output", metavar="PATH", help=f"Output {what} path.")
    p.add_argument("--overwrite", action="store_true",
                   help="Overwrite the output instead of auto-numbering _2, _3, ...")
    p.add_argument("--open-output", action="store_true",
                   help="Open the result with the default app when done.")


def _add_password(p):
    p.add_argument("--password", metavar="PW",
                   help="Password for encrypted input PDFs (otherwise prompted).")


def _add_pages(p, required=False, default=None, help_text="Page spec, e.g. 'all', '1-3,7,last', 'last-1', 'odd', 'all,!2'."):
    p.add_argument("-p", "--pages", metavar="SPEC", required=required,
                   default=default, help=help_text)


def _add_image_opts(p):
    cfg = load_config()
    p.add_argument("--page-size", choices=sorted(PAGE_SIZES) + ["auto"],
                   default=cfg["page_size"],
                   help="Page size for image pages ('auto' sizes pages to the image).")
    p.add_argument("--margin-in", type=float, default=cfg["margin_in"],
                   help=f"Margin around images, in inches (default {cfg['margin_in']}).")
    p.add_argument("--no-auto-orient", action="store_true",
                   default=not cfg["auto_orient"],
                   help="Never flip image pages to landscape.")
    p.add_argument("--dpi", type=float, default=cfg["dpi"],
                   help=f"DPI used when --page-size auto (default {cfg['dpi']:g}).")


def _add_audit(p):
    p.add_argument("--no-audit", action="store_true",
                   help="Skip writing the *_audit.csv provenance log.")


def _image_options(args):
    from .imaging import ImageOptions
    return ImageOptions(args.page_size, args.margin_in * 72,
                        not args.no_auto_orient, args.dpi)


def _out_pdf(args, default: Path) -> Path:
    out = Path(args.output).expanduser() if getattr(args, "output", None) else default
    return safe_pdf(out, args.overwrite)


def _finish(output: Path, audit: Optional[Path] = None, open_output: bool = False) -> int:
    print(f"Created: {output}")
    if audit:
        print(f"Audit log: {audit}")
    if open_output:
        from .utils import open_default
        open_default(output)
    return 0


def _print_list(paths) -> int:
    for p in paths:
        print(f"  {p}")
    return 0


# ---------- shared per-operation options (single commands + batch) ----------

def _opts_watermark(p):
    p.add_argument("--text", required=True, help="Watermark text, e.g. DRAFT. "
                   "Placeholders: {date}, {time}, {file}.")
    p.add_argument("--opacity", type=float, default=0.15)
    p.add_argument("--angle", type=float, default=45.0)
    p.add_argument("--font-size", type=float, help="Fixed size (default: auto-fit).")
    p.add_argument("--under", action="store_true",
                   help="Place the watermark underneath page content.")
    _add_pages(p, default="all")


def _opts_pagenum(p):
    p.add_argument("--template", default="Page {n} of {total}",
                   help="Text template with {n}, {total}, {bates}, {date}, {time}, "
                        "{file} (default 'Page {n} of {total}').")
    p.add_argument("--position", default="bottom-center",
                   help="top/middle/bottom - left/center/right (default bottom-center).")
    p.add_argument("--start", type=int, default=1, help="First {n} value.")
    p.add_argument("--font-size", type=float, default=9.0)
    p.add_argument("--margin-in", type=float, default=0.5,
                   help="Distance from the page edge in inches.")
    p.add_argument("--bates-prefix", default="", help="Prefix for {bates}.")
    p.add_argument("--bates-start", type=int, default=1)
    p.add_argument("--bates-width", type=int, default=6,
                   help="Zero-padded digits for {bates}.")
    _add_pages(p, default="all")


def _opts_stamp(p):
    p.add_argument("--image", required=True, help="Image file to stamp.")
    p.add_argument("--position", default="bottom-right",
                   help="top/middle/bottom - left/center/right (default bottom-right).")
    p.add_argument("--width-in", type=float, default=1.5, help="Stamp width in inches.")
    p.add_argument("--opacity", type=float, default=1.0)
    _add_pages(p, default="all")


def _opts_encrypt(p):
    p.add_argument("--set-password", required=True, nargs="?", const="", metavar="PW",
                   help="Password required to open the PDF; omit PW to prompt without exposing it in process arguments.")
    p.add_argument("--owner-password", metavar="PW",
                   help="Separate permissions password (default: same as --set-password).")
    p.add_argument("--allow", metavar="LIST",
                   help="Comma list of allowed actions: print,copy,modify,annotate,forms. "
                        "Default allows everything.")
    p.add_argument("--algorithm", default="AES-256",
                   choices=["RC4-40", "RC4-128", "AES-128", "AES-256-R5", "AES-256"])


def _opts_rotate(p, pages_required=True):
    _add_pages(p, required=pages_required, default=None if pages_required else "all")
    p.add_argument("-d", "--degrees", type=int, choices=[90, 180, 270], required=True)


def _opts_crop(p):
    p.add_argument("--margins", required=True, metavar="INCHES",
                   help="One value for all sides, or 'top,right,bottom,left'.")
    _add_pages(p, default="all")


def _opts_scale(p):
    p.add_argument("--size", choices=sorted(PAGE_SIZES), default="letter")
    _add_pages(p, default="all")


def _opts_optimize(p):
    p.add_argument("--image-quality", type=int, metavar="1-95",
                   help="Also recompress embedded images as JPEG at this quality (lossy).")


# ---------- batch runners: (pdf, out, args) -> output path ----------

def _run_watermark(pdf, out, args):
    from .stamp import watermark_pdf
    return watermark_pdf(pdf, out, args.text, args.pages, args.opacity, args.angle,
                         font_size=args.font_size, over=not args.under,
                         password=args.password)


def _run_pagenum(pdf, out, args):
    from .stamp import number_pages
    return number_pages(pdf, out, args.template, args.position, args.pages,
                        args.start, font_size=args.font_size,
                        margin_pts=args.margin_in * 72,
                        bates_prefix=args.bates_prefix, bates_start=args.bates_start,
                        bates_width=args.bates_width, password=args.password)


def _run_stamp(pdf, out, args):
    from .stamp import stamp_image_pdf
    return stamp_image_pdf(pdf, out, Path(args.image).expanduser(), args.position,
                           args.width_in, opacity=args.opacity, spec=args.pages,
                           password=args.password)


def _run_encrypt(pdf, out, args):
    from .security import encrypt_pdf
    allow = [a for a in (args.allow or "").split(",") if a.strip()] if args.allow else None
    return encrypt_pdf(pdf, out, _new_password(args), args.owner_password, allow,
                       args.algorithm, password=args.password)


def _new_password(args) -> str:
    if args.set_password:
        return args.set_password
    cached = getattr(args, "_prompted_set_password", None)
    if cached:
        return cached
    password = getpass.getpass("New password: ")
    if not password:
        raise WorkbenchError("A non-empty password is required to encrypt.")
    if password != getpass.getpass("Repeat password: "):
        raise WorkbenchError("Passwords do not match.")
    args._prompted_set_password = password
    return password


def _run_decrypt(pdf, out, args):
    from .security import decrypt_pdf
    return decrypt_pdf(pdf, out, password=args.password)


def _run_optimize(pdf, out, args):
    from .operations import optimize_pdf
    return optimize_pdf(pdf, out, args.image_quality, password=args.password)


def _run_rotate(pdf, out, args):
    from .operations import rotate_pages
    return rotate_pages(pdf, out, args.pages, args.degrees, audit=False,
                        password=args.password)[0]


def _run_scale(pdf, out, args):
    from .operations import scale_pdf
    return scale_pdf(pdf, out, args.size, args.pages, args.password)


def _run_crop(pdf, out, args):
    from .operations import crop_pdf
    return crop_pdf(pdf, out, parse_margins(args.margins), args.pages, args.password)


# operation -> (option adder, runner, output suffix)
BATCH_OPS = {
    "watermark": (_opts_watermark, _run_watermark, "_watermarked"),
    "pagenum": (_opts_pagenum, _run_pagenum, "_numbered"),
    "stamp": (_opts_stamp, _run_stamp, "_stamped"),
    "encrypt": (_opts_encrypt, _run_encrypt, "_encrypted"),
    "decrypt": (lambda p: None, _run_decrypt, "_decrypted"),
    "optimize": (_opts_optimize, _run_optimize, "_optimized"),
    "rotate": (lambda p: _opts_rotate(p, pages_required=False), _run_rotate, "_rotated"),
    "scale": (_opts_scale, _run_scale, "_scaled"),
    "crop": (_opts_crop, _run_crop, "_cropped"),
}


# ---------- handlers ----------

def cmd_menu(args) -> int:
    from . import menu
    menu.run()
    return 0


def cmd_deps(args) -> int:
    if args.install or args.upgrade:
        deps.install(missing_only=not args.upgrade, upgrade=args.upgrade,
                     user_install=not args.no_user_install,
                     include_optional=args.include_optional)
        return 0
    print(deps.status_text())
    return 1 if deps.missing_required() else 0


def cmd_scan(args) -> int:
    deps.ensure_required()
    from .pdfio import count_source_pages
    from .utils import discover_supported_files, rel_or_abs
    folder = Path(args.folder).expanduser().resolve()
    files = discover_supported_files(folder, args.recursive, args.include_generated)
    if not files:
        print("No supported files found.")
        return 1
    pw_cache = {}
    print(f"\nFiles in combine order ({len(files)}):")
    print(f"{'#':>3}  {'pages':>5}  {'type':<5}  file")
    print("-" * 72)
    for i, p in enumerate(files, 1):
        try:
            pages = str(count_source_pages(p, pw_cache, ask_password=False))
        except WorkbenchError:
            pages = "?"
        print(f"{i:>3}  {pages:>5}  {p.suffix.lower().lstrip('.'):<5}  {rel_or_abs(p, folder)}")
    return 0


def _cover_fields(args):
    fields = [tuple(pair.split("=", 1)) for pair in (args.field or []) if "=" in pair]
    bad = [pair for pair in (args.field or []) if "=" not in pair]
    if bad:
        raise WorkbenchError("Cover fields need LABEL=VALUE form: " + ", ".join(bad))
    return fields


def _maybe_cover(args, files):
    """Prepend a generated cover sheet when --add-cover is set."""
    if not getattr(args, "add_cover", False):
        return files, None
    import tempfile

    from .cover import create_cover_sheet
    td = tempfile.mkdtemp(prefix="pdf_workbench_cover_")
    cover = Path(td) / "cover_sheet.pdf"
    create_cover_sheet(cover, title=args.title or "Document Cover Sheet",
                       fields=_cover_fields(args), overwrite=True)
    return [cover] + list(files), Path(td)


def _maybe_toc(args, files, tempdir, pw_cache):
    """Build a table-of-contents PDF for --toc and prepend it.

    Page numbers must reference the final document, so the TOC's own page
    count (and the cover sheet's, if any) is computed before rendering."""
    if not getattr(args, "toc", False):
        return files, tempdir
    import tempfile

    from .cover import create_toc_pdf, toc_page_count
    from .pdfio import count_source_pages
    # _maybe_cover prepends exactly one cover when it returns a tempdir.
    prepended = files[:1] if tempdir is not None else []
    content = files[len(prepended):]
    counts = [count_source_pages(f, pw_cache, ask_password=True) for f in content]
    prepend_pages = sum(count_source_pages(f) for f in prepended)
    offset = toc_page_count(len(content)) + prepend_pages
    entries, running = [], 0
    for f, count in zip(content, counts):
        entries.append((f.stem, offset + running + 1))
        running += count
    if tempdir is None:
        tempdir = Path(tempfile.mkdtemp(prefix="pdf_workbench_toc_"))
    toc_pdf = Path(tempdir) / "table_of_contents.pdf"
    create_toc_pdf(toc_pdf, entries)
    return prepended + [toc_pdf] + content, tempdir


def cmd_combine(args) -> int:
    deps.ensure_required()
    import shutil

    from .operations import combine_files
    from .utils import discover_supported_files
    folder = Path(args.folder).expanduser().resolve()
    files = discover_supported_files(folder, args.recursive, args.include_generated)
    if not files:
        raise WorkbenchError(f"No supported files found in {folder}")
    out = _out_pdf(args, folder / f"{folder.name}_combined.pdf")
    files, tempdir = _maybe_cover(args, files)
    pw_cache = {}  # Shared by TOC counting and assembly, only for this job.
    try:
        files, tempdir = _maybe_toc(args, files, tempdir, pw_cache)
        output, audit = combine_files(files, out, _image_options(args),
                                      bookmarks=not args.no_bookmarks,
                                      audit=not args.no_audit, password_cache=pw_cache)
    finally:
        if tempdir:
            shutil.rmtree(tempdir, ignore_errors=True)
    return _finish(output, audit, args.open_output)


def cmd_merge(args) -> int:
    deps.ensure_required()
    import shutil

    from .operations import merge_files
    files = [Path(f).expanduser() for f in args.files]
    out = _out_pdf(args, files[0].parent / "merged.pdf")
    files, tempdir = _maybe_cover(args, files)
    try:
        output, audit = merge_files(files, out, opts=_image_options(args),
                                    bookmarks=not args.no_bookmarks,
                                    audit=not args.no_audit)
    finally:
        if tempdir:
            shutil.rmtree(tempdir, ignore_errors=True)
    return _finish(output, audit, args.open_output)


def cmd_manifest(args) -> int:
    deps.ensure_required()
    from .manifest import DEFAULT_MANIFEST_NAME, create_manifest
    folder = Path(args.folder).expanduser().resolve()
    out = Path(args.output).expanduser() if args.output else folder / DEFAULT_MANIFEST_NAME
    manifest = create_manifest(folder, out, args.recursive,
                               args.include_generated, args.overwrite)
    print(f"Created manifest: {manifest}")
    print("Open it in a spreadsheet: reorder rows, set include=no to drop pages,")
    print("set rotation to 90/180/270, save as CSV, then run:")
    print(f"    {PROG} build \"{manifest}\"")
    if args.open_output:
        from .utils import open_default
        open_default(manifest)
    return 0


def cmd_build(args) -> int:
    deps.ensure_required()
    from .manifest import build_from_manifest
    manifest = Path(args.manifest).expanduser().resolve()
    out = _out_pdf(args, manifest.parent / f"{manifest.stem}_built.pdf")
    output, audit = build_from_manifest(manifest, out, _image_options(args),
                                        args.sort_by_order, audit=not args.no_audit)
    return _finish(output, audit, args.open_output)


def cmd_extract(args) -> int:
    deps.ensure_required()
    from .operations import select_pages
    pdf = Path(args.pdf).expanduser().resolve()
    out = _out_pdf(args, pdf.with_name(f"{pdf.stem}_reordered.pdf"))
    output, audit = select_pages(pdf, out, args.pages, audit=not args.no_audit,
                                 password=args.password)
    return _finish(output, audit, args.open_output)


def cmd_delete(args) -> int:
    deps.ensure_required()
    from .operations import delete_pages
    pdf = Path(args.pdf).expanduser().resolve()
    out = _out_pdf(args, pdf.with_name(f"{pdf.stem}_deleted_pages.pdf"))
    output, audit = delete_pages(pdf, out, args.pages, audit=not args.no_audit,
                                 password=args.password)
    return _finish(output, audit, args.open_output)


def cmd_rotate(args) -> int:
    deps.ensure_required()
    from .operations import rotate_pages
    pdf = Path(args.pdf).expanduser().resolve()
    out = _out_pdf(args, pdf.with_name(f"{pdf.stem}_rotated.pdf"))
    output, audit = rotate_pages(pdf, out, args.pages, args.degrees,
                                 audit=not args.no_audit, password=args.password)
    return _finish(output, audit, args.open_output)


def cmd_split(args) -> int:
    deps.ensure_required()
    from .operations import split_pdf, split_pdf_by_bookmarks, split_pdf_by_size
    pdf = Path(args.pdf).expanduser().resolve()
    folder = Path(args.output_folder).expanduser() if args.output_folder \
        else pdf.parent / f"{pdf.stem}_split"
    chosen = [args.groups is not None, args.every is not None, args.by_bookmarks,
              args.max_mb is not None]
    if sum(chosen) > 1:
        raise WorkbenchError(
            "Choose only one of --groups, --every, --by-bookmarks, --max-mb.")
    if args.by_bookmarks:
        outs = split_pdf_by_bookmarks(pdf, folder, args.overwrite, args.password)
    elif args.max_mb is not None:
        outs = split_pdf_by_size(pdf, folder, args.max_mb, args.overwrite, args.password)
    else:
        outs = split_pdf(pdf, folder, args.groups, args.every, args.overwrite,
                         args.password)
    print(f"Created {len(outs)} split PDF(s):")
    return _print_list(outs)


def _check_batch_overwrite(jobs):
    """Protect all selected PDFs and all generated outputs before running any job."""
    def keys(path):
        # resolve also follows links to not-yet-created destinations. Existing
        # identity additionally covers hard links and filesystem-specific aliases.
        resolved = path.resolve()
        try:
            existing = resolved.stat()
        except (FileNotFoundError, NotADirectoryError):
            return (resolved,)
        return (resolved, (existing.st_dev, existing.st_ino))

    sources = {key: pdf for pdf, _ in jobs for key in keys(pdf)}
    outputs = {}
    absent = set()
    for pdf, dest in jobs:
        dest_keys = keys(dest)
        if len(dest_keys) == 1:
            absent.add(dest)
        for key in dest_keys:
            if key in sources:
                raise WorkbenchError(f"Batch output {dest} for {pdf} conflicts with input PDF "
                                     f"{sources[key]}. Choose a different output folder or omit "
                                     "--overwrite for numbered copies. No batch PDFs were written.")
            if key in outputs:
                other_pdf, other_dest = outputs[key]
                raise WorkbenchError(f"Batch outputs {other_dest} for {other_pdf} and {dest} for "
                                     f"{pdf} refer to the same destination. Rename an input or "
                                     "omit --overwrite for numbered copies. No batch PDFs were written.")
            outputs[key] = (pdf, dest)
    return absent


def _numbered_batch_output(base, sources):
    for candidate in numbered_output_paths(base):
        # A broken symlink is an occupied name, and a missing input must not
        # spring into existence just because it matches an earlier output.
        if not candidate.is_symlink() and not candidate.exists() and candidate.resolve() not in sources:
            return candidate
    raise WorkbenchError(f"Could not find an unused output name for {base}")


def cmd_batch(args) -> int:
    deps.ensure_required()
    _adder, runner, suffix = BATCH_OPS[args.batch_op]
    out_folder = Path(args.output_folder).expanduser() if args.output_folder else None
    if out_folder:
        out_folder.mkdir(parents=True, exist_ok=True)
    pdfs = [Path(raw).expanduser().resolve() for raw in args.pdfs]
    jobs = [(pdf, (out_folder or pdf.parent) / f"{pdf.stem}{suffix}.pdf") for pdf in pdfs]
    sources = set(pdfs)
    absent = _check_batch_overwrite(jobs) if args.overwrite else set()
    failures = []
    for pdf, base in jobs:
        try:
            # Two absent names can alias on a case/normalization-insensitive volume
            # without comparing equal as paths. Never replace the first result.
            if base in absent and base.exists():
                raise WorkbenchError(f"Batch output {base} appeared after preflight; it was not "
                                     "replaced. Omit --overwrite for numbered copies.")
            dest = base if args.overwrite else _numbered_batch_output(base, sources)
            output = runner(pdf, dest, args)
            print(f"  ok    {output}")
        except WorkbenchError as exc:
            failures.append((pdf, exc))
            print(f"  FAIL  {pdf}: {exc}")
    done = len(args.pdfs) - len(failures)
    print(f"{args.batch_op}: {done}/{len(args.pdfs)} file(s) processed.")
    return 1 if failures else 0


def cmd_compare(args) -> int:
    deps.ensure_required()
    from .compare import compare_pdfs, format_compare, render_visual_diffs
    first = Path(args.first).expanduser().resolve()
    second = Path(args.second).expanduser().resolve()
    result = compare_pdfs(first, second, password=args.password)
    if not args.json:
        print(format_compare(result, show_diffs=not args.summary))
    visual_outputs = []
    if args.visual and not result["identical"]:
        folder = Path(args.output_folder).expanduser() if args.output_folder \
            else first.parent / f"{first.stem}_vs_{second.stem}_diff"
        pages = result["differing_pages"][:50]
        visual_outputs = render_visual_diffs(first, second, folder, pages,
                                             password=args.password)
        if not args.json:
            print(f"Visual diff image(s): {len(visual_outputs)} in {folder}")
    if args.json:
        payload = dict(result, diffs={str(k): v for k, v in result["diffs"].items()})
        if args.visual:
            payload["visual_outputs"] = [str(path) for path in visual_outputs]
        print(json.dumps(payload, indent=2))
    return 0 if result["identical"] else 1


def cmd_repair(args) -> int:
    deps.ensure_required()
    from .operations import repair_pdf
    pdf = Path(args.pdf).expanduser().resolve()
    out = _out_pdf(args, pdf.with_name(f"{pdf.stem}_repaired.pdf"))
    output, recovered, skipped = repair_pdf(pdf, out, password=args.password)
    print(f"Created: {output}")
    print(f"Recovered {recovered} page(s)."
          + (f" Could not recover: {', '.join(map(str, skipped))}" if skipped else ""))
    return 0


def cmd_remove_blanks(args) -> int:
    deps.ensure_required()
    from .operations import delete_pages
    from .pdfio import count_pdf_pages
    from .render import find_blank_pages
    pdf = Path(args.pdf).expanduser().resolve()
    blanks = find_blank_pages(pdf, args.threshold, password=args.password)
    if not blanks:
        print("No blank pages found.")
        return 0
    total = count_pdf_pages(pdf, ask_password=True, password=args.password)
    if len(blanks) >= total:
        raise WorkbenchError("Every page looks blank - refusing to delete them all.")
    out = _out_pdf(args, pdf.with_name(f"{pdf.stem}_no_blanks.pdf"))
    output, audit = delete_pages(pdf, out, ",".join(map(str, blanks)),
                                 audit=not args.no_audit, password=args.password)
    print(f"Removed {len(blanks)} blank page(s): {', '.join(map(str, blanks))}")
    return _finish(output, audit, args.open_output)


def cmd_ocr(args) -> int:
    deps.ensure_required()
    from .ocr import ocr_pdf
    pdf = Path(args.pdf).expanduser().resolve()
    out = _out_pdf(args, pdf.with_name(f"{pdf.stem}_searchable.pdf"))
    output = ocr_pdf(pdf, out, args.language, args.force)
    return _finish(output, open_output=args.open_output)


def cmd_insert(args) -> int:
    deps.ensure_required()
    from .operations import insert_pdf
    target = Path(args.target).expanduser().resolve()
    source = Path(args.source).expanduser().resolve()
    out = _out_pdf(args, target.with_name(f"{target.stem}_inserted.pdf"))
    output, audit = insert_pdf(target, source, out, args.at, args.pages,
                               audit=not args.no_audit, password=args.password)
    return _finish(output, audit, args.open_output)


def cmd_interleave(args) -> int:
    deps.ensure_required()
    from .operations import interleave_pdfs
    first = Path(args.first).expanduser().resolve()
    second = Path(args.second).expanduser().resolve()
    out = _out_pdf(args, first.with_name(f"{first.stem}_interleaved.pdf"))
    output, audit = interleave_pdfs(first, second, out, args.reverse_second,
                                    audit=not args.no_audit, password=args.password)
    return _finish(output, audit, args.open_output)


def cmd_nup(args) -> int:
    deps.ensure_required()
    from .operations import nup_pdf
    pdf = Path(args.pdf).expanduser().resolve()
    out = _out_pdf(args, pdf.with_name(f"{pdf.stem}_nup.pdf"))
    output = nup_pdf(pdf, out, args.per_sheet, args.sheet_size, password=args.password)
    return _finish(output, open_output=args.open_output)


def cmd_crop(args) -> int:
    deps.ensure_required()
    from .operations import crop_pdf
    pdf = Path(args.pdf).expanduser().resolve()
    out = _out_pdf(args, pdf.with_name(f"{pdf.stem}_cropped.pdf"))
    output = crop_pdf(pdf, out, parse_margins(args.margins), args.pages, args.password)
    return _finish(output, open_output=args.open_output)


def cmd_scale(args) -> int:
    deps.ensure_required()
    from .operations import scale_pdf
    pdf = Path(args.pdf).expanduser().resolve()
    out = _out_pdf(args, pdf.with_name(f"{pdf.stem}_scaled.pdf"))
    output = scale_pdf(pdf, out, args.size, args.pages, args.password)
    return _finish(output, open_output=args.open_output)


def cmd_images_to_pdf(args) -> int:
    deps.ensure_required()
    from .imaging import images_to_pdfs
    src = Path(args.source).expanduser().resolve()
    out_folder = Path(args.output_folder).expanduser() if args.output_folder else None
    out_pdf = Path(args.output).expanduser() if args.output else None
    outs = images_to_pdfs(src, out_folder, _image_options(args), args.recursive,
                          out_pdf, args.overwrite)
    print(f"Created {len(outs)} PDF(s):")
    _print_list(outs)
    if args.open_output and len(outs) == 1:
        from .utils import open_default
        open_default(outs[0])
    return 0


def cmd_pdf_to_images(args) -> int:
    deps.ensure_required()
    from .render import pdf_to_images
    pdf = Path(args.pdf).expanduser().resolve()
    folder = Path(args.output_folder).expanduser() if args.output_folder \
        else pdf.parent / f"{pdf.stem}_images"
    outs = pdf_to_images(pdf, folder, args.dpi, args.format, args.pages, args.password,
                         overwrite=args.overwrite)
    print(f"Created {len(outs)} image(s):")
    return _print_list(outs)


def cmd_text(args) -> int:
    deps.ensure_required()
    from .textops import extract_text, format_text, write_text
    pdf = Path(args.pdf).expanduser().resolve()
    pages = extract_text(pdf, args.pages, args.password)
    if args.output:
        out = safe_path(Path(args.output).expanduser(), ".txt", args.overwrite)
        write_text(pages, out, headers=not args.no_headers)
        print(f"Created: {out}")
    else:
        print(format_text(pages, headers=not args.no_headers))
    return 0


def cmd_extract_images(args) -> int:
    deps.ensure_required()
    from .operations import extract_images
    pdf = Path(args.pdf).expanduser().resolve()
    folder = Path(args.output_folder).expanduser() if args.output_folder \
        else pdf.parent / f"{pdf.stem}_extracted_images"
    outs = extract_images(pdf, folder, args.pages, args.password)
    print(f"Extracted {len(outs)} image(s):")
    return _print_list(outs)


def cmd_watermark(args) -> int:
    deps.ensure_required()
    from .stamp import watermark_pdf
    pdf = Path(args.pdf).expanduser().resolve()
    out = _out_pdf(args, pdf.with_name(f"{pdf.stem}_watermarked.pdf"))
    output = watermark_pdf(pdf, out, args.text, args.pages, args.opacity, args.angle,
                           font_size=args.font_size, over=not args.under,
                           password=args.password)
    return _finish(output, open_output=args.open_output)


def cmd_pagenum(args) -> int:
    deps.ensure_required()
    from .stamp import number_pages
    pdf = Path(args.pdf).expanduser().resolve()
    out = _out_pdf(args, pdf.with_name(f"{pdf.stem}_numbered.pdf"))
    output = number_pages(pdf, out, args.template, args.position, args.pages,
                          args.start, font_size=args.font_size,
                          margin_pts=args.margin_in * 72,
                          bates_prefix=args.bates_prefix, bates_start=args.bates_start,
                          bates_width=args.bates_width, password=args.password)
    return _finish(output, open_output=args.open_output)


def cmd_stamp(args) -> int:
    deps.ensure_required()
    from .stamp import stamp_image_pdf
    pdf = Path(args.pdf).expanduser().resolve()
    out = _out_pdf(args, pdf.with_name(f"{pdf.stem}_stamped.pdf"))
    output = stamp_image_pdf(pdf, out, Path(args.image).expanduser(), args.position,
                             args.width_in, opacity=args.opacity, spec=args.pages,
                             password=args.password)
    return _finish(output, open_output=args.open_output)


def cmd_cover(args) -> int:
    deps.ensure_required()
    from .cover import DEFAULT_FOOTER, create_cover_sheet
    out = Path(args.output).expanduser() if args.output else Path.cwd() / "cover_sheet.pdf"
    output = create_cover_sheet(out, title=args.title, fields=_cover_fields(args),
                                footer=args.footer if args.footer is not None else DEFAULT_FOOTER,
                                page_size=args.page_size, overwrite=args.overwrite)
    return _finish(output, open_output=args.open_output)


def cmd_encrypt(args) -> int:
    deps.ensure_required()
    from .security import encrypt_pdf
    pdf = Path(args.pdf).expanduser().resolve()
    out = _out_pdf(args, pdf.with_name(f"{pdf.stem}_encrypted.pdf"))
    allow = [a for a in (args.allow or "").split(",") if a.strip()] if args.allow else None
    output = encrypt_pdf(pdf, out, _new_password(args), args.owner_password, allow,
                         args.algorithm, password=args.password)
    return _finish(output, open_output=args.open_output)


def cmd_decrypt(args) -> int:
    deps.ensure_required()
    from .security import decrypt_pdf
    pdf = Path(args.pdf).expanduser().resolve()
    out = _out_pdf(args, pdf.with_name(f"{pdf.stem}_decrypted.pdf"))
    output = decrypt_pdf(pdf, out, password=args.password)
    return _finish(output, open_output=args.open_output)


def cmd_meta(args) -> int:
    deps.ensure_required()
    from .docinfo import set_metadata
    pdf = Path(args.pdf).expanduser().resolve()
    updates = parse_kv_pairs(args.set, what="metadata field")
    if not updates and not args.clear:
        from .docinfo import format_info, pdf_info
        print(format_info(pdf_info(pdf, password=args.password)))
        return 0
    out = _out_pdf(args, pdf.with_name(f"{pdf.stem}_with_meta.pdf"))
    output = set_metadata(pdf, out, updates, args.clear, password=args.password)
    return _finish(output, open_output=args.open_output)


def cmd_info(args) -> int:
    deps.ensure_required()
    from .docinfo import format_info, pdf_info
    info = pdf_info(Path(args.pdf).expanduser().resolve(), password=args.password)
    if args.json:
        info["page_sizes"] = [{"width_in": w, "height_in": h, "count": c}
                              for (w, h), c in info["page_sizes"]]
        print(json.dumps(info, indent=2))
    else:
        print(format_info(info))
    return 0


def cmd_bookmarks(args) -> int:
    deps.ensure_required()
    from .bookmarks import add_bookmarks, list_bookmarks, read_bookmarks_csv
    pdf = Path(args.pdf).expanduser().resolve()
    if args.add_csv:
        entries = read_bookmarks_csv(Path(args.add_csv).expanduser())
        out = _out_pdf(args, pdf.with_name(f"{pdf.stem}_bookmarked.pdf"))
        output = add_bookmarks(pdf, out, entries, password=args.password)
        return _finish(output, open_output=args.open_output)
    entries = list_bookmarks(pdf, password=args.password)
    if args.json:
        print(json.dumps([{"level": lvl, "title": t, "page": pg}
                          for lvl, t, pg in entries], indent=2))
        return 0
    if not entries:
        print("No bookmarks.")
        return 0
    for level, title, page in entries:
        page_label = f"p.{page}" if page else "(no page)"
        print(f"{'  ' * level}{title}  ->  {page_label}")
    return 0


def cmd_attachments(args) -> int:
    deps.ensure_required()
    from .attachments import add_attachments, extract_attachments, list_attachments
    from .utils import human_size
    pdf = Path(args.pdf).expanduser().resolve()
    if args.add:
        out = _out_pdf(args, pdf.with_name(f"{pdf.stem}_attached.pdf"))
        output = add_attachments(pdf, out, [Path(f).expanduser() for f in args.add],
                                 password=args.password)
        return _finish(output, open_output=args.open_output)
    if args.extract_to:
        outs = extract_attachments(pdf, Path(args.extract_to).expanduser(),
                                   password=args.password)
        print(f"Extracted {len(outs)} attachment(s):")
        return _print_list(outs)
    items = list_attachments(pdf, password=args.password)
    if args.json:
        print(json.dumps([{"name": n, "bytes": s} for n, s in items], indent=2))
        return 0
    if not items:
        print("No attachments.")
        return 0
    for name, size in items:
        print(f"  {name}  ({human_size(size)})")
    return 0


def cmd_forms(args) -> int:
    deps.ensure_required()
    from .forms import fill_form, list_form_fields, load_fill_values
    pdf = Path(args.pdf).expanduser().resolve()
    if args.fill or args.fill_json:
        values = load_fill_values(args.fill,
                                  Path(args.fill_json).expanduser() if args.fill_json else None)
        suffix = "_flattened" if args.flatten else "_filled"
        out = _out_pdf(args, pdf.with_name(f"{pdf.stem}{suffix}.pdf"))
        output = fill_form(pdf, out, values, args.flatten, password=args.password)
        return _finish(output, open_output=args.open_output)
    fields = list_form_fields(pdf, password=args.password)
    if args.json:
        from pypdf.generic import ArrayObject, TextStringObject

        payload = {}
        for name, info in fields.items():
            value = info.get("value")
            entry = {"type": info["type"], "value": str(value or ""),
                     "states": info.get("states", [])}
            if (info["type"] == "Ch" and isinstance(value, ArrayObject)
                    and all(isinstance(selection, TextStringObject) for selection in value)):
                entry["selected_values"] = [str(selection) for selection in value]
            payload[name] = entry
        print(json.dumps(payload, indent=2))
        return 0
    if not fields:
        print("This PDF has no form fields.")
        return 0
    print(f"{len(fields)} form field(s):")
    for name, info in fields.items():
        line = f"  {name}  [{info['type']}]"
        if info.get("value"):
            line += f" = {info['value']}"
        if info.get("states"):
            line += f"  options: {', '.join(info['states'])}"
        print(line)
    return 0


def cmd_optimize(args) -> int:
    deps.ensure_required()
    from .operations import optimize_pdf
    from .utils import human_size
    pdf = Path(args.pdf).expanduser().resolve()
    out = _out_pdf(args, pdf.with_name(f"{pdf.stem}_optimized.pdf"))
    before = pdf.stat().st_size
    output = optimize_pdf(pdf, out, args.image_quality, password=args.password)
    after = output.stat().st_size
    saved = (1 - after / before) * 100 if before else 0
    print(f"Created: {output}")
    print(f"Size: {human_size(before)} -> {human_size(after)} ({saved:+.1f}% change)")
    if args.open_output:
        from .utils import open_default
        open_default(output)
    return 0


def cmd_open(args) -> int:
    from .utils import open_default
    open_default(Path(args.path).expanduser())
    return 0


# ---------- parser ----------

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog=PROG,
        description=f"{TOOL_NAME} - local PDF power tools. "
                    "Run without arguments for the interactive menu.",
        epilog="Run 'pdf-workbench COMMAND --help' for options of each command.")
    parser.add_argument("--version", action="version",
                        version=f"{TOOL_NAME} {__version__}")
    sub = parser.add_subparsers(dest="command", metavar="COMMAND")

    def add(name, func, help_text, aliases=()):
        p = sub.add_parser(name, help=help_text, description=help_text,
                           aliases=list(aliases))
        p.set_defaults(func=func)
        return p

    add("menu", cmd_menu, "Open the interactive menu (default with no arguments).")

    p = add("deps", cmd_deps, "Check or install required Python packages.",
            aliases=["requirements"])
    p.add_argument("--install", action="store_true", help="Install missing packages.")
    p.add_argument("--upgrade", action="store_true", help="Install/upgrade all packages.")
    p.add_argument("--no-user-install", action="store_true",
                   help="Do not pass --user to pip.")
    p.add_argument("--include-optional", action="store_true",
                   help="Also install optional packages (pypdfium2 for rendering).")

    p = add("scan", cmd_scan, "Preview the combine order of a folder.")
    p.add_argument("folder")
    p.add_argument("-r", "--recursive", action="store_true", help="Include subfolders.")
    p.add_argument("--include-generated", action="store_true",
                   help="Include PDFs that look like previous outputs.")

    p = add("combine", cmd_combine, "Combine every PDF/image in a folder into one PDF.")
    p.add_argument("folder")
    p.add_argument("-r", "--recursive", action="store_true", help="Include subfolders.")
    p.add_argument("--include-generated", action="store_true",
                   help="Include PDFs that look like previous outputs.")
    p.add_argument("--no-bookmarks", action="store_true",
                   help="Do not add an outline bookmark per source file.")
    p.add_argument("--toc", action="store_true",
                   help="Prepend a generated table-of-contents page.")
    p.add_argument("--add-cover", action="store_true",
                   help="Prepend a generated cover sheet (see --title/--field).")
    p.add_argument("--title", default="", help="Cover sheet title (with --add-cover).")
    p.add_argument("--field", action="append", metavar="LABEL=VALUE",
                   help="Cover sheet field; repeatable (with --add-cover).")
    _add_image_opts(p); _add_audit(p); _add_output(p)

    p = add("merge", cmd_merge, "Merge specific PDF/image files, in the order given.")
    p.add_argument("files", nargs="+", metavar="FILE")
    p.add_argument("--no-bookmarks", action="store_true",
                   help="Do not add an outline bookmark per source file.")
    p.add_argument("--add-cover", action="store_true",
                   help="Prepend a generated cover sheet (see --title/--field).")
    p.add_argument("--title", default="", help="Cover sheet title (with --add-cover).")
    p.add_argument("--field", action="append", metavar="LABEL=VALUE",
                   help="Cover sheet field; repeatable (with --add-cover).")
    _add_image_opts(p); _add_audit(p); _add_output(p)

    p = add("manifest", cmd_manifest,
            "Create a page-level CSV manifest from a folder (edit in Excel, then 'build').")
    p.add_argument("folder")
    p.add_argument("-r", "--recursive", action="store_true", help="Include subfolders.")
    p.add_argument("--include-generated", action="store_true",
                   help="Include PDFs that look like previous outputs.")
    _add_output(p, what="CSV")

    p = add("build", cmd_build, "Build a PDF from an edited manifest CSV.")
    p.add_argument("manifest")
    p.add_argument("--sort-by-order", action="store_true",
                   help="Sort rows by the 'order' column instead of row position.")
    _add_image_opts(p); _add_audit(p); _add_output(p)

    p = add("extract", cmd_extract, "Extract and/or reorder pages into a new PDF.",
            aliases=["reorder"])
    p.add_argument("pdf"); _add_pages(p, required=True)
    _add_audit(p); _add_password(p); _add_output(p)

    p = add("delete", cmd_delete, "Delete pages from a PDF.")
    p.add_argument("pdf"); _add_pages(p, required=True)
    _add_audit(p); _add_password(p); _add_output(p)

    p = add("rotate", cmd_rotate, "Rotate pages clockwise by 90/180/270 degrees.")
    p.add_argument("pdf"); _opts_rotate(p, pages_required=True)
    _add_audit(p); _add_password(p); _add_output(p)

    p = add("split", cmd_split, "Split a PDF into parts.")
    p.add_argument("pdf")
    p.add_argument("--groups", metavar="SPECS",
                   help="Semicolon-separated page specs, e.g. '1-3;4-5;6-last'.")
    p.add_argument("--every", type=int, metavar="N", help="Split every N pages.")
    p.add_argument("--by-bookmarks", action="store_true",
                   help="Split at top-level bookmarks; parts named after them.")
    p.add_argument("--max-mb", type=float, metavar="MB",
                   help="Split into parts under this size (email-friendly).")
    p.add_argument("-O", "--output-folder", metavar="FOLDER")
    p.add_argument("--overwrite", action="store_true")
    _add_password(p)

    p = add("insert", cmd_insert, "Insert one PDF's pages into another.")
    p.add_argument("target", help="PDF receiving the pages.")
    p.add_argument("source", help="PDF providing the pages.")
    p.add_argument("--at", type=int, metavar="N",
                   help="Insert before page N of the target (default: append at end).")
    _add_pages(p, default="all", help_text="Which source pages to insert (default all).")
    _add_audit(p); _add_password(p); _add_output(p)

    p = add("interleave", cmd_interleave,
            "Collate two PDFs page by page (fronts + backs of a duplex scan).",
            aliases=["collate"])
    p.add_argument("first"); p.add_argument("second")
    p.add_argument("--reverse-second", action="store_true",
                   help="Take the second PDF last-page-first (backs scanned in reverse).")
    _add_audit(p); _add_password(p); _add_output(p)

    p = add("nup", cmd_nup, "Place multiple pages per sheet (2, 4, 6, 9, or 16).")
    p.add_argument("pdf")
    p.add_argument("-n", "--per-sheet", type=int, choices=[2, 4, 6, 9, 16], default=2)
    p.add_argument("--sheet-size", choices=sorted(PAGE_SIZES), default="letter")
    _add_password(p); _add_output(p)

    p = add("crop", cmd_crop, "Trim margins off pages.")
    p.add_argument("pdf"); _opts_crop(p)
    _add_password(p); _add_output(p)

    p = add("scale", cmd_scale, "Scale pages to a uniform size (centered, keeps aspect).")
    p.add_argument("pdf"); _opts_scale(p)
    _add_password(p); _add_output(p)

    p = add("images-to-pdf", cmd_images_to_pdf,
            "Convert image file(s) to individual PDFs.", aliases=["img2pdf"])
    p.add_argument("source", help="An image file or a folder of images.")
    p.add_argument("-r", "--recursive", action="store_true", help="Include subfolders.")
    p.add_argument("-O", "--output-folder", metavar="FOLDER")
    _add_image_opts(p); _add_output(p)

    p = add("pdf-to-images", cmd_pdf_to_images,
            "Render PDF pages to PNG/JPEG images (needs optional pypdfium2).",
            aliases=["pdf2img"])
    p.add_argument("pdf")
    p.add_argument("--dpi", type=float, default=150.0)
    p.add_argument("--format", choices=["png", "jpg"], default="png")
    p.add_argument("-O", "--output-folder", metavar="FOLDER")
    p.add_argument("--overwrite", action="store_true",
                   help="Overwrite existing page images instead of auto-numbering _2, _3, ...")
    _add_pages(p, default="all")
    _add_password(p)

    p = add("text", cmd_text, "Extract text from a PDF (to screen or a .txt file).")
    p.add_argument("pdf")
    p.add_argument("--no-headers", action="store_true",
                   help="No '----- Page N -----' separators.")
    _add_pages(p, default="all")
    _add_password(p); _add_output(p, what="text file")

    p = add("extract-images", cmd_extract_images,
            "Save the images embedded inside a PDF as files.")
    p.add_argument("pdf")
    p.add_argument("-O", "--output-folder", metavar="FOLDER")
    _add_pages(p, default="all")
    _add_password(p)

    p = add("watermark", cmd_watermark, "Stamp a text watermark across pages.")
    p.add_argument("pdf"); _opts_watermark(p)
    _add_password(p); _add_output(p)

    p = add("pagenum", cmd_pagenum, "Add page numbers or Bates stamps.",
            aliases=["bates"])
    p.add_argument("pdf"); _opts_pagenum(p)
    _add_password(p); _add_output(p)

    p = add("stamp", cmd_stamp, "Stamp an image (logo, signature) onto pages.")
    p.add_argument("pdf"); _opts_stamp(p)
    _add_password(p); _add_output(p)

    p = add("cover", cmd_cover, "Create a labeled cover sheet PDF.")
    p.add_argument("--title", default="Document Cover Sheet")
    p.add_argument("--field", action="append", metavar="LABEL=VALUE",
                   help="A labeled line on the sheet; repeatable.")
    p.add_argument("--footer", default=None, help="Footer text (default: standard note).")
    p.add_argument("--page-size", choices=sorted(PAGE_SIZES), default="letter")
    _add_output(p)

    p = add("encrypt", cmd_encrypt, "Password-protect a PDF (AES-256 by default).")
    p.add_argument("pdf"); _opts_encrypt(p)
    _add_password(p); _add_output(p)

    p = add("decrypt", cmd_decrypt,
            "Save an unencrypted copy of a PDF you have the password for.")
    p.add_argument("pdf")
    _add_password(p); _add_output(p)

    p = add("meta", cmd_meta, "Show or set PDF metadata (title, author, ...).",
            aliases=["metadata"])
    p.add_argument("pdf")
    p.add_argument("--set", action="append", metavar="FIELD=VALUE",
                   help="Set a field: title, author, subject, keywords, creator, producer.")
    p.add_argument("--clear", action="store_true",
                   help="Clear existing document Info fields, not XMP, page metadata, or content.")
    _add_password(p); _add_output(p)

    p = add("info", cmd_info, "Show a summary: pages, sizes, security, metadata.")
    p.add_argument("pdf")
    p.add_argument("--json", action="store_true", help="Machine-readable output.")
    _add_password(p)

    p = add("bookmarks", cmd_bookmarks, "List bookmarks, or add them from a CSV.")
    p.add_argument("pdf")
    p.add_argument("--add-csv", metavar="CSV",
                   help="CSV with columns: title, page, [level] to add as bookmarks.")
    p.add_argument("--json", action="store_true", help="Machine-readable listing.")
    _add_password(p); _add_output(p)

    p = add("attachments", cmd_attachments,
            "List, extract, or add embedded file attachments.")
    p.add_argument("pdf")
    p.add_argument("--extract-to", metavar="FOLDER", help="Extract all attachments here.")
    p.add_argument("--add", nargs="+", metavar="FILE", help="Embed these files.")
    p.add_argument("--json", action="store_true", help="Machine-readable listing.")
    _add_password(p); _add_output(p)

    p = add("forms", cmd_forms, "List form fields, or fill them.")
    p.add_argument("pdf")
    p.add_argument("--fill", action="append", metavar="FIELD=VALUE",
                   help="Fill a field; repeatable.")
    p.add_argument("--fill-json", metavar="FILE", help="JSON object of {field: value}.")
    p.add_argument("--flatten", action="store_true",
                   help="Bake values in so fields are no longer editable.")
    p.add_argument("--json", action="store_true", help="Machine-readable listing.")
    _add_password(p); _add_output(p)

    p = add("optimize", cmd_optimize, "Compress a PDF (lossless by default).",
            aliases=["compress"])
    p.add_argument("pdf"); _opts_optimize(p)
    _add_password(p); _add_output(p)

    p = add("compare", cmd_compare, "Compare two PDFs (text, and visually with --visual).",
            aliases=["diff"])
    p.add_argument("first"); p.add_argument("second")
    p.add_argument("--summary", action="store_true",
                   help="List differing pages without printing the text diffs.")
    p.add_argument("--visual", action="store_true",
                   help="Also write difference images (needs optional pypdfium2).")
    p.add_argument("--json", action="store_true",
                   help="Machine-readable output, including image paths with --visual.")
    p.add_argument("-O", "--output-folder", metavar="FOLDER",
                   help="Folder for --visual diff images.")
    _add_password(p)

    p = add("repair", cmd_repair, "Rebuild a damaged PDF, salvaging readable pages.")
    p.add_argument("pdf")
    _add_password(p); _add_output(p)

    p = add("remove-blanks", cmd_remove_blanks,
            "Delete blank pages (e.g. empty backs from duplex scans). "
            "Needs optional pypdfium2.")
    p.add_argument("pdf")
    p.add_argument("--threshold", type=float, default=0.995,
                   help="Fraction of near-white pixels to call a page blank "
                        "(default 0.995).")
    _add_audit(p); _add_password(p); _add_output(p)

    p = add("ocr", cmd_ocr, "Make a scanned PDF searchable (drives the ocrmypdf tool).")
    p.add_argument("pdf")
    p.add_argument("--language", default="eng",
                   help="Tesseract language code(s), e.g. eng, deu, eng+fra.")
    p.add_argument("--force", action="store_true",
                   help="Re-OCR pages even if they already contain text.")
    _add_output(p)

    p = add("batch", cmd_batch,
            "Apply one operation to many PDFs: batch OPERATION FILES... [options].")
    batch_sub = p.add_subparsers(dest="batch_op", metavar="OPERATION", required=True)
    for op_name, (adder, _runner, _suffix) in BATCH_OPS.items():
        bp = batch_sub.add_parser(op_name, help=f"Batch {op_name} over many PDFs.")
        bp.set_defaults(func=cmd_batch)
        bp.add_argument("pdfs", nargs="+", metavar="PDF")
        bp.add_argument("-O", "--output-folder", metavar="FOLDER",
                        help="Write outputs here (default: next to each input).")
        bp.add_argument("--overwrite", action="store_true")
        _add_password(bp)
        adder(bp)

    p = add("open", cmd_open, "Open a file with the default application.")
    p.add_argument("path")

    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if not getattr(args, "command", None):
            from . import menu
            menu.run()
            return 0
        return args.func(args)
    except WorkbenchError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nCancelled.")
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
