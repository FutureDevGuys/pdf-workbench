import pytest
from helpers import npages, page_text
from pypdf import PdfReader
from pypdf.constants import UserAccessPermissions as UAP

from pdfworkbench.errors import WorkbenchError
from pdfworkbench.pdfio import get_pdf_reader
from pdfworkbench.security import decrypt_pdf, encrypt_pdf, permissions_from_allow


def test_encrypt_then_open_with_password(invoice_pdf, tmp_path):
    out = encrypt_pdf(invoice_pdf, tmp_path / "enc.pdf", "s3cret")
    reader = PdfReader(str(out))
    assert reader.is_encrypted
    assert reader.decrypt("s3cret")
    assert len(reader.pages) == 5


def test_encrypt_requires_password(invoice_pdf, tmp_path):
    with pytest.raises(WorkbenchError):
        encrypt_pdf(invoice_pdf, tmp_path / "x.pdf", "")


def test_wrong_password_rejected(invoice_pdf, tmp_path):
    out = encrypt_pdf(invoice_pdf, tmp_path / "enc.pdf", "right")
    with pytest.raises(WorkbenchError):
        get_pdf_reader(out, ask_password=False, password="wrong")


def test_decrypt_roundtrip(invoice_pdf, tmp_path):
    enc = encrypt_pdf(invoice_pdf, tmp_path / "enc.pdf", "pw1")
    dec = decrypt_pdf(enc, tmp_path / "dec.pdf", password="pw1")
    reader = PdfReader(str(dec))
    assert not reader.is_encrypted
    assert npages(dec) == 5
    assert "INVOICE_P1" in page_text(dec, 0)


def test_decrypt_session_fixture(encrypted_pdf, tmp_path):
    dec = decrypt_pdf(encrypted_pdf, tmp_path / "dec.pdf", password="hunter2")
    assert "SECRET_P1" in page_text(dec, 0)


def test_encrypt_already_encrypted_input(encrypted_pdf, tmp_path):
    out = encrypt_pdf(encrypted_pdf, tmp_path / "re.pdf", "newpw", password="hunter2")
    reader = PdfReader(str(out))
    assert reader.decrypt("newpw")


def test_owner_password_differs(invoice_pdf, tmp_path):
    out = encrypt_pdf(invoice_pdf, tmp_path / "enc.pdf", "userpw",
                      owner_password="ownerpw")
    reader = PdfReader(str(out))
    assert reader.decrypt("ownerpw")


def test_permission_bits():
    full = permissions_from_allow(None)
    assert full & int(UAP.PRINT)
    assert full & int(UAP.EXTRACT)
    print_only = permissions_from_allow(["print"])
    assert print_only & int(UAP.PRINT)
    assert not print_only & int(UAP.EXTRACT)
    assert not print_only & int(UAP.MODIFY)


def test_permission_unknown_category():
    with pytest.raises(WorkbenchError, match="Unknown permission"):
        permissions_from_allow(["teleport"])


def test_encrypt_with_restricted_permissions(invoice_pdf, tmp_path):
    out = encrypt_pdf(invoice_pdf, tmp_path / "ro.pdf", "pw", allow=["print"])
    reader = PdfReader(str(out))
    assert reader.decrypt("pw")
    assert len(reader.pages) == 5
