"""Staging framework: `std refdata load` (10-phase-0.md P0-S07, "Staging flow").

A loader (`refdata/loaders/`) turns the files of a release folder into ConceptRecords and crosswalk
rows. This module verifies the release, stages the records in an UNLOGGED table, validates them and
either activates the release (the first release of an authority), stops at `validated` (a later
one), or rejects it. Activation is the outbox event `release.activate`: its handler reads the
staging table and inserts the rows, so the stdref change is idempotent and applied once (D20a).

Staging tables are created, filled and dropped with the admin role (std_app may not create tables
in `ref`); the handler reads them as std_app. `ref.stage_<release_id>` has one extra column,
`authority`, because a release can carry concepts of a second authority (the NAICS 2017 codes that
only carry the chain, #124), and no primary key: a duplicate `external_id` is a validation result
(`counts.errors`), so the table must be able to hold it.
"""

from __future__ import annotations

import hashlib
import importlib
import json
from collections import Counter
from collections.abc import Callable, Generator, Iterable
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path
from typing import Any, Literal, NoReturn, cast

import psycopg
from psycopg import sql
from psycopg.types.json import Jsonb
from pydantic import BaseModel

from standard import events
from standard.config import Settings
from standard.db import migrate as migrations
from standard.db.ident import pg_ident
from standard.norm import norm_value
from standard.refdata import fetch, seed
from standard.refdata.loaders import LoaderError
from standard.refdata.seed import KIND_PREFIXES, TRUST
from standard.refdata.sources import SOURCES

PHASE3_MESSAGE = "diff/apply arrives in Phase 3; only first loads are supported now"
ACTOR = events.Actor(name="std refdata load", type="system")
MAX_LISTED = 200  # errors and unresolved codes kept in `counts`; the totals are kept as numbers


class LoadError(Exception):
    """A load that ends in failure. The message names the fix (J11)."""


class Name(BaseModel):
    text: str
    lang: str | None = None
    kind: str  # source-specific kind, e.g. 'esco_preferred'


class Rel(BaseModel):
    type: Literal["parent", "crosswalk", "skill_technology", "major_occupation"]
    target_authority: str
    target_external_id: str


class ConceptRecord(BaseModel):
    """What every loader returns (the stored `external_concept_version.content`)."""

    authority: str
    external_id: str
    concept_type: str
    status: Literal["active", "deprecated", "removed"] = "active"
    replaced_by: str | None = None
    names: list[Name]
    parents: list[str] = []  # external_ids in the same authority
    relations: list[Rel] = []
    attributes: dict[str, str | list[str]] = {}
    flags: list[str] = []  # e.g. 'aggregate_code' (ISCED), 'not_loaded_reason:<x>'


@dataclass(frozen=True)
class XRow:
    """One crosswalk row: from one concept to another, by authority and external_id."""

    source_code: str  # e.g. isic4_isic5
    from_authority: str
    from_id: str
    to_authority: str
    to_id: str
    # When set, `from_id` is a value of this attribute of the from-concept (e.g. the ESCO
    # occupation `esco_code`), not its external_id; `classify` resolves it (P0-S08).
    from_by: str | None = None


@dataclass
class Parsed:
    """The result of a loader. `rows` is the file's own count of data rows (or elements) and
    `expected` the number of records that count implies, minus the documented exclusions
    (`excluded`); validation compares `expected` with the records the loader built."""

    records: list[ConceptRecord]
    crosswalks: list[XRow]
    rows: int
    expected: int
    excluded: int = 0
    # A loader whose records do not fit in memory (GeoNames: 13M) leaves `records` empty and sets
    # `stream`. `create_stage` writes the records as it consumes the stream; `rows`, `expected`
    # and `excluded` are filled in by the loader when the stream ends. `written` is the number
    # of records `create_stage` wrote. `check_staged` validates such a release in the database.
    stream: Generator[ConceptRecord] | None = None
    written: int = 0
    aggregate_code: int = 0
    empty_code: int = 0  # crosswalk rows with no code: reported in the counts, not a failure
    counts: dict[str, Any] = field(default_factory=dict)  # a loader's own counts (PSL, ESCO)
    # ELF: rows of `ref.legal_form` (elf_code, country, lang, local_name, translit_name,
    # abbreviations, status), written at activation. They are not concepts.
    legal_forms: list[tuple[Any, ...]] = field(default_factory=list)


@dataclass
class Delta:
    """What a delta release holds (P3-S02): only the changed records, plus deletes. `records` carry
    the fields the delta files can know: a field they cannot know (parents of a GeoNames feature,
    relations of a GLEIF record the rr delta does not list) stays empty and keeps its old value
    (`release/delta.py::merged`). `replace_kinds` are the name kinds a record replaces; None means
    the record holds all of its names. GeoNames alternate-name rows add or delete single names.
    `rr` is for GLEIF: child LEI -> (relations, `rr_*` attributes) of the rr delta rows. A record
    then holds all its fields but those two, and only an LEI the rr delta lists gets new ones. None
    for a source that has no relationship file."""

    records: list[ConceptRecord]
    replace_kinds: frozenset[str] | None = None
    deleted: list[str] = field(default_factory=list)
    names_added: dict[str, list[Name]] = field(default_factory=dict)
    names_deleted: dict[str, list[str]] = field(default_factory=dict)  # external_id -> name texts
    rr: dict[str, tuple[list[Rel], dict[str, str | list[str]]]] | None = None


