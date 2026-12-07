"""Dependency installs become usable without restarting a source checkout."""
import importlib.util
import os
import site
import subprocess
import sys
from pathlib import Path

import pytest

from pdfworkbench import deps
from pdfworkbench.errors import WorkbenchError

PROBE = "pdfworkbench_cold_site_probe"


@pytest.fixture
def cold_site(tmp_path, monkeypatch):
    path = tmp_path / "user" / "site-packages"
    monkeypatch.setattr(sys, "path", sys.path.copy())
    monkeypatch.setattr(site, "ENABLE_USER_SITE", True)
    monkeypatch.setattr(site, "getusersitepackages", lambda: str(path))
    monkeypatch.setattr(deps, "REQUIRED", {PROBE: "pdfworkbench-cold-site-probe>=1"})
    return path


def _install_probe(folder):
    folder.mkdir(parents=True, exist_ok=True)
    module = folder / f"{PROBE}.py"
    module.write_text("installed = True\n", encoding="utf-8")
    return module


def test_install_activates_new_user_site_and_is_idempotent(cold_site, tmp_path, monkeypatch):
    libraries = tmp_path / "libraries"
    pip_calls = []

    def pip_install(argv):
        assert "--user" in argv
        assert not cold_site.exists()
        pip_calls.append(argv)
        cold_site.mkdir(parents=True)
        _install_probe(libraries)
        # A normal path-only .pth entry demonstrates that a newly enabled
        # site directory is initialized, not just appended to sys.path.
        (cold_site / "libraries.pth").write_text(str(libraries) + "\n", encoding="utf-8")

    monkeypatch.setattr(deps.subprocess, "check_call", pip_install)
    assert deps.missing_required() == [PROBE]
    deps.install()
    deps.ensure_required()
    assert Path(importlib.util.find_spec(PROBE).origin) == libraries / f"{PROBE}.py"
    assert str(cold_site) in sys.path

    deps.install()
    assert len(pip_calls) == 1


def test_install_does_not_reprocess_already_active_site(cold_site, monkeypatch):
    # Python treats this as the same directory. Installing into a
    # still-empty active site should work without processing its .pth again.
    cold_site.mkdir(parents=True)
    sys.path.append(f"{cold_site}{os.sep}.")
    monkeypatch.setattr(deps.subprocess, "check_call", lambda argv: _install_probe(cold_site))
    added = []
    monkeypatch.setattr(site, "addsitedir", added.append)

    deps.install()
    deps.ensure_required()
    deps.install(missing_only=False)
    assert added == []


@pytest.mark.parametrize(
    ("user_install", "user_site_enabled"),
    [(True, False), (True, None), (False, True)],
    ids=["disabled-user-site", "security-disabled-user-site", "non-user-install"],
)
def test_install_respects_user_site_policy(cold_site, monkeypatch, user_install, user_site_enabled):
    monkeypatch.setattr(site, "ENABLE_USER_SITE", user_site_enabled)

    def pip_install(argv):
        assert ("--user" in argv) == user_install
        _install_probe(cold_site)

    monkeypatch.setattr(deps.subprocess, "check_call", pip_install)
    with pytest.raises(WorkbenchError, match=f"Still missing after install: {PROBE}"):
        deps.install(user_install=user_install)
    assert str(cold_site) not in sys.path


def test_failed_pip_does_not_activate_user_site(cold_site, monkeypatch):
    def pip_install(argv):
        _install_probe(cold_site)
        raise subprocess.CalledProcessError(1, argv)

    monkeypatch.setattr(deps.subprocess, "check_call", pip_install)
    with pytest.raises(WorkbenchError, match="pip install failed"):
        deps.install()
    assert str(cold_site) not in sys.path
