"""CIP 2020 loader and the CIP -> SOC crosswalk (10-phase-0.md P0-S07, CIP rules, #188)."""

from __future__ import annotations

import re
from pathlib import Path

from standard.refdata.loaders import LoaderError, columns, csv_dicts, xlsx_rows
from standard.refdata.stage import ConceptRecord, Name, Parsed, Rel

FILE = "CIPCode2020.csv"
ENCODING = "utf-8-sig"  # drops a byte-order mark
HEADER = [
    "CIPFamily",
    "CIPCode",
    "Action",
    "TextChange",
    "CIPTitle",
    "CIPDefinition",
    "CrossReferences",
    "Examples",
]
CROSSWALK_FILE = "CIP2020_SOC2018_Crosswalk.xlsx"
SHEET = "CIP-SOC"
NO_MATCH = "99.9999"  # the CIP code the crosswalk gives to SOC codes without a CIP match
# `Action` values (#188). `Deleted` and `Moved from` rows are old codes; `Moved to` rows are the
# live new codes. Any other value means stop and ask.
ACTIONS = {"No substantive changes", "New", "Moved from", "Moved to", "Deleted"}
DEPRECATED = {"Deleted", "Moved from"}
MOVED = re.compile(r"Moved from (\S+) to (\S+)")


def unwrap(value: str) -> str:
    """The file writes codes as `="01.0000"` so that a spreadsheet keeps the zeros."""
    return value[2:-1] if value.startswith('="') and value.endswith('"') else value


def parent_of(code: str) -> str | None:
    """2 digits <- 4 digits (`NN.NN`) <- 6 digits (`NN.NNNN`)."""
    if len(code) not in (2, 5, 7):
        raise LoaderError(
            f"CIP code {code!r} is not NN, NN.NN or NN.NNNN. Fix: stop and ask the owner"
        )
    return None if len(code) == 2 else code[:-2] if len(code) == 7 else code[:2]


def parse(folder: Path) -> Parsed:
    rows = csv_dicts(folder / FILE, ENCODING, HEADER)
    records: list[ConceptRecord] = []
    for raw in rows:
        row = {key: unwrap(value) for key, value in raw.items()}
        code, action = row["CIPCode"], row["Action"]
        if action not in ACTIONS:
            raise LoaderError(
                f"CIP {code} has Action {action!r}, not one of {sorted(ACTIONS)}. Fix: stop and "
                "ask the owner; the file format changed"
            )
        parent = parent_of(code)
        title = row["CIPTitle"].strip()
        moved = MOVED.search(row["CIPDefinition"]) if action == "Moved from" else None
        records.append(
            ConceptRecord(
                authority="cip2020",
                external_id=code,
                concept_type="cip_code",
                status="deprecated" if action in DEPRECATED else "active",
                replaced_by=moved[2] if moved else None,
                names=[
                    Name(text=title.removesuffix("."), lang="en", kind="cip_title"),
                    Name(text=code, kind="cip_code"),
                ],
                parents=[] if parent is None else [parent],
            )
        )
    excluded = add_soc(records, folder)
    return Parsed(
        records=records, crosswalks=[], rows=len(rows), expected=len(rows), excluded=excluded
    )


def add_soc(records: list[ConceptRecord], folder: Path) -> int:
    """CIP -> SOC pairs become `Rel(major_occupation)` on the CIP record, never an attach (the
    entity types differ). O*NET is not loaded yet, so the target is the 6-digit SOC code of the
    file; the later step that seeds relations resolves it to the O*NET-SOC occupations whose code
    starts with it (`15-1252` -> `15-1252.00`). Returns the rows excluded for having no CIP
    match."""
    sheet = xlsx_rows(folder / CROSSWALK_FILE, SHEET)
    cip, soc = columns(sheet[0], CROSSWALK_FILE, "CIP2020Code", "SOC2018Code")
    by_code = {r.external_id: r for r in records}
    excluded = 0
    for row in sheet[1:]:
        if not any(v is not None and str(v).strip() for v in row):
            continue
        code, soc_code = str(row[cip]).strip(), str(row[soc]).strip()
        if code == NO_MATCH:
            excluded += 1
            continue
        record = by_code.get(code)
        if record is None:
            raise LoaderError(
                f"{CROSSWALK_FILE} has CIP code {code!r} that {FILE} lacks. Fix: stop and ask "
                "the owner; the two files disagree"
            )
        rel = Rel(type="major_occupation", target_authority="onet", target_external_id=soc_code)
        if rel not in record.relations:
            record.relations.append(rel)
    return excluded


PARSERS = {"cip2020": parse}