# The loader modules of refdata/loaders/ by source code; each has `PARSERS[source](folder)`.
LOADER_MODULES = {
    "isco08": "isco",
    "isic4": "isic",
    "isic5": "isic",
    "naics2022": "naics",
    "cip2020": "cip",
    "iscedf2013": "iscedf",
    "isced2011": "isced",
    "nace2": "skos",
    "nace21": "skos",
    "geonames": "geonames",
    "esco": "esco",
    "onet": "onet",
    "cpe": "cpe",
    "linguist": "linguist",
    "iso639_3": "iso639_3",
    "psl": "psl",
    "gleif": "gleif",
    "gleif_elf": "elf",
    "ror": "ror",
    "wikidata": "wikidata",
    "std_vocab": "vocab",  # no download: `std vocab load` writes its release folder
}
LEGAL_FORM_SOURCE = "gleif_elf"  # its activation fills ref.legal_form

# The kinds of the trust table (#195): `refdata/seed.py::TRUST` is the one table; a kind outside it
# fails validation: add it there after the owner's decision.
KNOWN_KINDS = frozenset(TRUST)


def parse_release(source: str, folder: Path) -> Parsed:
    """Run the loader of `source` on a release folder."""
    module = importlib.import_module(f"standard.refdata.loaders.{LOADER_MODULES[source]}")
    parsers = cast(dict[str, Callable[[Path], Parsed]], module.PARSERS)
    try:
        parsed = parsers[source](folder)
    except LoaderError:
        raise
    except Exception as exc:  # ponytail: a parser meets untrusted files; any failure of the
        # libraries it uses (BadZipFile, XMLSyntaxError, ...) is a bad file, not a crash
        raise bad_files(folder, exc) from exc
    if parsed.stream is not None:
        parsed.stream = guard_stream(parsed.stream, folder)
    return parsed


def bad_files(folder: Path, exc: Exception) -> LoaderError:
    return LoaderError(
        f"cannot read the files of {folder} ({type(exc).__name__}: {exc}). Fix: fetch the "
        "release again as a new version; if it fails again, the publisher's file is damaged: "
        "ask the owner"
    )


def guard_stream(stream: Generator[ConceptRecord], folder: Path) -> Generator[ConceptRecord]:
    """A streaming loader reads its files while `create_stage` consumes it, so its library
    failures need the same conversion as in `parse_release`."""
    try:
        yield from stream
    except LoaderError:
        raise
    except Exception as exc:  # ponytail: as in parse_release
        raise bad_files(folder, exc) from exc


# --------------------------------------------------------------------------- validation


def known_kind(kind: str) -> bool:
    return kind in KNOWN_KINDS or kind.startswith(KIND_PREFIXES)


def check_records(parsed: Parsed) -> list[str]:
    """The record checks of Staging flow step 3: the row count, duplicate external_ids, parents,
    blank names and kinds. Returns the error messages, empty when the records are valid."""
    errors: list[str] = []
    if len(parsed.records) != parsed.expected:
        errors.append(
            f"{len(parsed.records)} records, but the file's {parsed.rows} data rows "
            f"({parsed.excluded} excluded by documented rules) give {parsed.expected}"
        )
    keys = Counter((r.authority, r.external_id) for r in parsed.records)
    for (authority, external_id), n in keys.items():
        if n > 1:
            errors.append(f"duplicate external_id {external_id!r} of {authority} ({n} times)")
    for r in parsed.records:
        for parent in r.parents:
            if (r.authority, parent) not in keys:
                errors.append(f"parent {parent!r} of {r.external_id!r} ({r.authority}) not found")
        if r.replaced_by is not None and (r.authority, r.replaced_by) not in keys:
            errors.append(f"replaced_by {r.replaced_by!r} of {r.external_id!r} not found")
        errors += name_errors(r)
    return errors


def check_relation_parents(
    records: list[ConceptRecord],
    local: dict[str, set[str]],
    active: dict[str, set[str]],
    excluded: dict[str, set[str]] | None = None,
) -> tuple[list[str], list[str]]:
    """#261: a `parent` relation to another authority needs its target in that authority's staged
    release or active release; the error names it. While the authority has neither the link is
    deferred: it stays in the record and is not checked now. A target the authority's active
    release names in `excluded` (its aggregate codes, ESCO-6) is not an error; it is returned,
    named, to be counted. Returns (errors, excluded targets). ponytail: it is not checked again
    when that authority activates; upgrade path: re-read the active releases like
    `reload_deferred`."""
    errors: list[str] = []
    counted: dict[str, None] = {}
    for r in records:
        for rel in r.relations:
            if rel.type != "parent" or rel.target_authority == r.authority:
                continue
            authority = rel.target_authority
            ids = local[authority] if authority in local else active.get(authority)
            if ids is None or rel.target_external_id in ids:
                continue
            if rel.target_external_id in (excluded or {}).get(authority, ()):
                counted[f"{authority}:{rel.target_external_id}"] = None
            else:
                errors.append(
                    f"parent {authority}:{rel.target_external_id} of {r.external_id!r} "
                    f"({r.authority}) not found"
                )
    return errors, list(counted)


def name_errors(r: ConceptRecord) -> list[str]:
    """Blank names and unknown kinds of one record."""
    errors: list[str] = []
    for name in r.names:
        if not norm_value(name.text):
            errors.append(f"blank {name.kind} name of {r.external_id!r} ({r.authority})")
        if not known_kind(name.kind):
            errors.append(
                f"unknown name kind {name.kind!r}: add it to the trust table after the "
                "owner's decision"
            )
    return errors


