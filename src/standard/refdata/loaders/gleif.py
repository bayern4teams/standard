"""GLEIF LEI loader (10-phase-0.md P0-S09): the golden-copy `lei2` and `rr` CSV zips of one release.

`lei2` has 3.5M rows and several GB of text, so the loader streams: `parse` returns a `Parsed`
with a record stream (see `stage.Parsed.stream`) that reads the zip member with `csv.reader`. The
smaller `rr` file (relationships, ~0.5M rows) is read first and kept in memory by child LEI.
"""

from __future__ import annotations

import csv
import io
import re
import zipfile
from collections.abc import Generator, Iterator
from pathlib import Path

from standard.refdata.loaders import LoaderError, columns
from standard.refdata.stage import ConceptRecord, Delta, Name, Parsed, Rel

AUTHORITY = "gleif"
OTHER = "Entity.OtherEntityNames.OtherEntityName"
TRANSLIT = "Entity.TransliteratedOtherEntityNames.TransliteratedOtherEntityName"
RR_TYPE = "Relationship.RelationshipType"
RR_STATUS = "Relationship.RelationshipStatus"
RR_NODES = ("Relationship.StartNode.NodeID", "Relationship.EndNode.NodeID")  # child, parent
PARENT_TYPE = "IS_DIRECTLY_CONSOLIDATED_BY"
DEPRECATED = ("RETIRED", "ANNULLED", "DUPLICATE", "MERGED")
# The successor column of the golden copy (LEI-CDF 3.1 CSV export, "GC Export Breaking
# Changes"): an LEI-CDF 3.0 file has none, so it is optional (decision 14 reads it for the
# `MERGED` suggestion, `refdata/merge_suggest.py::gleif_merged`).
SUCCESSOR = "Entity.SuccessorEntity.1.SuccessorLEI"


def csv_rows(folder: Path, part: str) -> Iterator[list[str]]:
    """The rows (header first) of the CSV member of the `*-<part>-*.zip` golden-copy file, UTF-8
    (a BOM is dropped), streamed. Blank lines are skipped."""
    found = sorted(p for p in folder.glob("*.zip") if f"-{part}-" in p.name)
    if len(found) != 1:
        raise LoaderError(
            f"{folder.name} must hold one `*-{part}-*.zip` golden-copy file, it has "
            f"{[p.name for p in found]}. Fix: run `std refdata fetch` again"
        )
    with zipfile.ZipFile(found[0]) as zf:
        members = [i for i in zf.infolist() if not i.is_dir()]
        if len(members) != 1 or not members[0].filename.endswith(".csv"):
            raise LoaderError(
                f"{found[0].name} must hold one CSV member, it has "
                f"{[m.filename for m in members]}. Fix: stop and ask the owner; the file format "
                "changed"
            )
        with io.TextIOWrapper(zf.open(members[0]), encoding="utf-8-sig", newline="") as text:
            yield from (row for row in csv.reader(text) if row)


def relationships(folder: Path) -> dict[str, tuple[list[str], dict[str, list[str]]]]:
    """child LEI -> (parent LEIs, {attribute key: the other LEIs}). An `ACTIVE`
    IS_DIRECTLY_CONSOLIDATED_BY row gives a parent; any other row, INACTIVE included, is kept
    on the child as `rr_<type>`, a list of the other LEIs (#258, lead default 2026-11-08).
    ponytail: the status of a kept row is not stored; upgrade path: a status key per row."""
    rows = csv_rows(folder, "rr")
    header = next(rows, None)
    if header is None:
        raise LoaderError("the rr file is empty. Fix: run `std refdata fetch` again")
    kind, status, child, parent = columns(header, "rr", RR_TYPE, RR_STATUS, *RR_NODES)
    found: dict[str, tuple[list[str], dict[str, list[str]]]] = {}
    for row in rows:
        parents, kept = found.setdefault(row[child], ([], {}))
        if row[kind] == PARENT_TYPE and row[status] == "ACTIVE":
            if row[parent] not in parents:
                parents.append(row[parent])
            continue
        key = f"rr_{row[kind]}"
        if row[parent] not in kept.setdefault(key, []):
            kept[key].append(row[parent])
    return found


def numbered(header: list[str], base: str) -> list[int]:
    """The numbers n of the header's `<base>.<n>` columns."""
    pattern = re.compile(re.escape(base) + r"\.(\d+)$")
    return sorted(int(m.group(1)) for h in header if (m := pattern.match(h)))


