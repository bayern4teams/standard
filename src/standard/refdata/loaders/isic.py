"""ISIC Rev.4 and Rev.5 loaders and their crosswalks (10-phase-0.md P0-S07, ISIC rules)."""

from __future__ import annotations

import zipfile
from collections.abc import Callable
from pathlib import Path

from standard.refdata.loaders import (
    LoaderError,
    code_text,
    columns,
    csv_rows,
    csv_text_rows,
    xlsx_rows,
)
from standard.refdata.stage import ConceptRecord, Name, Parsed, XRow

STRUCTURE = {  # source -> (file, verified header)
    "isic4": ("ISIC_Rev_4_english_structure.Txt", ["Code", "Description"]),
    "isic5": ("ISIC_Rev_5_english_structure.csv", ["ISIC Rev 5 Code", "ISIC Rev 5 Title"]),
}
ENCODING = "cp1252"  # the UNSD structure files are not UTF-8 (Rev.5 has byte 0xA0)
NACE_ENCODING = "utf-8-sig"
NOTES_FILE = "ISIC5_Exp_Notes_19_Aug_2026.xlsx"
CORRESPONDENCE_FILE = "ISIC_Rev4_to_ISIC_Rev5_Correspondence_Table-17Jan2025.xlsx"
# `<ISIC code>_<NACE code>` zips of the isic4 release: member name = zip stem + `.txt`; the first
# column is the `from` side.
NACE_ZIPS = {
    "ISIC4_NACE2.zip": (
        "isic4_nace2",
        "isic4",
        "nace2",
        ["ISIC4code", "ISIC4part", "NACE2code", "NACE2part"],
    ),
    "NACE2_ISIC4.zip": (
        "nace2_isic4",
        "nace2",
        "isic4",
        ["NACE2code", "NACE2part", "ISIC4code", "ISIC4part"],
    ),
}
CODE_WIDTH = 4  # a class code; a workbook may store it as a number and lose the leading zero


def parent_of(code: str, section: str | None) -> str | None:
    """Section letter <- 2-digit division <- 3-digit group <- 4-digit class. A division belongs
    to the last section letter above it in the file."""
    if len(code) == 1:
        return None
    if len(code) == 2:
        if section is None:
            raise LoaderError(
                f"division {code} has no section letter above it. Fix: stop and ask the owner; "
                "the file order changed"
            )
        return section
    return code[:-1]


def structure(source: str, folder: Path) -> tuple[list[ConceptRecord], int]:
    """The records of the structure file and its number of data rows."""
    file, header = STRUCTURE[source]
    records: list[ConceptRecord] = []
    section: str | None = None
    rows = csv_rows(folder / file, ENCODING, header)
    for row in rows:
        code, title = row[0].strip(), row[1].strip()
        if code.isalpha():
            section = code
        parent = parent_of(code, section)
        records.append(
            ConceptRecord(
                authority=source,
                external_id=code,
                concept_type=f"{source}_code",
                names=[
                    Name(text=title, lang="en", kind="isic_title"),
                    Name(text=code, kind="isic_code"),
                ],
                parents=[] if parent is None else [parent],
            )
        )
    return records, len(rows)


def clean(text: object) -> str:
    """Notes cells hold the xlsx escape `_x000D_` (a carriage return) as literal text."""
    return str(text or "").replace("_x000D_", "").strip()


def add_notes(records: list[ConceptRecord], folder: Path) -> None:
    """Explanatory notes of ISIC Rev.5 go to `attributes.notes_includes` / `notes_excludes`."""
    rows = xlsx_rows(folder / NOTES_FILE, "ISIC5")
    header = rows[0]
    with_section, includes, excludes = columns(
        header,
        NOTES_FILE,
        "ISIC Rev 5 Code (with Section)",
        "ISIC Rev 5 Includes",
        "ISIC Rev 5 Excludes",
    )
    by_code = {r.external_id: r for r in records}
    for row in rows[1:]:
        key = clean(row[with_section])
        record = by_code.get(key if len(key) == 1 else key[1:])  # 'A01' is division 01
        if record is None:
            continue
        for attribute, cell in (("notes_includes", includes), ("notes_excludes", excludes)):
            if text := clean(row[cell]):
                record.attributes[attribute] = text


def correspondence(folder: Path) -> list[XRow]:
    """Rev.4 -> Rev.5 class pairs. Columns are found by header text; the match type is NULL (the
    "Type of change" column is not a partial/complete flag)."""
    rows = xlsx_rows(folder / CORRESPONDENCE_FILE)
    rev4, rev5 = columns(rows[0], CORRESPONDENCE_FILE, "ISIC Rev. 4 Code", "ISIC Rev. 5 Code")
    pairs = [
        XRow(
            "isic4_isic5",
            "isic4",
            code_text(r[rev4], CODE_WIDTH),
            "isic5",
            code_text(r[rev5], CODE_WIDTH),
        )
        for r in rows[1:]
        if any(v is not None and str(v).strip() for v in r)
    ]
    return list(dict.fromkeys(pairs))


def nace_crosswalks(folder: Path) -> list[XRow]:
    """The two ISIC 4 / NACE 2 tables of the isic4 release. NACE is gated (G-NACE), so these rows
    are deferred until a NACE release is active (#192)."""
    out: list[XRow] = []
    for name, (source_code, left, right, header) in NACE_ZIPS.items():
        member = name.removesuffix(".zip") + ".txt"
        try:
            with zipfile.ZipFile(folder / name) as z:
                text = z.read(member).decode(NACE_ENCODING)
        except (FileNotFoundError, KeyError, zipfile.BadZipFile) as exc:
            raise LoaderError(
                f"{name} is missing or has no {member} ({type(exc).__name__}). Fix: run "
                "`std refdata fetch` again"
            ) from exc
        rows = csv_text_rows(text, member, header)
        out += dict.fromkeys(XRow(source_code, left, r[0], right, r[2]) for r in rows)
    return out


def parse_isic4(folder: Path) -> Parsed:
    records, rows = structure("isic4", folder)
    return Parsed(records=records, crosswalks=nace_crosswalks(folder), rows=rows, expected=rows)


def parse_isic5(folder: Path) -> Parsed:
    records, rows = structure("isic5", folder)
    add_notes(records, folder)
    return Parsed(records=records, crosswalks=correspondence(folder), rows=rows, expected=rows)


PARSERS: dict[str, Callable[[Path], Parsed]] = {"isic4": parse_isic4, "isic5": parse_isic5}