def check_staged(admin: psycopg.Connection[Any], release_id: int, parsed: Parsed) -> list[str]:
    """The record count and duplicate-id checks of `check_records` for a streamed release, run on
    its staging table. Parents are not checked here: a streaming loader writes only parents it
    has seen (ponytail: the loader owns that; a table check is the upgrade path)."""
    stage, _ = stage_names(release_id)
    errors: list[str] = []
    try:
        ((stored,),) = admin.execute(sql.SQL("SELECT count(*) FROM {}").format(stage)).fetchall()
        duplicates = admin.execute(
            sql.SQL(STAGE_DUPLICATES_SQL).format(stage=stage), [MAX_LISTED]
        ).fetchall()
    except psycopg.errors.UndefinedTable as exc:  # a second load of this version restaged it
        raise LoadError(
            f"the staging table of release {release_id} is gone: another load of the same "
            "version is running. Fix: wait for it to finish, then check `std refdata status`"
        ) from exc
    # The row count of the table is the independent check; the loader's own `rows`/`expected`
    # come from the same stream as `written` and cannot differ from it.
    if stored != parsed.written:
        errors.append(f"{parsed.written} records written, but the staging table holds {stored}")
    for authority, external_id, n in duplicates:
        errors.append(f"duplicate external_id {external_id!r} of {authority} ({n} times)")
    return errors


@dataclass
class Classified:
    resolved: list[XRow] = field(default_factory=list)
    deferred: int = 0
    unresolved: list[str] = field(default_factory=list)
    unmatched: list[str] = field(default_factory=list)  # `from_by` values no concept has (ESCO-3)


Aliases = dict[tuple[str, str], dict[str, str]]  # (authority, attribute) -> {value: external_id}


def classify(
    rows: Iterable[XRow],
    local: dict[str, set[str]],
    active: dict[str, set[str]],
    aliases: Aliases | None = None,
) -> Classified:
    """Sort crosswalk rows (Staging flow step 3, #192). A side is *found* in `local` (the staged
    release) or in `active` (authorities with an active release). A row with a side whose
    authority is in neither is **deferred**: it loads when that authority activates. A row with a
    side whose authority is known but lacks the code is **unresolved**, whatever the other side.
    A row with `from_by` finds its from-concept through `aliases` and comes out with its
    external_id; a `from_by` value that no concept has is **unmatched**: counted, not a failure
    (ESCO-3), unless another side of the row is unresolved."""
    out = Classified()
    for row in rows:
        known = True
        missing: list[str] = []
        unmatched: list[str] = []
        from_id = row.from_id
        for authority, external_id, by in (
            (row.from_authority, row.from_id, row.from_by),
            (row.to_authority, row.to_id, None),
        ):
            ids = local[authority] if authority in local else active.get(authority)
            if ids is None:
                known = False
            elif by is not None:
                if (found := (aliases or {}).get((authority, by), {}).get(external_id)) is None:
                    unmatched.append(f"{authority}:{external_id} ({row.source_code})")
                else:
                    from_id = found
            elif external_id not in ids:
                missing.append(f"{authority}:{external_id} ({row.source_code})")
        if missing:
            out.unresolved += unmatched + missing
        elif unmatched:
            out.unmatched += unmatched
        elif known:
            out.resolved.append(replace(row, from_id=from_id, from_by=None) if row.from_by else row)
        else:
            out.deferred += 1
    return out


def content_hash(record: ConceptRecord) -> str:
    """sha256 of the canonical JSON of a record (sorted keys, no spaces; 0001_core.sql)."""
    return hash_text(canonical_json(record))


def hash_text(canonical: str) -> str:
    return hashlib.sha256(canonical.encode()).hexdigest()


def canonical_json(record: ConceptRecord) -> str:
    return json.dumps(
        record.model_dump(mode="json"), sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )


def listed(items: list[str]) -> list[str]:
    return items[:MAX_LISTED]


# --------------------------------------------------------------------------- database

