"""Audit trail: a CSV next to each built PDF mapping every output page
back to its source file and page. Useful when a packet must be defensible
("where did page 14 come from?")."""
from __future__ import annotations

import csv
import datetime as dt
import os
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator, Sequence, TextIO, Tuple

from .errors import WorkbenchError
from .utils import numbered_output_paths


@dataclass
class AuditRow:
    output_page: int
    source_file: str
    source_page: str
    source_type: str
    rotation: int = 0
    note: str = ""


@contextmanager
def _new_audit(path: Path) -> Iterator[Tuple[Path, TextIO]]:
    """Reserve an unused record, independently of the primary PDF overwrite policy."""
    for candidate in numbered_output_paths(path):
        try:
            stream = candidate.open("x", newline="", encoding="utf-8-sig")
        except FileExistsError:
            continue
        owned = None
        try:
            with stream:
                owned = os.fstat(stream.fileno())
                yield candidate, stream
        except BaseException:
            with suppress(OSError):
                if owned is not None and os.path.samestat(owned, candidate.lstat()):
                    candidate.unlink()
            raise
        return
    raise WorkbenchError(f"Could not find an unused output name for {path}")


def write_audit_csv(output_pdf: Path, rows: Sequence[AuditRow], action: str) -> Path:
    requested = output_pdf.with_name(f"{output_pdf.stem}_audit.csv")
    output_path = str(output_pdf.resolve())
    fieldnames = ["timestamp", "action", "output_pdf", "output_page",
                  "source_file", "source_page", "source_type", "rotation", "note"]
    ts = dt.datetime.now().isoformat(timespec="seconds")
    with _new_audit(requested) as (audit, fh):
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow({
                "timestamp": ts,
                "action": action,
                "output_pdf": output_path,
                "output_page": row.output_page,
                "source_file": row.source_file,
                "source_page": row.source_page,
                "source_type": row.source_type,
                "rotation": row.rotation,
                "note": row.note,
            })
    return audit
