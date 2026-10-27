"""ISCO-08 loader (10-phase-0.md P0-S07, ISCO-08 rule, #187)."""

from __future__ import annotations

from pathlib import Path

from standard.refdata.loaders import csv_dicts
from standard.refdata.stage import ConceptRecord, Name, Parsed

FILE = "ISCO-08 EN.csv"
ENCODING = "cp1252"  # byte 0x92 is a right single quote
# Verified header (the plan). The file is Windows-1252: byte 0x92 is a right single quote.
HEADER = [
    "ISCO_version",
    "major",
    "major_label",
    "sub_major",
    "sub_major_label",
    "minor",
    "minor_label",
    "unit",
    "description",
]
# (code column, label column, code width). The file drops the leading zero of the armed-forces
# codes (`1` for sub-major `01`); the width of the level restores it (#187).
LEVELS = (
    ("major", "major_label", 1),
    ("sub_major", "sub_major_label", 2),
    ("minor", "minor_label", 3),
    ("unit", "description", 4),
)


def parse(folder: Path) -> Parsed:
    all_rows = csv_dicts(folder / FILE, ENCODING, HEADER)
    # The file also holds ISCO-88, -68 and -58; this authority is ISCO-08 only.
    rows = [r for r in all_rows if r["ISCO_version"] == "ISCO-08"]
    found: dict[str, tuple[str, str | None]] = {}  # code -> (label, parent code)
    for row in rows:
        parent = None
        for code_col, label_col, width in LEVELS:
            code = row[code_col].strip().zfill(width)
            found.setdefault(code, (row[label_col].strip(), parent))
            parent = code
    records = [
        ConceptRecord(
            authority="isco08",
            external_id=code,
            concept_type="isco_group",
            names=[
                Name(text=label, lang="en", kind="isco_title"),
                Name(text=code, kind="isco_code"),
            ],
            parents=[] if parent is None else [parent],
        )
        for code, (label, parent) in found.items()
    ]
    expected = sum(
        len({r[code_col].strip().zfill(width) for r in rows}) for code_col, _, width in LEVELS
    )
    return Parsed(
        records=records,
        crosswalks=[],
        rows=len(all_rows),
        expected=expected,
        excluded=len(all_rows) - len(rows),
    )


PARSERS = {"isco08": parse}