RELEASE_ROW_SQL = (
    "SELECT r.release_id, r.status::text FROM ref.authority_release r "
    "WHERE r.authority_id = %s AND r.version = %s"
)
AUTHORITY_SQL = "SELECT authority_id FROM ref.authority WHERE code = %s"
ACTIVE_OF_AUTHORITY_SQL = (
    "SELECT release_id FROM ref.authority_release WHERE authority_id = %s AND status = 'active'"
)
INSERT_RELEASE_SQL = (
    "INSERT INTO ref.authority_release "
    "(authority_id, version, retrieved_at, local_path, sha256, status) "
    "VALUES (%s, %s, %s, %s, %s, 'staged') RETURNING release_id"
)
RESTAGE_SQL = (
    "UPDATE ref.authority_release SET status = 'staged', counts = '{}'::jsonb, "
    "retrieved_at = %s, local_path = %s, sha256 = %s WHERE release_id = %s"
)
SET_STATUS_SQL = (
    "UPDATE ref.authority_release SET status = %s::ref.release_status, counts = %s "
    "WHERE release_id = %s"
)
STATUS_OF_SQL = "SELECT status::text FROM ref.authority_release WHERE release_id = %s"
# The concept ids of every authority with an active release, to resolve crosswalk rows against.
ACTIVE_IDS_SQL = (
    "SELECT a.code, c.external_id FROM ref.external_concept c "
    "JOIN ref.authority a ON a.authority_id = c.authority_id "
    "WHERE c.authority_id IN (SELECT authority_id FROM ref.authority_release "
    "WHERE status = 'active')"
)
# The aggregate codes (named in `counts.aggregate_codes`) that every active release did not load.
EXCLUDED_CODES_SQL = (
    "SELECT a.code, e FROM ref.authority_release r "
    "JOIN ref.authority a ON a.authority_id = r.authority_id, "
    "jsonb_array_elements_text(CASE WHEN jsonb_typeof(r.counts->'aggregate_codes') = 'array' "
    "THEN r.counts->'aggregate_codes' ELSE '[]'::jsonb END) AS e WHERE r.status = 'active'"
)
# The value of one attribute of every concept of an authority's active release, to resolve the rows
# that name a concept by that attribute (`XRow.from_by`).
ACTIVE_ALIASES_SQL = (
    "SELECT v.content->'attributes'->>%s, c.external_id FROM ref.external_concept c "
    "JOIN ref.authority a ON a.authority_id = c.authority_id "
    "JOIN ref.authority_release r ON r.authority_id = a.authority_id AND r.status = 'active' "
    "JOIN ref.external_concept_version v ON v.concept_id = c.concept_id "
    "AND v.release_id = r.release_id WHERE a.code = %s"
)
OTHER_ACTIVE_SQL = (
    "SELECT r.release_id, a.code, r.local_path FROM ref.authority_release r "
    "JOIN ref.authority a ON a.authority_id = r.authority_id "
    "WHERE r.status = 'active' AND r.authority_id <> %s ORDER BY r.release_id"
)
STATUS_LIST_SQL = (
    "SELECT a.code, r.version, r.status::text, r.counts->>'records' FROM ref.authority_release r "
    "JOIN ref.authority a ON a.authority_id = r.authority_id ORDER BY a.code, r.release_id"
)

STAGE_DDL = (
    "CREATE UNLOGGED TABLE {} (authority text NOT NULL, external_id text NOT NULL, "
    "record jsonb NOT NULL, content_hash text NOT NULL)"
)
XW_DDL = (
    "CREATE UNLOGGED TABLE {} (source_code text NOT NULL, from_authority text NOT NULL, "
    "from_id text NOT NULL, to_authority text NOT NULL, to_id text NOT NULL, "
    "source_release_id int NOT NULL)"
)
STAGE_DUPLICATES_SQL = (
    "SELECT authority, external_id, count(*) FROM {stage} GROUP BY authority, external_id "
    "HAVING count(*) > 1 LIMIT %s"
)
STAGE_COPY = "COPY {} (authority, external_id, record, content_hash) FROM STDIN"
XW_COPY = (
    "COPY {} (source_code, from_authority, from_id, to_authority, to_id, source_release_id) "
    "FROM STDIN"
)

# Handler SQL. A concept is found by (authority code, external_id); every INSERT is idempotent.
INSERT_CONCEPTS_SQL = (
    "INSERT INTO ref.external_concept (authority_id, external_id, concept_type, status) "
    "SELECT a.authority_id, s.external_id, s.record->>'concept_type', s.record->>'status' "
    "FROM {stage} s JOIN ref.authority a ON a.code = s.authority "
    "ON CONFLICT (authority_id, external_id) DO NOTHING"
)
REPLACED_BY_SQL = (
    "UPDATE ref.external_concept c SET replaced_by = r.concept_id "
    "FROM {stage} s JOIN ref.authority a ON a.code = s.authority "
    "JOIN ref.external_concept r ON r.authority_id = a.authority_id "
    "AND r.external_id = s.record->>'replaced_by' "
    "WHERE c.authority_id = a.authority_id AND c.external_id = s.external_id"
)
INSERT_VERSIONS_SQL = (
    "INSERT INTO ref.external_concept_version (concept_id, release_id, content, content_hash) "
    "SELECT c.concept_id, %s, s.record, s.content_hash FROM {stage} s "
    "JOIN ref.authority a ON a.code = s.authority "
    "JOIN ref.external_concept c ON c.authority_id = a.authority_id "
    "AND c.external_id = s.external_id ON CONFLICT DO NOTHING"
)
# match_type stays NULL: the sources of this step state no match type (P0-S07 crosswalk rules).
INSERT_CROSSWALK_SQL = (
    "INSERT INTO ref.concept_crosswalk (source_code, from_concept, to_concept, source_release_id) "
    "SELECT x.source_code, f.concept_id, t.concept_id, x.source_release_id FROM {xw} x "
    "JOIN ref.authority fa ON fa.code = x.from_authority "
    "JOIN ref.external_concept f ON f.authority_id = fa.authority_id AND f.external_id = x.from_id "
    "JOIN ref.authority ta ON ta.code = x.to_authority "
    "JOIN ref.external_concept t ON t.authority_id = ta.authority_id AND t.external_id = x.to_id "
    "ON CONFLICT DO NOTHING"
)
RELEASE_FILES_SQL = (
    "SELECT a.code, r.local_path FROM ref.authority_release r "
    "JOIN ref.authority a ON a.authority_id = r.authority_id WHERE r.release_id = %s"
)
INSERT_LEGAL_FORM_SQL = (
    "INSERT INTO ref.legal_form (release_id, row_no, elf_code, country, lang, local_name, "
    "translit_name, abbreviations, status) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)"
)
ACTIVATE_SQL = "UPDATE ref.authority_release SET status = 'active' WHERE release_id = %s"
# Another release of the same authority is already active (this one lost the race, see below).
RIVAL_ACTIVE_SQL = (
    "SELECT 1 FROM ref.authority_release r JOIN ref.authority_release me "
    "ON me.authority_id = r.authority_id WHERE me.release_id = %s AND r.status = 'active' "
    "AND r.release_id <> me.release_id"
)
# Staging tables of releases that are finished: nothing reads them any more.
FINISHED_SQL = (
    "SELECT release_id FROM ref.authority_release "
    "WHERE status IN ('active', 'superseded', 'rejected')"
)


