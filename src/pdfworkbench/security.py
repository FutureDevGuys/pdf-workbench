"""Password protection: encrypt (AES-256 by default) and decrypt PDFs,
with selectable user permissions."""
from __future__ import annotations

from pathlib import Path
from typing import Iterable, Optional

from pypdf.constants import UserAccessPermissions as UAP

from .errors import WorkbenchError
from .pdfio import clone_writer, get_pdf_reader, write_pdf

# User-facing permission categories -> pypdf permission bits.
PERMISSION_BITS = {
    "print": UAP.PRINT | UAP.PRINT_TO_REPRESENTATION,
    "copy": UAP.EXTRACT | UAP.EXTRACT_TEXT_AND_GRAPHICS,
    "modify": UAP.MODIFY | UAP.ASSEMBLE_DOC,
    "annotate": UAP.ADD_OR_MODIFY,
    "forms": UAP.FILL_FORM_FIELDS,
}


def _all_permissions() -> int:
    if hasattr(UAP, "all"):
        try:
            return int(UAP.all())
        except TypeError:
            pass
    return 0xFFFFFFFC  # every bit except the two reserved-zero bits


def permissions_from_allow(allow: Optional[Iterable[str]]) -> int:
    """None allows everything; otherwise start from everything and strip
    the bits for categories not listed."""
    flags = _all_permissions()
    if allow is None:
        return flags
    allowed = {a.strip().lower() for a in allow if a.strip()}
    unknown = allowed - set(PERMISSION_BITS)
    if unknown:
        raise WorkbenchError(
            "Unknown permission(s): " + ", ".join(sorted(unknown))
            + ". Choose from: " + ", ".join(sorted(PERMISSION_BITS)))
    for category, bits in PERMISSION_BITS.items():
        if category not in allowed:
            flags &= ~int(bits)
    return flags


def encrypt_pdf(input_pdf: Path, output: Path, user_password: str,
                owner_password: Optional[str] = None,
                allow: Optional[Iterable[str]] = None, algorithm: str = "AES-256",
                password: Optional[str] = None) -> Path:
    """Encrypt a PDF. ``allow`` limits what readers may do (print, copy,
    modify, annotate, forms); None permits everything."""
    if not user_password:
        raise WorkbenchError("A non-empty password is required to encrypt.")
    reader = get_pdf_reader(input_pdf, ask_password=True, password=password)
    writer = clone_writer(reader)
    try:
        writer.encrypt(user_password, owner_password or user_password,
                       permissions_flag=UAP(permissions_from_allow(allow)),
                       algorithm=algorithm)
    except TypeError:
        # very old pypdf without algorithm parameter
        writer.encrypt(user_password, owner_password or user_password,
                       permissions_flag=UAP(permissions_from_allow(allow)))
    return write_pdf(writer, output)


def decrypt_pdf(input_pdf: Path, output: Path, password: Optional[str] = None) -> Path:
    """Write an unencrypted copy of a password-protected PDF.

    Only use this on documents you are authorized to unlock - it asks
    for (and requires) the document password."""
    reader = get_pdf_reader(input_pdf, ask_password=True, password=password)
    writer = clone_writer(reader)
    return write_pdf(writer, output)