def name(text: str, lang: str, kind: str) -> Name:
    return Name.model_construct(text=text, lang=lang or None, kind=kind)


def parent_rels(parents: list[str]) -> list[Rel]:
    return [
        Rel.model_construct(type="parent", target_authority=AUTHORITY, target_external_id=p)
        for p in parents
    ]


def records(folder: Path, parsed: Parsed) -> Generator[ConceptRecord]:
    rr = relationships(folder)
    rows = csv_rows(folder, "lei2")
    header = next(rows, None)
    if header is None:
        raise LoaderError("the lei2 file is empty. Fix: run `std refdata fetch` again")
    lei, legal, legal_lang, country, elf, entity_status, registration = columns(
        header,
        "lei2",
        "LEI",
        "Entity.LegalName",
        "Entity.LegalName.xmllang",
        "Entity.LegalAddress.Country",
        "Entity.LegalForm.EntityLegalFormCode",
        "Entity.EntityStatus",
        "Registration.RegistrationStatus",
    )
    # (value, language or None, type) columns of the other-name and transliterated-name groups;
    # a missing `.type` column means the file changed (stop and ask).
    others = [
        columns(header, "lei2", f"{OTHER}.{n}", f"{OTHER}.{n}.xmllang", f"{OTHER}.{n}.type")
        for n in numbered(header, OTHER)
    ]
    translits = [
        columns(header, "lei2", f"{TRANSLIT}.{n}", f"{TRANSLIT}.{n}.type")
        for n in numbered(header, TRANSLIT)
    ]
    if not others or not translits:
        raise LoaderError(
            "lei2 has no OtherEntityName or TransliteratedOtherEntityName columns. Fix: stop and "
            "ask the owner; the file format changed"
        )
    squashed = [" ".join(str(cell or "").split()) for cell in header]  # as `loaders.columns`
    successor = squashed.index(SUCCESSOR) if SUCCESSOR in squashed else None
    count = 0
    for row in rows:
        count += 1
        if len(row) != len(header):
            raise LoaderError(
                f"lei2 row {count} has {len(row)} fields, not {len(header)}. Fix: stop and ask "
                "the owner; the file format changed"
            )
        names = [name(row[legal], row[legal_lang], "gleif_legal")] if row[legal] else []
        names += [
            name(row[v], row[lang], f"gleif_{row[kind]}") for v, lang, kind in others if row[v]
        ]
        names += [
            name(row[v], "", f"gleif_translit_{row[kind]}") for v, kind in translits if row[v]
        ]
        parents, kept = rr.get(row[lei], ([], {}))
        attributes: dict[str, str | list[str]] = {
            key: row[i]
            for key, i in (
                ("country", country),
                ("elf", elf),
                ("entity_status", entity_status),
                ("registration_status", registration),
            )
            if row[i]
        }
        if successor is not None and row[successor]:
            attributes["successor_lei"] = row[successor]
        yield ConceptRecord.model_construct(
            authority=AUTHORITY,
            external_id=row[lei],
            concept_type="gleif_lei",
            status="deprecated" if row[registration] in DEPRECATED else "active",
            names=names,
            relations=parent_rels(parents),
            attributes={**attributes, **kept},
        )
    parsed.rows = parsed.expected = count


def parse(folder: Path) -> Parsed:
    parsed = Parsed(records=[], crosswalks=[], rows=0, expected=0)
    parsed.stream = records(folder, parsed)
    return parsed


def parse_delta(folder: Path) -> Delta:
    """The 24 h delta (`*-lei2-last-day.csv.zip`, `*-rr-last-day.csv.zip`) has the columns of the
    full files and only the changed records; a record holds all of its names. The rr rows are kept
    by child LEI, so an LEI that only the rr file lists still changes (`release/delta.py::merged`).
    ponytail: the rr rows of an LEI replace all its old relationships (a full file holds them all);
    upgrade: apply an INACTIVE row as the end of that one relationship."""
    rr: dict[str, tuple[list[Rel], dict[str, str | list[str]]]] = {
        child: (parent_rels(parents), dict(kept))
        for child, (parents, kept) in relationships(folder).items()
    }
    return Delta(records=list(parse(folder).stream or ()), rr=rr)


PARSERS = {"gleif": parse}
DELTAS = {"gleif": parse_delta}