def stage_names(release_id: int) -> tuple[sql.Composable, sql.Composable]:
    """The staging table of the records and the one of the crosswalk rows."""
    return pg_ident("ref", f"stage_{release_id}"), pg_ident("ref", f"stage_{release_id}_xw")


def activate_release(ref: psycopg.Connection[Any], event_id: int, payload: dict[str, Any]) -> None:
    """Handler of `release.activate`: insert the staged rows and make the release active. Runs in
    the transaction of the outbox applier, which commits. The event of a later release (P3-S04)
    carries the diff counts: `release/apply.py` handles it."""
    release_id = int(payload["release_id"])
    if "diff" in payload:
        from standard.release import apply  # lazy: it imports this module

        return apply.apply_rows(ref, event_id, release_id, payload)
    row = ref.execute(STATUS_OF_SQL, [release_id]).fetchone()
    if row is None or row[0] not in ("validated", "active"):
        raise LookupError(
            f"release {release_id} is {row[0] if row else 'missing'}, not validated. "
            "Fix: run `std refdata load` for it again"
        )
    if row[0] == "active":
        return
    if ref.execute(RIVAL_ACTIVE_SQL, [release_id]).fetchone() is not None:
        # Two first loads of one authority both saw no active release and the other one won. An
        # error here would repeat forever and the outbox stops at the oldest unapplied event, so
        # this release stays `validated` (as any later release does, until Phase 3) and the
        # event completes.
        return
    stage, xw = stage_names(release_id)
    # A hash or merge join writes the whole staging table to temp files (11 GB for GeoNames, which
    # filled the disk). Index nested loops read it once. Reset when the applier's transaction ends.
    ref.execute("SET LOCAL enable_hashjoin = off")
    ref.execute("SET LOCAL enable_mergejoin = off")
    ref.execute(sql.SQL(INSERT_CONCEPTS_SQL).format(stage=stage))
    ref.execute(sql.SQL(REPLACED_BY_SQL).format(stage=stage))
    ref.execute(sql.SQL(INSERT_VERSIONS_SQL).format(stage=stage), [release_id])
    ref.execute(sql.SQL(INSERT_CROSSWALK_SQL).format(xw=xw))
    insert_legal_forms(ref, release_id)
    ref.execute(ACTIVATE_SQL, [release_id])


def insert_legal_forms(ref: psycopg.Connection[Any], release_id: int) -> None:
    """The ELF release is read again from its stored files (checksums verified, D24, as
    `reload_deferred` does) because its rows are not concepts and so are not staged."""
    ((code, path),) = ref.execute(RELEASE_FILES_SQL, [release_id]).fetchall()
    if code != LEGAL_FORM_SOURCE:
        return
    folder = Path(path)
    verify(folder)
    forms = parse_release(code, folder).legal_forms
    with ref.cursor() as cur:
        cur.executemany(INSERT_LEGAL_FORM_SQL, [(release_id, n, *f) for n, f in enumerate(forms)])


def register() -> None:
    """Register the handlers of `release.activate`, `entity.seed`, `vocab.approve`, the review
    decisions, `entity.merge` and `entity.split` (`std refdata load`, `std refdata seed`,
    `std events apply`)."""
    from standard import vocab  # lazy: vocab imports this module
    from standard.entities import merge, split  # lazy: they import this module
    from standard.review import handlers

    events.register_handler("release.activate", activate_release)
    seed.register()
    vocab.register()
    handlers.register()
    merge.register()
    split.register()


def verify(folder: Path) -> None:
    """Staging flow step 1: SHA256SUMS must match; a mismatch stops everything. An empty SHA256SUMS
    (an interrupted write) lists nothing, so it proves nothing: it is refused (S06-04)."""
    sums = folder / "SHA256SUMS"
    if not sums.is_file():
        raise LoadError(
            f"{folder} has no SHA256SUMS. Fix: run `std refdata fetch` or `register-manual` for "
            "this version first"
        )
    try:
        empty = not fetch.read_sums(sums)
        bad = [] if empty else fetch.mismatches(folder)
    except fetch.RefdataError as exc:
        raise LoadError(str(exc)) from exc
    if empty:
        raise LoadError(
            f"{sums} is empty (an interrupted write leaves it so). Fix: fetch the release again "
            "as a new version; never edit a release"
        )
    if bad:
        raise LoadError(
            f"checksum mismatch in {folder}: {', '.join(bad)}. Fix: fetch the release again as a "
            "new version; never edit a release"
        )


def retrieved_at(folder: Path) -> datetime:
    manifest = folder / "MANIFEST.json"
    if not fetch.manifest_readable(manifest):
        raise LoadError(f"{manifest} is missing or unreadable. Fix: fetch the release again")
    return datetime.fromisoformat(json.loads(manifest.read_text(encoding="utf-8"))["retrieved_at"])


