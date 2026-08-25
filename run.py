#!/usr/bin/env python3
"""Run PDF Workbench straight from this folder, no installation needed.

    python run.py                 -> interactive menu
    python run.py combine ./docs  -> any CLI command
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from pdfworkbench.cli import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
