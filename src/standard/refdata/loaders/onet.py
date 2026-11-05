"""O*NET loader and the crosswalks `esco_onet` and `isco08_onet` (10-phase-0.md P0-S08)."""

from __future__ import annotations

import hashlib
import re
import zipfile
from collections import defaultdict
from pathlib import Path

from standard.norm import norm_value
from standard.refdata.loaders import LoaderError, code_text, columns, csv_text_rows, xlsx_rows
from standard.refdata.stage import ConceptRecord, Name, Parsed, XRow

ZIP = "db_31_0_csv.zip"
ENCODING = "utf-8-sig"
SOC = "O*NET-SOC Code"
HEADERS = {  # file -> header, verified 2026-10-20 (the plan)
    "occupation_data.csv": [SOC, "Title", "Description"],
    "job_titles.csv": [SOC, "Title", "Job Title", "Short Title", "Source(s)"],
    "sample_of_reported_titles.csv": [
        SOC,
        "Title",
        "Reported Job Title",
        "Shown in My Next Move",
    ],
    "software_skills.csv": [
        SOC,
        "Title",
        "Workplace Example",
        "Element ID",
        "Element Name",
        "Hot Technology",
        "In Demand",
    ],
}
# (file, column, name kind) of the names an occupation gets besides its title
OCCUPATION_NAMES = (
    ("job_titles.csv", "Job Title", "onet_alt_title"),
    ("job_titles.csv", "Short Title", "onet_short_title"),  # empty cells are dropped
    ("sample_of_reported_titles.csv", "Reported Job Title", "onet_reported_title"),  # untrusted
)
CROSSWALK_FILE = "ESCO_to_ONET-SOC.xlsx"
CROSSWALK_HEADER_ROW = 4  # rows 1-2 are titles
ISCO_CODE = re.compile(r"^[0-9]{1,4}$")  # no dot: ISCO-08 (#260); not \d (full-width digits)


def read_zip(folder: Path) -> dict[str, list[dict[str, str]]]:
    """The four CSV files of `db_31_0_csv.zip` as rows, each checked against its verified header."""
    out = {}
    with zipfile.ZipFile(folder / ZIP) as z:
        for name, header in HEADERS.items():
            members = [m for m in z.namelist() if m.rsplit("/", 1)[-1] == name]
            if len(members) != 1:
                raise LoaderError(
                    f"{ZIP} has {len(members)} members named {name}, not 1. Fix: stop and ask "
                    "the owner; the file format changed"
                )
            rows = csv_text_rows(z.read(members[0]).decode(ENCODING), name, header)
            out[name] = [dict(zip(header, row, strict=True)) for row in rows]
    return out


def occupations(files: dict[str, list[dict[str, str]]]) -> dict[str, ConceptRecord]:
    titles = files["occupation_data.csv"]
    found = {
        row[SOC]: ConceptRecord(
            authority="onet",
            external_id=row[SOC],
            concept_type="onet_occupation",
            names=[Name(text=row["Title"].strip(), lang="en", kind="onet_title")],
        )
        for row in titles
    }
    extra: dict[str, dict[tuple[str, str], None]] = defaultdict(dict)
    for file, column, kind in OCCUPATION_NAMES:
        for row in files[file]:
            if row[SOC] not in found:
                raise LoaderError(
                    f"{file} has the code {row[SOC]}, which occupation_data.csv lacks. Fix: stop "
                    "and ask the owner; the file format changed"
                )
            if text := row[column].strip():
                extra[row[SOC]][(kind, text)] = None
    for code, pairs in extra.items():
        found[code].names += [Name(text=t, lang="en", kind=k) for k, t in pairs]
    return found


def software(files: dict[str, list[dict[str, str]]]) -> list[ConceptRecord]:
    """One concept per distinct Workplace Example; its element ID and name pairs are attributes."""
    elements: dict[str, dict[tuple[str, str], None]] = defaultdict(dict)
    for row in files["software_skills.csv"]:
        elements[row["Workplace Example"]][(row["Element ID"], row["Element Name"])] = None
    return [
        ConceptRecord(
            authority="onet",
            external_id=hashlib.sha1(
                norm_value(example).encode(), usedforsecurity=False
            ).hexdigest()[:16],
            concept_type="onet_software",
            names=[Name(text=example.strip(), kind="onet_software_name")],
            attributes={
                "element_ids": [i for i, _ in pairs],
                "element_names": [n for _, n in pairs],
            },
        )
        for example, pairs in elements.items()
    ]


def crosswalks(folder: Path) -> tuple[list[XRow], int]:
    """The crosswalk rows of `ESCO_to_ONET-SOC.xlsx` and the number of rows with no code (the
    trailer note, reported). A code without a dot (1-4 digits) is an ISCO-08 code, any other an ESCO
    occupation `code` (#202, #260). The match type stays NULL: the file has no such column."""
    rows = xlsx_rows(folder / CROSSWALK_FILE)
    if len(rows) < CROSSWALK_HEADER_ROW:
        raise LoaderError(
            f"{CROSSWALK_FILE} has {len(rows)} rows, fewer than its header row "
            f"{CROSSWALK_HEADER_ROW}. Fix: stop and ask the owner; the file format changed"
        )
    esco, onet = columns(
        rows[CROSSWALK_HEADER_ROW - 1], CROSSWALK_FILE, "ESCO/ISCO Code", "O*NET-SOC 2019 Code"
    )
    out: dict[XRow, None] = {}
    empty = 0
    for row in rows[CROSSWALK_HEADER_ROW:]:
        if not any(v is not None and str(v).strip() for v in row):
            continue
        code, soc = (code_text(row[i]) if row[i] is not None else "" for i in (esco, onet))
        if not code:
            empty += 1
        elif ISCO_CODE.match(code):
            out[XRow("isco08_onet", "isco08", code, "onet", soc)] = None
        else:
            out[XRow("esco_onet", "esco", code, "onet", soc, from_by="esco_code")] = None
    return list(out), empty


def parse(folder: Path) -> Parsed:
    files = read_zip(folder)
    found = occupations(files)
    examples = software(files)
    rows = crosswalks(folder)
    return Parsed(
        records=[*found.values(), *examples],
        crosswalks=rows[0],
        rows=len(files["occupation_data.csv"]) + len(files["software_skills.csv"]),
        # one occupation per row, one software concept per distinct example
        expected=len(files["occupation_data.csv"])
        + len({r["Workplace Example"] for r in files["software_skills.csv"]}),
        empty_code=rows[1],
    )


PARSERS = {"onet": parse}
