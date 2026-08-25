"""Dependency checking and self-service installation.

PDF Workbench can run straight from a source checkout on machines where
users cannot freely install software. This module lets the CLI and menu
diagnose missing packages and install them with pip on demand.
"""
from __future__ import annotations

import importlib
import importlib.util
import subprocess
import sys
from typing import Dict, List

from .errors import WorkbenchError

REQUIRED: Dict[str, str] = {
    "pypdf": "pypdf[crypto]>=4.0",
    "PIL": "Pillow>=10.0",
    "reportlab": "reportlab>=4.0",
}
# module name -> (pip spec, what it unlocks)
OPTIONAL: Dict[str, tuple] = {
    "pypdfium2": ("pypdfium2>=4.0", "PDF page rendering (pdf-to-images)"),
}

DISPLAY_NAMES = {"PIL": "Pillow"}


def _installed(module: str) -> bool:
    try:
        return importlib.util.find_spec(module) is not None
    except (ImportError, ValueError):
        return False


def missing_required() -> List[str]:
    return [m for m in REQUIRED if not _installed(m)]


def missing_optional() -> List[str]:
    return [m for m in OPTIONAL if not _installed(m)]


def status_text() -> str:
    lines = ["PDF Workbench requirements", "=" * 26]
    for module in REQUIRED:
        name = DISPLAY_NAMES.get(module, module)
        lines.append(f"{name:<12} {'MISSING' if not _installed(module) else 'OK'}")
    for module, (_spec, feature) in OPTIONAL.items():
        state = "OK" if _installed(module) else f"not installed (optional: {feature})"
        lines.append(f"{module:<12} {state}")
    lines.append(f"Python: {sys.executable}")
    missing = missing_required()
    if missing:
        specs = " ".join(REQUIRED[m] for m in missing)
        lines.append("")
        lines.append("Install missing packages with:")
        lines.append(f'    {sys.executable} -m pip install --user {specs}')
    return "\n".join(lines)


def install(missing_only: bool = True, upgrade: bool = False,
            user_install: bool = True, include_optional: bool = False) -> None:
    """Run pip to install requirements. Raises WorkbenchError on failure."""
    targets = missing_required() if missing_only else list(REQUIRED)
    if upgrade and not targets:
        targets = list(REQUIRED)
    specs = [REQUIRED[m] for m in targets]
    if include_optional:
        specs.extend(spec for m, (spec, _f) in OPTIONAL.items()
                     if not missing_only or not _installed(m))
    if not specs:
        print("All requirements are already installed.")
        return
    cmd = [sys.executable, "-m", "pip", "install"]
    if user_install:
        cmd.append("--user")
    if upgrade:
        cmd.append("--upgrade")
    cmd.extend(specs)
    print("Running:\n    " + " ".join(cmd))
    try:
        subprocess.check_call(cmd)
    except subprocess.CalledProcessError as exc:
        raise WorkbenchError(
            "pip install failed. Try the command above manually, or ask IT "
            "to install: " + ", ".join(specs)) from exc
    importlib.invalidate_caches()
    remaining = missing_required()
    if remaining:
        raise WorkbenchError("Still missing after install: " + ", ".join(remaining))
    print("Requirements are installed and ready.")


def ensure_required() -> None:
    """Raise a friendly error if any required package is missing."""
    missing = missing_required()
    if missing:
        names = ", ".join(DISPLAY_NAMES.get(m, m) for m in missing)
        raise WorkbenchError(
            f"Missing required packages: {names}.\n"
            f"Run 'pdf-workbench deps --install', choose the requirements "
            f"option in the menu, or run:\n"
            f"    {sys.executable} -m pip install --user "
            + " ".join(REQUIRED[m] for m in missing))
