import sys
from importlib.metadata import PackageNotFoundError, requires

import pytest
from packaging.requirements import Requirement
from packaging.specifiers import SpecifierSet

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


def test_reportlab_requirement_matches_installed_package_metadata():
    try:
        requirements = requires("pdf-workbench") or []
    except PackageNotFoundError:
        pytest.skip("package metadata is unavailable from a bare source checkout")
    active = [
        item.specifier for item in map(Requirement, requirements)
        if item.name.lower() == "reportlab" and (item.marker is None or item.marker.evaluate())
    ]
    assert active
    assert SpecifierSet(",".join(map(str, active))) == Requirement(
        deps.REQUIRED["reportlab"]
    ).specifier


def test_reportlab_install_uses_the_same_spec_as_hints(monkeypatch, capsys):
    spec = deps.REQUIRED["reportlab"]
    monkeypatch.setattr(deps, "_installed", lambda module: module != "reportlab")
    assert f'"{spec}"' in deps.status_text()
    with pytest.raises(WorkbenchError) as error:
        deps.ensure_required()
    assert f'"{spec}"' in str(error.value)

    calls = []
    def successful_install(argv):
        calls.append(argv)
        monkeypatch.setattr(deps, "_installed", lambda module: True)

    monkeypatch.setattr(deps.subprocess, "check_call", successful_install)
    deps.install(user_install=False)
    assert calls == [[sys.executable, "-m", "pip", "install", spec]]
    assert f'"{spec}"' in capsys.readouterr().out
