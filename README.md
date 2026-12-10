# PDF Workbench

Local PDF power tools — combine, split, edit, stamp, secure, and inspect
PDFs and images **entirely on your own machine**. No Acrobat, no uploads,
no subscriptions.

Three ways to use it:

1. **Interactive menu** — run `pdf-workbench` with no arguments and pick
   actions from a grouped menu (type a number *or* a word like `watermark`).
2. **Command line** — one subcommand per operation, automation-friendly.
3. **Python library** — `from pdfworkbench import operations`.

## Features

| Area | What you can do |
|---|---|
| **Build** | Combine a folder (natural numeric order), merge specific files, prepend a generated cover sheet and/or table-of-contents page, per-file bookmarks added automatically |
| **Manifest workflow** | Export a page-level CSV, reorder/drop/rotate pages in Excel, build the final PDF from it |
| **Page editing** | Extract, reorder, delete, rotate, split (per page / every N / custom groups / **at bookmarks** / **under a size limit**), insert one PDF into another, interleave duplex scans (fronts + backs, even reversed), N-up (2/4/6/9/16 per sheet), crop margins, scale mixed sizes to one uniform size, remove blank pages |
| **Convert** | Images → PDFs (JPG/PNG/WEBP/BMP/TIFF/GIF incl. multi-frame), PDF → PNG/JPEG images, extract text, extract embedded images, OCR scanned PDFs (drives `ocrmypdf`) |
| **Stamp** | Text watermarks (any angle/opacity, over or under content), page numbers, Bates numbering, image stamps (logo/signature); `{date}`, `{time}`, `{file}` placeholders |
| **Secure** | Encrypt (AES-256), set permissions (print/copy/modify/annotate/forms), decrypt documents you are authorized to unlock |
| **Inspect** | Document info (pages, sizes, security, structure), compare page counts and extracted text (with optional visual overlays), view/edit metadata, bookmarks (list / add from CSV), attachments (list / extract / add), form fields (list / fill / flatten); `--json` output for scripting |
| **Maintain** | Optimize (lossless), recompress embedded images (lossy, much smaller), repair damaged PDFs, batch any stamp/secure/transform operation over many files, audit CSV mapping every output page to its source |

Every output is written next to your files with a safe name — existing
files are never overwritten unless you say `--overwrite` (otherwise you
get `name_2.pdf`, `name_3.pdf`, ...).

## Install

