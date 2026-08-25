"""Audit trail: a CSV next to each built PDF mapping every output page
back to its source file and page. Useful when a packet must be defensible
("where did page 14 come from?")."""
from __future__ import annotations

import csv
import datetime as dt
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence


@dataclass
class AuditRow:
    output_page: int
    source_file: str
    source_page: str
    source_type: str
    rotation: int = 0
    note: str = ""


def write_audit_csv(output_pdf: Path, rows: Sequence[AuditRow], action: str) -> Path:
    audit = output_pdf.with_name(f"{output_pdf.stem}_audit.csv")
    fieldnames = ["timestamp", "action", "output_pdf", "output_page",
                  "source_file", "source_page", "source_type", "rotation", "note"]
    ts = dt.datetime.now().isoformat(timespec="seconds")
    with audit.open("w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow({
                "timestamp": ts,
                "action": action,
                "output_pdf": str(output_pdf.resolve()),
                "output_page": row.output_page,
                "source_file": row.source_file,
                "source_page": row.source_page,
                "source_type": row.source_type,
                "rotation": row.rotation,
                "note": row.note,
            })
    return audit
