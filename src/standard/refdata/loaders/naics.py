"""NAICS 2022 loader, its NAICS 2017 chain concepts and two crosswalks (10-phase-0.md P0-S07,
NAICS rules, #115, #124, #190, #193, #197)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from standard.refdata.loaders import LoaderError, code_text, columns, xlsx_rows
from standard.refdata.stage import ConceptRecord, Name, Parsed, XRow

# Titles come from the Codes file: the Descriptions file's titles end in a stray `T`.
CODES_FILE = "2-6 digit_2022_Codes.xlsx"
INDEX_FILE = "2022_NAICS_Index_File.xlsx"
CONCORDANCE_FILE = "2022_to_2017_NAICS.xlsx"
ISIC_FILE = "2017_NAICS_to_ISIC_4.xlsx"
CROSS_REFERENCE = "******"  # index rows "… -- see …": no concept to carry them (#190)
SECTORS = {  # a 2-digit prefix inside a range sector maps to the sector (#197)
    **dict.fromkeys(("31", "32", "33"), "31-33"),
    **dict.fromkeys(("44", "45"), "44-45"),
    **dict.fromkeys(("48", "49"), "48-49"),
}
GROUP_LINK = "isic group level link"  # Notes text of the rows whose ISIC code is a 3-digit group
HEADER_SEARCH_ROWS = 10  # the concordance has title rows above its header


def parent_of(code: str) -> str | None:
    """The code minus its last digit; a 2-digit sector and a range sector (`31-33`) have none."""
    if len(code) <= 2 or "-" in code:
        return None
    prefix = code[:-1]
    return SECTORS.get(prefix, prefix)


def data(rows: list[tuple[Any, ...]]) -> list[tuple[Any, ...]]:
    """Rows that hold any value."""
    return [r for r in rows if any(v is not None and str(v).strip() for v in r)]


def record(authority: str, code: str, title: str, parent: str | None) -> ConceptRecord:
    return ConceptRecord(
        authority=authority,
        external_id=code,
        concept_type=f"{authority}_code",
        names=[Name(text=title, lang="en", kind="naics_title"), Name(text=code, kind="naics_code")],
        parents=[] if parent is None else [parent],
    )


def read_codes(folder: Path) -> tuple[list[ConceptRecord], int]:
    sheet = xlsx_rows(folder / CODES_FILE)
    code_col, title_col = columns(sheet[0], CODES_FILE, "2022 NAICS US Code", "2022 NAICS US Title")
    rows = [r for r in data(sheet[1:]) if r[code_col] is not None]
    records = [
        record(
            "naics2022",
            code_text(r[code_col]),
            str(r[title_col]).strip(),
            parent_of(code_text(r[code_col])),
        )
        for r in rows
    ]
    return records, len(rows)


def add_index(by_code: dict[str, ConceptRecord], folder: Path) -> tuple[int, int]:
    """Index entries become names of kind `naics_index` (untrusted, #115). Returns the number of
    data rows and the number excluded: empty descriptions, and `******` cross-references (#190)."""
    sheet = xlsx_rows(folder / INDEX_FILE)
    code_col, text_col = columns(sheet[0], INDEX_FILE, "NAICS22", "INDEX ITEM DESCRIPTION")
    rows = data(sheet[1:])
    excluded = 0
    for r in rows:
        text, code = str(r[text_col] or "").strip(), code_text(r[code_col])
        if not text or code == CROSS_REFERENCE:
            excluded += 1
        elif code in by_code:
            by_code[code].names.append(Name(text=text, lang="en", kind="naics_index"))
        else:
            raise LoaderError(
                f"{INDEX_FILE} has an entry for code {code!r} that {CODES_FILE} lacks. Fix: stop "
                "and ask the owner; the two files disagree"
            )
    return len(rows), excluded


def concordance(folder: Path) -> tuple[list[ConceptRecord], list[XRow]]:
    """The 2017 side of the 2022 -> 2017 concordance: concepts that only carry the chain (#124),
    named by the 2017 title column, and the pairs."""
    sheet = xlsx_rows(folder / CONCORDANCE_FILE)
    start = next(
        (i for i, row in enumerate(sheet[:HEADER_SEARCH_ROWS]) if "2022 NAICS Code" in row), None
    )
    if start is None:
        raise LoaderError(
            f"{CONCORDANCE_FILE} has no header row with '2022 NAICS Code' in its first "
            f"{HEADER_SEARCH_ROWS} rows. Fix: stop and ask the owner; the file format changed"
        )
    header = sheet[start]
    c22, c17, t17 = columns(
        header, CONCORDANCE_FILE, "2022 NAICS Code", "2017 NAICS Code", "2017 NAICS Title*"
    )
    titles: dict[str, str] = {}
    pairs: list[tuple[str, str]] = []
    for r in data(sheet[start + 1 :]):
        old = code_text(r[c17])
        titles.setdefault(old, str(r[t17] or "").strip())
        pairs.append((code_text(r[c22]), old))
    chain = [record("naics2017", code, title, None) for code, title in titles.items()]
    rows = [XRow("naics2022_naics2017", "naics2022", a, "naics2017", b) for a, b in pairs]
    return chain, list(dict.fromkeys(rows))


def naics_isic(folder: Path) -> tuple[list[XRow], int]:
    """NAICS 2017 -> ISIC Rev.4 pairs, and the rows with NAICS code `0` ("Multiple NAICS
    industries"), a documented exclusion (#193). The workbook stores ISIC codes as numbers and
    loses their leading zeros; a row whose Notes say "ISIC group level link" names a 3-digit group,
    every other row a 4-digit class."""
    sheet = xlsx_rows(folder / ISIC_FILE)
    naics, isic, notes = columns(sheet[0], ISIC_FILE, "2017 NAICS US", "ISIC 4.0", "Notes*")
    pairs: list[tuple[str, str]] = []
    excluded = 0
    for r in data(sheet[1:]):
        code = code_text(r[naics])
        if code == "0":
            excluded += 1
            continue
        width = 3 if GROUP_LINK in str(r[notes]).casefold() else 4
        pairs.append((code, code_text(r[isic], width)))
    rows = [XRow("naics2017_isic4", "naics2017", a, "isic4", b) for a, b in pairs]
    return list(dict.fromkeys(rows)), excluded


def parse(folder: Path) -> Parsed:
    records, code_rows = read_codes(folder)
    index_rows, excluded = add_index({r.external_id: r for r in records}, folder)
    chain, pairs_2017 = concordance(folder)
    isic_pairs, no_match = naics_isic(folder)
    return Parsed(
        records=records + chain,
        crosswalks=pairs_2017 + isic_pairs,
        rows=code_rows + index_rows,
        expected=code_rows + len(chain),
        excluded=excluded + no_match,
    )


PARSERS = {"naics2022": parse}