Download the wheel and `SHA256SUMS` from the [latest release](https://github.com/FutureDevGuys/pdf-workbench/releases/latest), verify the wheel, and install it with `python -m pip install ./pdf_workbench-*.whl`. Install `pypdfium2` alongside the wheel when PDF-to-image rendering is needed.

This installs the `pdf-workbench` command.

For development or an unpublished staging build, clone this repository and run `python -m pip install .`. To run from the checkout, use `python run.py` or the Windows batch launchers.

Requirements: Python 3.9+, `pypdf[crypto]`, `Pillow`, `reportlab`
(and optionally `pypdfium2` for `pdf-to-images`).

CI runs the Linux test suite on Python 3.9 and 3.13. On Windows Server 2025 x64 with
Python 3.13, CI tests a clean install of a wheel built from source and runs both
source-checkout batch launchers through `cmd.exe`. These checks do not cover Explorer
double-click launches, other Windows/Python combinations, or downloaded release assets.

## Quick start

```bash
pdf-workbench                          # interactive menu
pdf-workbench combine ./scans --toc -o packet.pdf
pdf-workbench merge cover.pdf body.pdf appendix.jpg -o report.pdf
pdf-workbench extract in.pdf -p "1-3,7,last" -o part.pdf
pdf-workbench reorder in.pdf -p "last-1" -o reversed.pdf
pdf-workbench delete in.pdf -p "2,5-7" -o cleaned.pdf
pdf-workbench rotate in.pdf -p even -d 90 -o rotated.pdf
pdf-workbench split in.pdf --every 10 -O parts/
pdf-workbench split big.pdf --max-mb 10 -O email_parts/
pdf-workbench split book.pdf --by-bookmarks -O chapters/
pdf-workbench interleave fronts.pdf backs.pdf --reverse-second -o duplex.pdf
pdf-workbench remove-blanks scanned.pdf -o clean.pdf
pdf-workbench pdf-to-images scanned.pdf -O pages/
pdf-workbench nup slides.pdf -n 4 -o handout.pdf
pdf-workbench watermark in.pdf --text "DRAFT {date}" -o draft.pdf
pdf-workbench pagenum in.pdf --template "Page {n} of {total}" -o numbered.pdf
pdf-workbench bates in.pdf --template "{bates}" --bates-prefix "CASE-" -o stamped.pdf
pdf-workbench batch watermark *.pdf --text "ARCHIVE COPY" -O stamped/
pdf-workbench encrypt in.pdf --set-password --allow print,copy -o locked.pdf
pdf-workbench forms form.pdf --fill name="Jane Doe" --flatten -o done.pdf
pdf-workbench compare v1.pdf v2.pdf --visual
pdf-workbench repair damaged.pdf -o fixed.pdf
pdf-workbench ocr scan.pdf -o searchable.pdf       # needs ocrmypdf installed
pdf-workbench info in.pdf --json
pdf-workbench optimize big.pdf --image-quality 70 -o smaller.pdf
```

Run `pdf-workbench COMMAND --help` for every option of a command.
`compare` exits 0 when page counts and extracted text match, or 1 when
they differ. If text extraction fails on a paired page, it exits 1 with
the input name and page number on stderr, without reporting a verdict.
`--visual` writes overlays for the first 50 paired pages with
text differences; it does not change the verdict. Two scans can look
different and still return 0. To compare the words in image-only scans,
run `pdf-workbench ocr` on each file first and compare the searchable PDFs.

`batch` normally numbers occupied output names (`_2`, `_3`, …); it also skips
broken symlinks and names reserved by missing inputs. With
`--overwrite`, it can replace old results, but not a selected input or another
result of the same run. Known name conflicts stop the batch before it writes
any PDFs. For example, if two folders contain `report.pdf`, omit
`--overwrite` to keep both results in one `-O` folder, or omit `-O` to write
each result beside its input.

`split --overwrite` replaces existing parts, never the input PDF. If a generated
part name points to the input, the split stops before writing any parts. Use
another output folder, or omit `--overwrite` to get numbered copies.

`split --max-mb 10` caps each finished PDF at 10 MiB (10 × 1,048,576 bytes),
including metadata. Pages stay intact and in order. If a single page cannot fit,
the command reports its page number and required bytes without creating or
replacing any split PDFs. Raise the limit or reduce that page's size and retry.
The check uses temporary disk space for the parts before writing them to your
output folder.

`info`, `bookmarks`, `attachments`, `forms`,
and `compare` accept `--json` for machine-readable output. With
`compare --json --visual`, `visual_outputs` lists the overlay files
actually written, or is empty when none were written.

`forms --json` keeps the display string `value` and the list of options `states`.
For a choice field whose PDF value is an array of decoded text strings, it also
lists `selected_values` in stored order (an empty array is `[]`). It omits this
field for single values, missing values, or arrays containing non-text items.

`pdf-to-images` numbers each occupied page image name separately. Pass
`--overwrite` to replace the original page image names instead.

## Configuration

Persistent defaults for image-page handling live in
`~/.config/pdf-workbench/config.json` (override the location with the
`PDF_WORKBENCH_CONFIG` environment variable):

```json
{"page_size": "a4", "margin_in": 0.5, "dpi": 200, "auto_orient": true}
```

## Page specs

Anywhere a command takes `-p/--pages`:

| Spec | Meaning |
|---|---|
| `all` | every page |
| `1-3,7,last` | pages 1, 2, 3, 7, and the last page |
| `last-1` | every page, reversed |
| `odd` / `even` | odd or even pages |
| `all,!2,!5-7` | everything except page 2 and pages 5–7 |
| `2,2,2` | page 2 three times (duplication is allowed) |

## The manifest workflow (rearrange pages in Excel)

```bash
pdf-workbench manifest ./scans          # writes pdf_manifest.csv
# open it in any spreadsheet app:
#   - drag rows to reorder pages
#   - set include = no to drop a page
#   - set rotation to 90 / 180 / 270
pdf-workbench build ./scans/pdf_manifest.csv -o final.pdf
```

Each row is one page of one source file, so you can interleave pages
from many documents however you like without ever opening a PDF editor.

## Combining a folder

Name files so they sort in the order you want — the sort is *natural*,
so `2_receipt.jpg` comes before `010_invoice.pdf`:

```
001_invoice.pdf
002_receipt.jpg
003_email.pdf
010_backup.webp
```

`pdf-workbench combine .` then assembles everything (PDFs and images
alike), adds a bookmark per source file, and writes an audit CSV mapping
every output page back to its source file and page. PDFs that look like
previous outputs (`*_combined.pdf`, `*_part01.pdf`, ...) are skipped
unless you pass `--include-generated`.

## Using it as a library

```python
from pathlib import Path
from pdfworkbench import operations, stamp

operations.merge_files([Path("a.pdf"), Path("b.jpg")], Path("out.pdf"))
stamp.watermark_pdf(Path("out.pdf"), Path("marked.pdf"), "CONFIDENTIAL")
```

## Development

```bash
python -m venv .venv && .venv/bin/pip install -e .[dev]
.venv/bin/python -m pytest        # fixtures are generated on the fly
```

## Limitations (on purpose)

- **Not OCR software.** Scanned pages stay images; text extraction only
  works for digitally-born text.
- **Not a redaction tool.** A watermark or a deleted page is not a
  security control; use dedicated redaction software for sensitive data.
- **Decryption requires the password.** It removes protection only from
  documents you can already open.

Always open and verify the final PDF before sharing it.

## Safety and privacy

PDF Workbench processes files locally and does not upload documents. PDF is a complex, attacker-controlled format: use current dependencies, avoid opening untrusted attachments, write output to a separate file, and inspect the result before sharing it. Passwords supplied on a command line can be visible to other local processes or shell history; prefer interactive input where the command supports it.

See [SECURITY.md](SECURITY.md) for private vulnerability reporting and [docs/document-safety.md](docs/document-safety.md) for the document-safety boundary.

## Contributing and license

See [CONTRIBUTING.md](CONTRIBUTING.md). PDF Workbench is available under your choice of the [MIT](LICENSE-MIT) or [Apache-2.0](LICENSE-APACHE) license. Direct dependency licensing is summarized in [docs/dependency-licenses.md](docs/dependency-licenses.md), and the release-integrity procedure is documented in [docs/releasing.md](docs/releasing.md).