def ids_by_authority(records: list[ConceptRecord]) -> dict[str, set[str]]:
    out: dict[str, set[str]] = {}
    for r in records:
        out.setdefault(r.authority, set()).add(r.external_id)
    return out


def aliases_of(
    ref: psycopg.Connection[Any],
    rows: Iterable[XRow],
    records: list[ConceptRecord],
    local: dict[str, set[str]],
) -> Aliases:
    """For the rows with `from_by`: attribute value -> external_id, read from the staged records
    when the authority is being loaded, else from its active release."""
    out: Aliases = {}
    for authority, attribute in {(r.from_authority, r.from_by) for r in rows if r.from_by}:
        if authority in local:
            pairs = [
                (str(r.attributes[attribute]), r.external_id)
                for r in records
                if r.authority == authority and attribute in r.attributes
            ]
        else:
            pairs = [
                (value, external_id)
                for value, external_id in ref.execute(
                    ACTIVE_ALIASES_SQL, [attribute, authority]
                ).fetchall()
                if value is not None
            ]
        out[(authority, attribute)] = unique_aliases(authority, attribute, pairs)
    return out


def unique_aliases(authority: str, attribute: str, pairs: list[tuple[str, str]]) -> dict[str, str]:
    """A crosswalk names a concept by its attribute value, so two concepts must not share it."""
    out: dict[str, str] = {}
    for value, external_id in pairs:
        if out.setdefault(value, external_id) != external_id:
            raise LoadError(
                f"{authority} concepts {out[value]} and {external_id} both have {attribute} "
                f"{value!r}, so a crosswalk row cannot tell which it names. Fix: stop and ask "
                "the owner; the release files have a duplicate"
            )
    return out


def reload_deferred(
    ref: psycopg.Connection[Any],
    authority_id: int,
    records: list[ConceptRecord],
    local: dict[str, set[str]],
    active: dict[str, set[str]],
) -> tuple[list[tuple[XRow, int]], list[str], list[str]]:
    """#192: crosswalk rows of other active releases that point to the authority being activated
    were deferred at their load. Read them again from those releases' stored files (checksums
    verified, D24), classify them by the same rule, and return the resolved ones with the release
    that carries them, the unresolved ones and the unmatched ones (ESCO-3)."""
    resolved: list[tuple[XRow, int]] = []
    unresolved: list[str] = []
    unmatched: list[str] = []
    for release_id, code, path in ref.execute(OTHER_ACTIVE_SQL, [authority_id]).fetchall():
        if code not in LOADER_MODULES:
            continue
        folder = Path(path)
        verify(folder)
        rows = [
            r
            for r in parse_release(code, folder).crosswalks
            if r.from_authority in local or r.to_authority in local
        ]
        found = classify(rows, local, active, aliases_of(ref, rows, records, local))
        resolved += [(r, release_id) for r in found.resolved]
        unresolved += found.unresolved
        unmatched += found.unmatched
    return resolved, unresolved, unmatched


@dataclass
class Staged:
    """The state of one load between steps."""

    release_id: int
    authority_id: int
    first_load: bool


def start_release(
    ref: psycopg.Connection[Any],
    work: psycopg.Connection[Any],
    admin: psycopg.Connection[Any],
    source: str,
    version: str,
    folder: Path,
) -> Staged:
    """Make the `staged` release row (reusing a row that was only staged, validated or rejected,
    so a corrected file can be loaded again under the same version). Staging tables of finished
    releases are dropped first: a crash after an activation commit leaves them (S07-O4).

    ponytail: the sweep can drop the tables of a rejected release that another process restages at
    that very moment; the window is the time between its read and its drop. Upgrade path: an
    advisory lock per release."""
    for (finished,) in ref.execute(FINISHED_SQL).fetchall():
        drop_stage(admin, finished)
    row = ref.execute(AUTHORITY_SQL, [source]).fetchone()
    if row is None:
        raise LoadError(f"authority {source!r} is not in ref.authority. Fix: run `std db migrate`")
    authority_id = int(row[0])
    first_load = ref.execute(ACTIVE_OF_AUTHORITY_SQL, [authority_id]).fetchone() is None
    args = [retrieved_at(folder), str(folder), fetch.sha256_file(folder / "SHA256SUMS")]
    old = ref.execute(RELEASE_ROW_SQL, [authority_id, version]).fetchone()
    if old is None:
        ((release_id,),) = ref.execute(
            INSERT_RELEASE_SQL, [authority_id, version, *args]
        ).fetchall()
    elif old[1] in ("active", "superseded"):
        raise LoadError(
            f"{source} {version} is already {old[1]}. Fix: load a new version, or check "
            "`std refdata status`"
        )
    else:
        release_id = old[0]
        drop_stage(admin, release_id)
        ref.execute(RESTAGE_SQL, [*args, release_id])
    events.record(
        work, ACTOR, "release.stage", "release", str(release_id), payload={"version": version}
    )
    work.commit()
    ref.commit()
    return Staged(int(release_id), authority_id, first_load)


def drop_stage(admin: psycopg.Connection[Any], release_id: int) -> None:
    stage, xw = stage_names(release_id)
    admin.execute(sql.SQL("DROP TABLE IF EXISTS {}, {}").format(stage, xw))


