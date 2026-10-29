"""linguist loader (10-phase-0.md P0-S11, linguist rules, #125)."""

from __future__ import annotations

from pathlib import Path

import yaml

from standard.refdata.loaders import LoaderError, read_text
from standard.refdata.stage import ConceptRecord, Name, Parsed

FILE = "languages.yml"
TYPES = ("programming", "markup", "data", "prose")


def parse(folder: Path) -> Parsed:
    data = yaml.safe_load(read_text(folder / FILE, "utf-8"))
    if not isinstance(data, dict) or not data:
        raise LoaderError(
            f"{FILE} is not a mapping of language name to mapping. Fix: stop and ask the owner; "
            "the file format changed"
        )
    records: list[ConceptRecord] = []
    for key, value in data.items():
        aliases = value.get("aliases", []) if isinstance(value, dict) else None
        kind = value.get("type") if isinstance(value, dict) else None
        if (
            not isinstance(key, str)
            or kind not in TYPES
            or not (isinstance(aliases, list) and all(isinstance(a, str) for a in aliases))
        ):
            raise LoaderError(
                f"{FILE}: the entry {key!r} has no `type` of {list(TYPES)} or its `aliases` are "
                "not a list of text. Fix: stop and ask the owner; the file format changed"
            )
        # `extensions` are not names (plan); `aliases` are trusted names (#125).
        records.append(
            ConceptRecord(
                authority="linguist",
                external_id=key,
                concept_type="linguist_language",
                names=[Name(text=key, kind="linguist_name")]
                + [Name(text=a, kind="linguist_alias") for a in dict.fromkeys(aliases)],
                attributes={"type": kind},
            )
        )
    return Parsed(records=records, crosswalks=[], rows=len(data), expected=len(data))


PARSERS = {"linguist": parse}
