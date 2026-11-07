"""ISCED-F 2013 loader and the SDMX codelist reader (10-phase-0.md P0-S07, ISCED-F rule, #189)."""

from __future__ import annotations

import re
from pathlib import Path

from lxml import etree

from standard.refdata.loaders import LoaderError
from standard.refdata.stage import ConceptRecord, Name, Parsed

FILE = "ISCEDF13.xml"
NS = {
    "s": "http://www.sdmx.org/resources/sdmxml/schemas/v2_1/structure",
    "c": "http://www.sdmx.org/resources/sdmxml/schemas/v2_1/common",
}
XML_LANG = "{http://www.w3.org/XML/1998/namespace}lang"
STATISTICAL = ("UNK", "OTH", "NSP", "NRP")  # SDMX statistical codes, not fields (#189)
# The files are checksum-verified downloads; the parser still reads no entity and no network.
PARSER = etree.XMLParser(resolve_entities=False, no_network=True)
FIELD = re.compile(r"^F\d{2,4}$")  # F + 2, 3 or 4 digits


def read_codelist(path: Path) -> list[tuple[str, list[tuple[str, str | None]]]]:
    """(id, [(name, lang)]) of every `s:Code` element of an SDMX 2.1 codelist."""
    try:
        root = etree.parse(str(path), PARSER).getroot()
    except (OSError, etree.XMLSyntaxError) as exc:
        raise LoaderError(
            f"{path.name} cannot be read as XML ({exc}). Fix: run `std refdata fetch` again"
        ) from exc
    return [
        (
            code.get("id", ""),
            [(n.text or "", n.get(XML_LANG)) for n in code.findall("c:Name", NS)],
        )
        for code in root.iter(f"{{{NS['s']}}}Code")
    ]


def is_aggregate(code: str, names: list[tuple[str, str | None]]) -> bool:
    """TOTAL, combined codes (`_`), codes ending in NFD/nfd, "not further defined" in the English
    name (reference-data-setup §4.5), and the statistical codes (#189). These are counted in
    `counts.aggregate_code` and not loaded."""
    return (
        code == "TOTAL"
        or code in STATISTICAL
        or "_" in code
        or code.endswith(("NFD", "nfd"))
        or any("not further defined" in text.lower() for text, lang in names if lang == "en")
    )


def parent_of(code: str) -> str | None:
    """Fields are F + 2, 3 or 4 digits; the parent drops the last digit (F06 <- F061 <- F0613)."""
    return code[:-1] if len(code) > 3 else None


def parse(folder: Path) -> Parsed:
    codes = read_codelist(folder / FILE)
    records: list[ConceptRecord] = []
    aggregates: list[str] = []
    for code, names in codes:
        if is_aggregate(code, names):
            aggregates.append(code)
            continue
        if not FIELD.match(code):
            raise LoaderError(
                f"ISCED-F code {code!r} is not F + 2-4 digits. Fix: stop and ask the owner; the "
                "code pattern changed"
            )
        parent = parent_of(code)
        records.append(
            ConceptRecord(
                authority="iscedf2013",
                external_id=code,
                concept_type="iscedf_field",
                names=[Name(text=t, lang=lang, kind="iscedf_name") for t, lang in names]
                + [Name(text=code, kind="iscedf_code")],
                parents=[] if parent is None else [parent],
            )
        )
    return Parsed(
        records=records,
        crosswalks=[],
        rows=len(codes),
        expected=len(codes) - len(aggregates),
        excluded=len(aggregates),
        aggregate_code=len(aggregates),
        # named, so a link to one of them from another authority (ESCO skills, ESCO-6) is counted
        # there instead of failing as a lost code (#261)
        counts={"aggregate_codes": aggregates},
    )


PARSERS = {"iscedf2013": parse}