def create_stage(admin: psycopg.Connection[Any], release_id: int, parsed: Parsed) -> list[str]:
    """Staging flow step 2: UNLOGGED tables, filled with COPY. std_app reads them at activation.
    Returns the name errors of a streamed release (`check_records` finds those of the others)."""
    stage, xw = stage_names(release_id)
    # ELF rows are not staged (not concepts), but the database must be able to store them: a value
    # it cannot (a NUL byte) raises DataError here, at load time, as for a staged record.
    texts = [x for f in parsed.legal_forms for v in f for x in (v if isinstance(v, list) else [v])]
    admin.execute("SELECT %s::text[]", [[t for t in texts if isinstance(t, str)]])
    admin.execute(sql.SQL(STAGE_DDL).format(stage))
    admin.execute(sql.SQL(XW_DDL).format(xw))
    admin.execute(sql.SQL("GRANT SELECT ON {}, {} TO std_app").format(stage, xw))
    errors: list[str] = []
    records = parsed.records if parsed.stream is None else parsed.stream
    try:
        with admin.cursor() as cur, cur.copy(sql.SQL(STAGE_COPY).format(stage)) as copy:
            for r in records:
                text = canonical_json(r)
                copy.write_row((r.authority, r.external_id, text, hash_text(text)))
                if parsed.stream is not None:
                    parsed.written += 1
                    if len(errors) < MAX_LISTED:
                        errors += name_errors(r)
    finally:
        if parsed.stream is not None:
            parsed.stream.close()
    return errors


def stage_crosswalks(
    admin: psycopg.Connection[Any], release_id: int, rows: Iterable[tuple[XRow, int]]
) -> None:
    _, xw = stage_names(release_id)
    with admin.cursor() as cur, cur.copy(sql.SQL(XW_COPY).format(xw)) as copy:
        for r, source_release in rows:
            copy.write_row(
                (
                    r.source_code,
                    r.from_authority,
                    r.from_id,
                    r.to_authority,
                    r.to_id,
                    source_release,
                )
            )


def active_ids(ref: psycopg.Connection[Any]) -> dict[str, set[str]]:
    out: dict[str, set[str]] = {}
    for code, external_id in ref.execute(ACTIVE_IDS_SQL).fetchall():
        out.setdefault(code, set()).add(external_id)
    return out


def excluded_codes(ref: psycopg.Connection[Any]) -> dict[str, set[str]]:
    out: dict[str, set[str]] = {}
    for code, external_id in ref.execute(EXCLUDED_CODES_SQL).fetchall():
        out.setdefault(code, set()).add(external_id)
    return out


def build_counts(
    parsed: Parsed, found: Classified, errors: list[str], reloaded: int, unresolved: list[str]
) -> dict[str, Any]:
    """`authority_release.counts` (Staging flow step 3)."""
    return {
        "records": parsed.written if parsed.stream is not None else len(parsed.records),
        "rows": parsed.rows,
        "excluded": parsed.excluded,
        "aggregate_code": parsed.aggregate_code,
        "crosswalk_rows": len(parsed.crosswalks),
        "unresolved_empty_code": parsed.empty_code,
        "deferred": found.deferred,
        "reloaded": reloaded,
        "unresolved": listed(unresolved),
        "unresolved_count": len(unresolved),
        **(
            {"unmatched": listed(found.unmatched), "unmatched_count": len(found.unmatched)}
            if found.unmatched
            else {}
        ),
        "errors": listed(errors),
        "errors_count": len(errors),
        **parsed.counts,
    }


def finish(
    ref: psycopg.Connection[Any],
    work: psycopg.Connection[Any],
    action: str,
    status: str,
    staged: Staged,
    counts: dict[str, Any],
) -> None:
    """Record the event first (02 §6 rule 4), then set the status and the counts."""
    events.record(work, ACTOR, action, "release", str(staged.release_id), evidence=counts)
    work.commit()
    ref.execute(SET_STATUS_SQL, [status, Jsonb(counts), staged.release_id])
    ref.commit()


def reject(
    ref: psycopg.Connection[Any],
    work: psycopg.Connection[Any],
    admin: psycopg.Connection[Any],
    staged: Staged,
    label: str,
    message: str,
    cause: Exception,
) -> NoReturn:
    """A release that cannot be loaded: `release.reject` event, status `rejected`, staging tables
    dropped, and the load ends with `message` (it names the fix)."""
    counts = {"errors": [message], "errors_count": 1}
    finish(ref, work, "release.reject", "rejected", staged, counts)
    drop_stage(admin, staged.release_id)
    raise LoadError(f"{label} rejected: {message}") from cause


def summary(problems: list[str]) -> str:
    more = f" (and {len(problems) - 10} more)" if len(problems) > 10 else ""
    return "; ".join(problems[:10]) + more


def load(settings: Settings, data_dir: Path, source: str, version: str) -> str:
    """`std refdata load --source S --version V`. Returns the one-line summary; raises LoadError
    (exit 1) when the release is not loaded."""
    try:
        src = fetch.get_source(source)
        folder = fetch.release_dir(data_dir, src, version)
    except fetch.RefdataError as exc:
        raise LoadError(str(exc)) from exc
    if src.code not in LOADER_MODULES:
        raise LoadError(
            f"no loader for {source} in this version. Fix: use one of "
            f"{', '.join(sorted(LOADER_MODULES.keys() & SOURCES.keys()))}"
        )
    return load_folder(settings, src.authority_code, version, folder)


