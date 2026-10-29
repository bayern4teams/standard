"""Public Suffix List load check (10-phase-0.md P0-S11, PSL rules). Not concepts: the file is
used by `norm.registered_domain`; the load only validates it and records the counts."""

from __future__ import annotations

from pathlib import Path

from standard.refdata.loaders import LoaderError, read_text
from standard.refdata.stage import Parsed

FILE = "public_suffix_list.dat"
ICANN_BEGIN = "// ===BEGIN ICANN DOMAINS==="
SECTIONS = {
    ICANN_BEGIN: "icann_rules",
    "// ===END ICANN DOMAINS===": None,
    "// ===BEGIN PRIVATE DOMAINS===": "private_rules",
    "// ===END PRIVATE DOMAINS===": None,
}


def parse(folder: Path) -> Parsed:
    lines = [ln.strip() for ln in read_text(folder / FILE, "utf-8").splitlines()]
    if ICANN_BEGIN not in lines:
        raise LoaderError(
            f"{FILE} has no line {ICANN_BEGIN!r}. Fix: stop and ask the owner; the file format "
            "changed"
        )
    counts = {"icann_rules": 0, "private_rules": 0}
    section: str | None = None
    for line in lines:
        if line in SECTIONS:
            section = SECTIONS[line]
        elif section and line and not line.startswith("//"):
            counts[section] += 1
    rules = sum(counts.values())
    return Parsed(records=[], crosswalks=[], rows=rules, expected=0, excluded=rules, counts=counts)


PARSERS = {"psl": parse}
