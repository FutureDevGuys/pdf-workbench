"""User configuration: persistent defaults for image-page options.

Location: ``~/.config/pdf-workbench/config.json`` (override with the
``PDF_WORKBENCH_CONFIG`` environment variable). Example::

    {"page_size": "a4", "margin_in": 0.5, "dpi": 200, "auto_orient": true}

Unknown keys are ignored; invalid values fall back to the built-in
defaults with a warning rather than breaking the CLI.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Dict

DEFAULTS: Dict = {
    "page_size": "letter",
    "margin_in": 0.25,
    "dpi": 150.0,
    "auto_orient": True,
}

_VALIDATORS = {
    "page_size": lambda v: isinstance(v, str) and v.lower() in
        {"letter", "legal", "tabloid", "a3", "a4", "a5", "auto"},
    "margin_in": lambda v: isinstance(v, (int, float)) and 0 <= v <= 4,
    "dpi": lambda v: isinstance(v, (int, float)) and 18 <= v <= 1200,
    "auto_orient": lambda v: isinstance(v, bool),
}


def config_path() -> Path:
    env = os.environ.get("PDF_WORKBENCH_CONFIG")
    if env:
        return Path(env).expanduser()
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "pdf-workbench" / "config.json"


def load_config() -> Dict:
    """Built-in defaults merged with whatever valid keys the user set."""
    merged = dict(DEFAULTS)
    path = config_path()
    if not path.exists():
        return merged
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(f"Warning: ignoring unreadable config {path}: {exc}", file=sys.stderr)
        return merged
    if not isinstance(data, dict):
        print(f"Warning: config {path} must be a JSON object; ignoring it.",
              file=sys.stderr)
        return merged
    for key, value in data.items():
        check = _VALIDATORS.get(key)
        if check is None:
            continue
        if check(value):
            merged[key] = value.lower() if key == "page_size" else value
        else:
            print(f"Warning: config {path}: invalid value for {key!r}; "
                  f"using default.", file=sys.stderr)
    return merged


def default_image_options():
    """ImageOptions built from the user's configured defaults."""
    from .imaging import ImageOptions
    cfg = load_config()
    return ImageOptions(cfg["page_size"], cfg["margin_in"] * 72,
                        cfg["auto_orient"], float(cfg["dpi"]))