def load_folder(settings: Settings, authority: str, version: str, folder: Path) -> str:
    """Verify, stage and activate the release in `folder` (`load`, and `std vocab load`)."""
    verify(folder)
    register()
    ref_url = settings.std_ref_url.get_secret_value()
    admin_url = migrations.database_url(settings.std_admin_url.get_secret_value(), ref_url)
    with (
        psycopg.connect(ref_url) as ref,
        psycopg.connect(settings.std_work_url.get_secret_value()) as work,
        psycopg.connect(admin_url, autocommit=True) as admin,
    ):
        return run(ref, work, admin, authority, version, folder)


def run(
    ref: psycopg.Connection[Any],
    work: psycopg.Connection[Any],
    admin: psycopg.Connection[Any],
    source: str,
    version: str,
    folder: Path,
) -> str:
    staged = start_release(ref, work, admin, source, version, folder)
    release_id = staged.release_id
    label = f"{source} {version}"
    try:
        parsed = parse_release(source, folder)
        stream_errors = create_stage(admin, release_id, parsed)
    except LoaderError as exc:
        reject(ref, work, admin, staged, label, str(exc), exc)
    except psycopg.DataError as exc:  # e.g. a NUL byte: PostgreSQL text and jsonb cannot hold it
        diag = exc.diag
        fields = (diag.message_primary, diag.message_detail, diag.context)
        detail = " ".join(" ".join(f for f in fields if f).split()) or " ".join(str(exc).split())
        names = ", ".join(
            sorted(p.name for p in folder.iterdir() if p.name not in fetch.RELEASE_FILES)
        )
        reject(
            ref, work, admin, staged, label,
            f"the database cannot store a value of the release files {names} ({detail[:300]}). "
            "Fix: fetch the release again as a new version; if it fails again, the publisher's "
            "file is damaged: ask the owner",
            exc,
        )  # fmt: skip
    # ponytail: a streamed release is no crosswalk target (`local` stays empty); no crosswalk
    # points to GeoNames. Upgrade path: classify against the staging table.
    errors = (
        check_records(parsed)
        if parsed.stream is None
        else stream_errors + check_staged(admin, release_id, parsed)
    )
    local = ids_by_authority(parsed.records)
    active = active_ids(ref)
    relation_errors, excluded_targets = check_relation_parents(
        parsed.records, local, active, excluded_codes(ref)
    )
    errors += relation_errors
    if excluded_targets:  # ESCO-6: counted and named, the load succeeds
        parsed.counts["excluded_parents"] = excluded_targets
    try:
        aliases = aliases_of(ref, parsed.crosswalks, parsed.records, local)
    except LoadError as exc:
        errors.append(str(exc))
        aliases = {}
    found = classify(parsed.crosswalks, local, active, aliases)
    unresolved = list(found.unresolved)
    reloaded: list[tuple[XRow, int]] = []
    if staged.first_load:
        try:
            reloaded, more, found_unmatched = reload_deferred(
                ref, staged.authority_id, parsed.records, local, active
            )
        except (LoadError, LoaderError) as exc:
            errors.append(str(exc))
        else:
            unresolved += more
            found.unmatched += found_unmatched
    counts = build_counts(parsed, found, errors, len(reloaded), unresolved)
    # The validation result is an event either way (D35); a failure is then a second one.
    events.record(
        work,
        ACTOR,
        "release.validate",
        "release",
        str(release_id),
        evidence=counts,
        payload={"ok": not (errors or unresolved)},
    )
    work.commit()
    if errors or unresolved:
        finish(ref, work, "release.reject", "rejected", staged, counts)
        drop_stage(admin, release_id)
        raise LoadError(
            f"{label} rejected: {summary(errors + unresolved)}. Fix the release files or ask the "
            "owner; the full result is in ref.authority_release.counts"
        )
    ref.execute(SET_STATUS_SQL, ["validated", Jsonb(counts), release_id])
    ref.commit()
    if not staged.first_load:
        return f"{label} validated: {PHASE3_MESSAGE}"

    stage_crosswalks(admin, release_id, [(r, release_id) for r in found.resolved] + reloaded)
    events.record(
        work,
        ACTOR,
        "release.activate",
        "release",
        str(release_id),
        payload={"release_id": release_id},
    )
    work.commit()
    apply_until_done(ref, work, label)
    ((status,),) = ref.execute(STATUS_OF_SQL, [release_id]).fetchall()
    ref.commit()
    if status == "validated":  # lost the race of two first loads: see activate_release
        return f"{label} validated: {PHASE3_MESSAGE}"
    drop_stage(admin, release_id)
    return (
        f"{label} {status}: {counts['records']} concepts, {len(found.resolved)} crosswalk rows, "
        f"{found.deferred} deferred, {len(reloaded)} deferred rows of other releases loaded"
    )


def apply_until_done(
    ref: psycopg.Connection[Any], work: psycopg.Connection[Any], label: str
) -> None:
    """Apply pending outbox events (this release's activation among them) until none are left."""
    while True:
        report = events.apply_pending(ref, work)
        if report.failed_event is not None:
            raise LoadError(
                f"{label}: event {report.failed_event} failed: {report.error}. Fix the cause, then "
                "run `std events apply` again"
            )
        if not report.applied + report.skipped:
            return


def status_lines(settings: Settings) -> list[str]:
    """`std refdata status`: every release per source with its status and record count."""
    with psycopg.connect(settings.std_ref_url.get_secret_value()) as ref:
        rows = ref.execute(STATUS_LIST_SQL).fetchall()
    return [
        "source\tversion\tstatus\trecords",
        *(f"{c}\t{v}\t{s}\t{n or ''}" for c, v, s, n in rows),
    ]
