"""Reading and writing PDFs: decryption handling, page counting, output."""
from __future__ import annotations

import datetime as dt
import getpass
import os
import stat
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import BinaryIO, Dict, Iterator, Optional

from pypdf import PdfReader, PdfWriter

from . import TOOL_NAME, __version__
from .errors import WorkbenchError
from .utils import IMAGE_EXTS, PDF_EXTS

PRODUCER = f"{TOOL_NAME} {__version__} (pypdf/reportlab/Pillow)"


def get_pdf_reader(path: Path, password_cache: Optional[Dict[str, str]] = None,
                   ask_password: bool = True, password: Optional[str] = None) -> PdfReader:
    """Open a PDF, transparently handling encryption.

    Password resolution order: empty password, explicit ``password``,
    cached password for this file, then an interactive prompt (when
    ``ask_password``). Successful passwords are stored in the cache so
    multi-file jobs ask only once per file.
    """
    path = Path(path)
    if not path.exists():
        raise WorkbenchError(f"PDF not found: {path}")
    try:
        reader = PdfReader(str(path), strict=False)
    except Exception as exc:
        raise WorkbenchError(f"Could not read PDF: {path}\n{exc}") from exc
    if not reader.is_encrypted:
        return reader

    key = str(path.resolve())

    def try_password(pw: str) -> bool:
        try:
            return bool(reader.decrypt(pw))
        except Exception:
            return False

    if try_password(""):
        return reader
    for candidate in filter(None, [password, (password_cache or {}).get(key)]):
        if try_password(candidate):
            if password_cache is not None:
                password_cache[key] = candidate
            return reader
    if not ask_password:
        raise WorkbenchError(f"Encrypted PDF needs a password: {path}")
    print(f"Encrypted PDF: {path.name}", file=sys.stderr)
    pw = getpass.getpass("Password (blank to skip): ")
    if not pw:
        raise WorkbenchError(f"Skipped encrypted PDF without password: {path}")
    if not try_password(pw):
        raise WorkbenchError(f"Wrong password for {path.name}")
    if password_cache is not None:
        password_cache[key] = pw
    return reader


def count_pdf_pages(path: Path, password_cache: Optional[Dict[str, str]] = None,
                    ask_password: bool = False, password: Optional[str] = None) -> int:
    reader = get_pdf_reader(path, password_cache, ask_password, password)
    return len(reader.pages)


def count_source_pages(path: Path, password_cache: Optional[Dict[str, str]] = None,
                       ask_password: bool = False) -> int:
    """Page count for a PDF, or frame count for an image file."""
    ext = path.suffix.lower()
    if ext in PDF_EXTS:
        return count_pdf_pages(path, password_cache, ask_password)
    if ext in IMAGE_EXTS:
        from .imaging import count_image_frames
        return count_image_frames(path)
    raise WorkbenchError(f"Unsupported file type: {path}")


def write_pdf(writer: PdfWriter, output: Path) -> Path:
    """Write a PdfWriter to disk with standard metadata stamped in."""
    if len(writer.pages) == 0:
        raise WorkbenchError("No pages were added. Output PDF was not created.")
    writer.add_metadata({
        "/Producer": PRODUCER,
        "/CreationDate": dt.datetime.now().strftime("D:%Y%m%d%H%M%S"),
    })
    with atomic_pdf_output(output) as stream:
        writer.write(stream)
    return output


@contextmanager
def atomic_pdf_output(output: Path) -> Iterator[BinaryIO]:
    """Publish completed bytes without exposing an interrupted write or close."""
    output.parent.mkdir(parents=True, exist_ok=True)
    # Resolve the final symlink, just as opening the output for writing would.
    target = output.resolve()
    try:
        previous = target.stat()
    except FileNotFoundError:
        previous = None
    if previous is not None:
        if not stat.S_ISREG(previous.st_mode) or previous.st_nlink != 1:
            raise WorkbenchError(f"Cannot atomically replace {output}: choose a regular file "
                                 "without additional hard links, or a new output name.")
        # A writable parent does not imply permission to overwrite this file.
        os.close(os.open(target, os.O_WRONLY))

    # Private staging on the destination filesystem. Creating the file normally
    # honors the process umask for new outputs; a failed write or close never
    # exposes partial bytes under the destination name.
    with tempfile.TemporaryDirectory(prefix=".pdfworkbench-", dir=target.parent) as folder:
        staged = Path(folder) / "result.pdf"
        with staged.open("wb") as fh:
            yield fh
        if previous is not None:
            if os.name == "posix":
                created = staged.stat()
                if (created.st_uid, created.st_gid) != (previous.st_uid, previous.st_gid):
                    raise WorkbenchError("Cannot preserve output ownership; choose a new output name.")
                if hasattr(os, "listxattr") and any(
                    "system.posix_acl_access" in os.listxattr(p) for p in (target, staged)
                ):
                    raise WorkbenchError("Cannot preserve a custom access ACL; choose a new output name.")
            staged.chmod(previous.st_mode & 0o777)
        staged.replace(target)


def clone_writer(reader: PdfReader) -> PdfWriter:
    """Whole-document writer clone preserving outline/forms/attachments."""
    return PdfWriter(clone_from=reader)
