"""ISCED 2011 loader (10-phase-0.md P0-S07, ISCED 2011 rule, #194)."""

from __future__ import annotations

from pathlib import Path

from standard.refdata.loaders.iscedf import is_aggregate, read_codelist
from standard.refdata.stage import ConceptRecord, Name, Parsed

FILE = "ISCED11.xml"


def parse(folder: Path) -> Parsed:
    """The same parser as ISCED-F. The levels are flat: codes such as `ED3SW` or `ED34_44` have no
    parent derived from their length. Aggregate codes are flagged by the ISCED-F rule."""
    codes = read_codelist(folder / FILE)
    records = [
        ConceptRecord(
            authority="isced2011",
            external_id=code,
            concept_type="isced_level",
            names=[Name(text=t, lang=lang, kind="isced_name") for t, lang in names]
            + [Name(text=code, kind="isced_code")],
        )
        for code, names in codes
        if not is_aggregate(code, names)
    ]
    aggregates = len(codes) - len(records)
    return Parsed(
        records=records,
        crosswalks=[],
        rows=len(codes),
        expected=len(codes) - aggregates,
        excluded=aggregates,
        aggregate_code=aggregates,
    )


PARSERS = {"isced2011": parse}
