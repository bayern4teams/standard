"""Vocabulary loader (10-phase-0.md P0-S12, gate G-VOCAB): the owner-approved list of seniority,
job-function and employment-type concepts (#291 owner 2026-12-03 Q3: third axis), a YAML file
with a top-level list of items

    {id, kind: seniority|job_function|employment_type, label_en, definition,
     aliases: [{text, lang}], maps_to: [{authority, external_id}]}

`std vocab load` copies the approved file into a release folder (`vocab.py`) and this loader reads
it. A concept's `external_id` is the item `id`, its `concept_type` the `kind`; names are
`(label_en, 'en', vocab_label)` and `(alias.text, alias.lang, vocab_alias)`; the definition is
`attributes["definition"]`; each `maps_to` target is a crosswalk row `std_vocab_maps_to`.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from standard.refdata.loaders import LoaderError
from standard.refdata.stage import ConceptRecord, Name, Parsed, XRow

AUTHORITY = "std_vocab"
FILE = "vocabulary.yaml"
CROSSWALK = "std_vocab_maps_to"
# Closed set (#291 owner 2026-12-03 Q3 + T12): no fourth kind without an owner decision.
KINDS = ("seniority", "job_function", "employment_type")
FIX = "Fix: correct the list and have the owner approve the new file with `std vocab approve`"


def text(item: dict[str, Any], key: str, where: str) -> str:
    value = item.get(key)
    if not isinstance(value, str) or not value.strip():
        raise LoaderError(f"{where} has no text for {key!r}. {FIX}")
    return value


def pairs(
    item: dict[str, Any], key: str, fields: tuple[str, str], where: str
) -> list[tuple[str, str]]:
    """The entries of `aliases` or `maps_to` as (first field, second field)."""
    entries = item.get(key) or []
    if not isinstance(entries, list) or not all(isinstance(e, dict) for e in entries):
        raise LoaderError(
            f"{where} has {key!r} that is not a list of {{{', '.join(fields)}}}. {FIX}"
        )
    return [
        (text(e, fields[0], f"{where} {key}"), text(e, fields[1], f"{where} {key}"))
        for e in entries
    ]


def parse(folder: Path) -> Parsed:
    files = sorted(folder.glob("*.yaml"))
    if [f.name for f in files] != [FILE]:
        raise LoaderError(
            f"{folder.name} must hold {FILE}, it has {[f.name for f in files]}. Fix: load the "
            "list with `std vocab load --file F`"
        )
    try:
        items = yaml.safe_load(files[0].read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise LoaderError(f"{FILE} is not valid YAML ({exc}). {FIX}") from exc
    if not isinstance(items, list) or not items:
        raise LoaderError(f"{FILE} must be a non-empty top-level list of items. {FIX}")
    records: list[ConceptRecord] = []
    crosswalks: list[XRow] = []
    seen: set[str] = set()
    for n, item in enumerate(items, 1):
        if not isinstance(item, dict):
            raise LoaderError(f"item {n} of {FILE} is not a mapping. {FIX}")
        item_id = text(item, "id", f"item {n}")
        where = f"item {item_id!r}"
        if item_id in seen:
            raise LoaderError(f"{FILE} has the id {item_id!r} twice. {FIX}")
        seen.add(item_id)
        kind = text(item, "kind", where)
        if kind not in KINDS:
            raise LoaderError(f"{where} has kind {kind!r}, not one of {KINDS}. {FIX}")
        names = [
            Name.model_construct(text=text(item, "label_en", where), lang="en", kind="vocab_label")
        ]
        names += [
            Name.model_construct(text=t, lang=lang, kind="vocab_alias")
            for t, lang in pairs(item, "aliases", ("text", "lang"), where)
        ]
        crosswalks += [
            XRow(CROSSWALK, AUTHORITY, item_id, authority, external_id)
            for authority, external_id in pairs(
                item, "maps_to", ("authority", "external_id"), where
            )
        ]
        records.append(
            ConceptRecord.model_construct(
                authority=AUTHORITY,
                external_id=item_id,
                concept_type=kind,
                status="active",
                replaced_by=None,
                names=names,
                parents=[],
                relations=[],
                attributes={"definition": text(item, "definition", where)},
                flags=[],
            )
        )
    return Parsed(records=records, crosswalks=crosswalks, rows=len(items), expected=len(items))


PARSERS = {AUTHORITY: parse}
