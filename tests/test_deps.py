import pytest

from pdfworkbench import deps
from pdfworkbench.errors import WorkbenchError


def test_all_required_installed():
    assert deps.missing_required() == []
    deps.ensure_required()  # should not raise


def test_status_text_lists_packages():
    text = deps.status_text()
    assert "pypdf" in text
    assert "Pillow" in text
    assert "reportlab" in text
    assert "OK" in text


def test_status_and_ensure_when_missing(monkeypatch):
    monkeypatch.setattr(deps, "_installed", lambda module: False)
    text = deps.status_text()
    assert "MISSING" in text
    assert "pip install" in text
    with pytest.raises(WorkbenchError, match="Missing required"):
        deps.ensure_required()
    assert set(deps.missing_required()) == set(deps.REQUIRED)
