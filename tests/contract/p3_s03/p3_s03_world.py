"""Helpers of the P3-S03 contract tests (40-phase-3.md P3-S03, impact analysis; D23, #17).

The plan names the file `release/impact.py`, the command `std release impact --source S --version
V`, the report `release-reports/<source>-<version>.md`, the event `release.impact` and the table
`work.release_impact_item(release_id, external_id, change, entity_id, affected_value_ids bigint[],
status open|accepted|rejected, event_id)`. It names no column type, no `change` value, no report
format and no event payload. The surface the tests use is the smallest one; every choice is listed
in evidence/P3-S03/progress.md:

- `std release impact` reads the `ref.release_diff` rows that `std release diff` (P3-S02) wrote for
  the release (the tests run the diff first), the current `work.value_mapping` rows, the bindings
  and the `ref` entities and names. It never changes a mapping, an entity or a name.
- One item row per touching diff row (a row that is safe has none): `release_id` is the diffed
  release, `external_id` the concept, `status = 'open'`, `event_id` the `release.impact` event of
  the run, `affected_value_ids` the values the rule of the plan names. The tests read `change` as
  text and do not compare it. `entity_id` is not compared either.
- Event `release.impact`: `subject_kind = 'release'`, `subject_id = str(release_id)`, one per run;
  its payload holds the number of touching items as a number somewhere in the JSON.
- Report file `release-reports/<source>-<version>.md` in the folder of the `.env` (the command runs
  there): it names every touching `external_id`, no safe one, and the line of a touching item holds
  its value count, its binding count and the affected source rows (the sum of
  `raw_variant.occurrences` of its values).

Planted worlds: a source release v1 (loaded, `active`, seeded: one entity per concept), v2 (loaded,
`validated`), the diff run, then values, bindings and current mappings written with the test's own
SQL as tier 0 leaves them (`work.value_mapping`: state, method, `candidates` = `[{entity_id,
name_id, reason}]`, P1-S05). Nothing here imports `standard.*` (03 §2). Expected values are the
test's own calculation from its planted input (L2).
"""

from __future__ import annotations

import contextlib
import json
import re
from collections.abc import Iterator
from dataclasses import dataclass, field, replace
from pathlib import Path
from random import Random
from typing import Any

import psycopg
from contract.p0_s07.p0_s07_refdata import events, out, write_cip_release
from contract.p0_s09.p0_s09_refdata import gleif_records, gleif_relationships, write_gleif_release
from contract.p3_s02.p3_s02_world import (
    CIP,
    ISIC,
    ISIC_V1,
    ISIC_V1_STRUCTURE,
    ISIC_V2,
    ISIC_V2_STRUCTURE,
    cip_row,
    diff_ok,
    diff_rows,
    listed,
    rows_of,
    two_release_world,
    write_isic4_release,
)
from support.cli import run_std
from support.containers import PgServer, WorkDb

GREEK = [
    "alpha",
    "beta",
    "gamma",
    "delta",
    "epsilon",
    "zeta",
    "eta",
    "theta",
    "iota",
    "kappa",
    "lambda",
    "mu",
    "nu",
    "xi",
    "omicron",
    "pi",
    "rho",
    "sigma",
    "tau",
    "upsilon",
    "phi",
    "chi",
    "psi",
    "omega",
]


def nv(text: str) -> str:
    """The norm_value of an ASCII text with single spaces (NFKC, casefold, one space)."""
    return text.casefold()


# --------------------------------------------------------------------------- CIP world

CIP_V1, CIP_V2 = "2020-s03a", "2020-s03b"
CIP_CODES = [
    "01", "01.01", "01.0101", "01.0102", "01.0103",
    "02", "02.01", "02.0101", "02.0102", "02.0103",
    "03", "03.01", "03.0101",
]  # fmt: skip
CIP_TITLE = {c: f"Craft {w.title()}" for c, w in zip(CIP_CODES, GREEK, strict=False)}  # alpha..nu
NEW_TITLE = {w: f"Craft {w.title()}" for w in GREEK[len(CIP_CODES) :]}  # xi..omega, unused by v1


def cip_rows(
    add: dict[str, str], rename: dict[str, str], remove: list[str]
) -> list[dict[str, str]]:
    """The CIP rows of v1 (no edit) or v2: the v1 titles with `rename` applied, `remove` left out,
    `add` (code -> title) put in."""
    titles = {c: rename.get(c, t) for c, t in CIP_TITLE.items() if c not in remove}
    rows = [cip_row(c, t + ".") for c, t in titles.items()]
    rows += [cip_row(c, t + ".", "New") for c, t in add.items()]
    return sorted(rows, key=lambda r: r["CIPCode"])


# --------------------------------------------------------------------------- GLEIF world

GLEIF_V1, GLEIF_V2 = "2026-11-10-s03a", "2026-11-11-s03b"
ALT = "ALTERNATIVE_LANGUAGE_LEGAL_NAME"  # kind gleif_ALTERNATIVE_LANGUAGE_LEGAL_NAME: trusted
PREVIOUS = "PREVIOUS_LEGAL_NAME"  # kind gleif_PREVIOUS_LEGAL_NAME: untrusted (trust table, #115)
TRADING = "TRADING_OR_OPERATING_NAME"  # kind gleif_TRADING_OR_OPERATING_NAME: untrusted
G_LEGAL = {i: f"Acme {GREEK[i].title()} Group" for i in range(6)}
G_FORMER = "Acme Former Alpha"  # R3: a trusted other name that becomes untrusted
G_TRADING = "Acme Trading Beta"  # R4: an untrusted other name that goes away


def gleif_base(rng: Random) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    """16 generated LEIs; R0..R5 (the first six) get the fixed names, countries and statuses the
    cases need: R1 country DE, R2 and every other one `ISSUED` (active), R3 one trusted other name,
    R4 one untrusted other name, no transliterated names."""
    records = gleif_records(rng, 16)
    rels = gleif_relationships(rng, records)
    for i in range(6):
        records[i] = dict(
            records[i],
            registration_status="ISSUED",
            country="DE",
            legal=G_LEGAL[i],
            legal_lang="en",
            other=[(G_FORMER, "en", ALT)]
            if i == 3
            else [(G_TRADING, "en", TRADING)]
            if i == 4
            else [],
            translit=[],
        )
    return records, rels


# --------------------------------------------------------------------------- cases


@dataclass(frozen=True)
class Plant:
    """A value with the current mapping tier 0 (or a reviewer) left for it.

    `target` is the concept whose entity the mapping resolves to (`None`: no entity, then `state`
    is not `resolved`); `matched` the text of the name of that entity whose `name_id` the
    `candidates` hold. `etype` overrides the case's entity type: the mapping then resolves to a
    planted entity of that type (no concept). `raw` are the `raw_variant.occurrences` of the
    value's spellings; `closed_before` plants an older resolved tier-0 mapping, already closed.
    """

    label: str
    value: str
    target: str | None
    state: str = "resolved"
    method: str = "tier0.alias"
    matched: str | None = None
    etype: str | None = None
    binding: str = "b1"
    raw: tuple[int, ...] = (20, 17)
    closed_before: bool = False


@dataclass(frozen=True)
class Correction:
    """An in-place correction of the binding `b1` that wrote `new_value` (work.write_history)."""

    new_value: str


@dataclass(frozen=True)
class Case:
    id: str
    world: str  # cip | isic | gleif
    diff: dict[str, str]  # the diff the world must produce: external_id (or R<i>) -> change
    touching: dict[
        str, list[str] | None
    ]  # external_id (or R<i>) -> plant labels (None: not compared)
    plants: tuple[Plant, ...] = ()
    corrections: tuple[Correction, ...] = ()
    add: dict[str, str] = field(default_factory=dict)  # CIP: code -> title
    rename: dict[str, str] = field(default_factory=dict)  # CIP: code -> new title
    remove: tuple[str, ...] = ()  # CIP: codes
    gleif: dict[int, dict[str, Any]] = field(default_factory=dict)  # GLEIF: R<i> -> v2 fields
    etype: str = "field_of_study"


# --------------------------------------------------------------------------- the world

PROCESS_FP = "0" * 64  # ref_fingerprint of a planted mapping


@dataclass
class Outcome:
    env: Path
    source: str
    version: str
    release_id: int
    ids: dict[str, int]  # plant label -> value_id
    values_of: dict[int, int]  # value_id -> binding_id
    expected: dict[str, list[int] | None]  # touching external_id -> affected value IDs (None: any)
    items: dict[str, dict[str, Any]]  # external_id -> change, entity_id, affected, status, event_id
    event_ids: list[int]
    payloads: list[Any]
    report: str | None
    ran: Any
    diff: dict[str, str]
    work_db: WorkDb
    ref_url: str


def impact(env: Path, source: str, version: str) -> Any:
    return run_std(["release", "impact", "--source", source, "--version", version], env)


def impact_ok(env: Path, source: str, version: str) -> Any:
    """`impact` that must exit 0; checked at once so that a missing command stops the test here."""
    r = impact(env, source, version)
    assert r.returncode == 0, (
        f"`std release impact --source {source} --version {version}` exited {r.returncode}:\n"
        f"{out(r)[-2000:]}"
    )
    return r


def entity_of(ref_url: str, source: str, external_id: str) -> int:
    """The entity the seed made for a concept (`ref.entity.seed_concept_id`)."""
    rows = rows_of(
        ref_url,
        "SELECT e.entity_id FROM ref.entity e JOIN ref.external_concept c "
        "ON c.concept_id = e.seed_concept_id JOIN ref.authority a "
        "ON a.authority_id = c.authority_id "
        "WHERE a.code = %s AND c.external_id = %s",
        (source, external_id),
    )
    assert len(rows) == 1, f"{source} {external_id}: {len(rows)} seeded entities, expected 1"
    return int(rows[0][0])


def name_id_of(ref_url: str, entity_id: int, text: str) -> int:
    rows = rows_of(
        ref_url,
        "SELECT name_id FROM ref.entity_name WHERE entity_id = %s AND name = %s "
        "AND valid_to IS NULL",
        (entity_id, text),
    )
    assert len(rows) == 1, f"entity {entity_id} has {len(rows)} current names {text!r}, expected 1"
    return int(rows[0][0])


FOREIGN_ID = -91_000_001  # a planted entity of another type (never reused by the seed: IDs are > 0)


def plant_foreign_entity(ref_url: str, etype: str) -> None:
    with psycopg.connect(ref_url, autocommit=True) as conn:
        conn.execute(
            "INSERT INTO ref.entity (entity_id, entity_type, status, version, created_event_id) "
            "VALUES (%s, %s, 'active', 1, 0)",
            (FOREIGN_ID, etype),
        )


def plant_values(
    work_db: WorkDb, ref_url: str, source: str, case: Case
) -> tuple[dict[str, int], dict[int, int]]:
    """The planted source database, bindings, values, raw spellings and mappings of a case. Returns
    ({plant label: value_id}, {value_id: binding_id})."""
    ids: dict[str, int] = {}
    binding_of: dict[int, int] = {}
    bindings: dict[str, int] = {}
    with psycopg.connect(work_db.admin_url(), autocommit=True) as conn:
        ev = conn.execute(
            "INSERT INTO work.decision_event (actor, actor_type, action, subject_kind, subject_id) "
            "VALUES ('p3-s03', 'system', 'mapping.auto_approve', 'run', 'p3-s03') "
            "RETURNING event_id"
        ).fetchone()
        db = conn.execute(
            "INSERT INTO work.source_db (name, kind, env_prefix) VALUES ('p3s03', 'postgres', "
            "'P3S03') RETURNING db_id"
        ).fetchone()
        assert ev is not None and db is not None

        def binding(label: str, etype: str) -> int:
            if label not in bindings:
                row = conn.execute(
                    "INSERT INTO work.source_binding (db_id, schema_name, table_name, column_name, "
                    "data_type, entity_type, status, event_id) VALUES (%s, 'public', 't', %s, "
                    "'text', %s, 'confirmed', %s) RETURNING binding_id",
                    (db[0], f"c_{label}", etype, ev[0]),
                ).fetchone()
                assert row is not None
                bindings[label] = int(row[0])
            return bindings[label]

        for p in case.plants:
            etype = p.etype or case.etype
            b = binding(p.binding if p.etype is None else f"{p.binding}_{etype}", etype)
            row = conn.execute(
                "INSERT INTO work.observed_value (binding_id, norm_value, context_hash, "
                "display_value, occurrences) VALUES (%s, %s, 'h', %s, 100) RETURNING value_id",
                (b, nv(p.value), p.value),
            ).fetchone()
            assert row is not None
            vid = int(row[0])
            ids[p.label], binding_of[vid] = vid, b
            for i, occ in enumerate(p.raw):  # distinct spellings of one norm_value
                conn.execute(
                    "INSERT INTO work.raw_variant (binding_id, raw_value, context_hash, value_id, "
                    "occurrences) VALUES (%s, %s, 'h', %s, %s)",
                    (b, p.value + " " * i, vid, occ),
                )
            target = target_entity(ref_url, source, case, p)
            cands = (
                [
                    {
                        "entity_id": target,
                        "name_id": name_id_of(ref_url, target, p.matched),
                        "reason": "exact_name",
                    }
                ]
                if p.matched and target is not None
                else []
            )
            if p.closed_before:
                conn.execute(
                    "INSERT INTO work.value_mapping (value_id, state, entity_id, match_type, "
                    "method, tier, candidates, ref_fingerprint, event_id, valid_from, valid_to) "
                    "VALUES (%s, 'resolved', %s, 'exact', 'tier0.alias', 0, %s::jsonb, %s, %s, "
                    "'2026-01-01', '2026-01-02')",
                    (vid, target, json.dumps(cands), PROCESS_FP, ev[0]),
                )
            conn.execute(
                "INSERT INTO work.value_mapping (value_id, state, entity_id, match_type, method, "
                "tier, candidates, ref_fingerprint, event_id) VALUES (%s, %s, %s, %s, %s, %s, "
                "%s::jsonb, %s, %s)",
                (
                    vid,
                    p.state,
                    target if p.state == "resolved" else None,
                    "exact" if p.state == "resolved" else "none",
                    p.method,
                    0 if p.method.startswith("tier0") else None,
                    json.dumps(cands),
                    PROCESS_FP,
                    ev[0],
                ),
            )
        if case.corrections:
            b = binding("b1", case.etype)
            batch = conn.execute(
                "INSERT INTO work.write_batch (binding_id, kind, event_id, chunk_rows, status) "
                "VALUES (%s, 'in_place', %s, 1, 'done') RETURNING batch_id",
                (b, ev[0]),
            ).fetchone()
            assert batch is not None
            for i, c in enumerate(case.corrections):
                conn.execute(
                    "INSERT INTO work.write_history (batch_id, row_key, column_name, old_value, "
                    "new_value) VALUES (%s, %s::jsonb, 'c_b1', 'misspelled', %s)",
                    (batch[0], json.dumps({"id": i}), c.new_value),
                )
    return ids, binding_of


def target_entity(ref_url: str, source: str, case: Case, p: Plant) -> int | None:
    if p.target is None:
        return None
    if p.etype is not None and p.etype != case.etype:
        return FOREIGN_ID
    return entity_of(ref_url, source, p.target)


def read_items(work_db: WorkDb, release_id: int) -> dict[str, dict[str, Any]]:
    query = (
        "SELECT external_id, change, entity_id, affected_value_ids, status, event_id "
        "FROM work.release_impact_item WHERE release_id = %s"
    )
    with psycopg.connect(work_db.admin_url(), autocommit=True) as conn:
        rows = conn.execute(query, (release_id,)).fetchall()
    found: dict[str, dict[str, Any]] = {}
    for external_id, change, entity_id, affected, status, event_id in rows:
        assert external_id not in found, f"two release_impact_item rows for {external_id!r}"
        found[external_id] = {
            "change": change,
            "entity_id": entity_id,
            "affected": sorted(affected or []),
            "status": status,
            "event_id": event_id,
        }
    return found


def impact_events(work_db: WorkDb, release_id: int) -> tuple[list[int], list[Any]]:
    """(event_id, payload) of the `release.impact` events of the release."""
    mine = [
        e
        for e, kind, subject in events(work_db, "release.impact")
        if (kind, subject) == ("release", str(release_id))
    ]
    with psycopg.connect(work_db.admin_url(), autocommit=True) as conn:
        payloads = [
            conn.execute(
                "SELECT payload FROM work.decision_event WHERE event_id = %s", (e,)
            ).fetchone()
            for e in mine
        ]
    return mine, [p[0] if p else None for p in payloads]


def numbers_in(obj: Any) -> list[int]:
    """Every integer anywhere in a JSON value (the plan fixes no payload format)."""
    if isinstance(obj, bool):
        return []
    if isinstance(obj, int):
        return [obj]
    if isinstance(obj, dict):
        return [n for v in obj.values() for n in numbers_in(v)]
    if isinstance(obj, list):
        return [n for v in obj for n in numbers_in(v)]
    return []


def report_path(env: Path, source: str, version: str) -> Path:
    return env.parent / "release-reports" / f"{source}-{version}.md"


@contextlib.contextmanager
def impact_world(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path, rng: Random, case: Case
) -> Iterator[Outcome]:
    """Plants v1 and v2 of the case's source, loads both, seeds v1, runs the diff, plants values and
    mappings, runs `std release impact` (which must exit 0) and reads its outcome."""
    names: dict[str, str] = {}
    if case.world == "cip":
        source, (v1, v2) = CIP, (CIP_V1, CIP_V2)

        def write(data_dir: Path, version: str) -> None:
            rows = (
                cip_rows({}, {}, [])
                if version == v1
                else cip_rows(case.add, case.rename, list(case.remove))
            )
            write_cip_release(data_dir, version, rows)

    elif case.world == "isic":
        source, (v1, v2) = ISIC, (ISIC_V1, ISIC_V2)

        def write(data_dir: Path, version: str) -> None:
            write_isic4_release(
                data_dir, version, ISIC_V1_STRUCTURE if version == v1 else ISIC_V2_STRUCTURE
            )

    else:
        source, (v1, v2) = "gleif", (GLEIF_V1, GLEIF_V2)
        records, rels = gleif_base(rng)
        names = {f"R{i}": records[i]["lei"] for i in range(6)}
        records_v2 = [dict(r, **case.gleif.get(i, {})) for i, r in enumerate(records)]

        def write(data_dir: Path, version: str) -> None:
            write_gleif_release(data_dir, version, records if version == v1 else records_v2, rels)

    def xid(name: str) -> str:
        return names.get(name, name)

    case = replace(
        case,
        diff={xid(k): v for k, v in case.diff.items()},
        touching={xid(k): v for k, v in case.touching.items()},
        plants=tuple(replace(p, target=xid(p.target) if p.target else None) for p in case.plants),
    )
    with two_release_world(refdb, work_db, tmp_path, source, (v1, v2), write) as w:
        seeded = run_std(["refdata", "seed"], w.env)
        assert seeded.returncode == 0, (
            f"`std refdata seed` exited {seeded.returncode}:\n{out(seeded)[-2000:]}"
        )
        diff_ok(w.env, source, v2)
        found = listed(diff_rows(w.ref_url, source, v2))
        assert found == case.diff, f"the planted releases diff to {found}, planned {case.diff}"
        for etype in {p.etype for p in case.plants if p.etype not in (None, case.etype)}:
            plant_foreign_entity(w.ref_url, str(etype))
        ids, values_of = plant_values(work_db, w.ref_url, source, case)
        ran = impact_ok(w.env, source, v2)
        event_ids, payloads = impact_events(work_db, w.v2_id)
        report = report_path(w.env, source, v2)
        expected = {
            e: None if labels is None else sorted(ids[k] for k in labels)
            for e, labels in case.touching.items()
        }
        yield Outcome(
            w.env, source, v2, w.v2_id, ids, values_of, expected, read_items(work_db, w.v2_id),
            event_ids, payloads, report.read_text(encoding="utf-8") if report.exists() else None,
            ran, found, work_db, w.ref_url,
        )  # fmt: skip


LINE_NUMBERS = re.compile(r"\d+")


def item_line(report: str, external_id: str) -> str:
    """The first report line that names the concept, with the concept id taken out (its digits
    must not count as numbers of the line)."""
    for line in report.splitlines():
        if external_id in line:
            return line.replace(external_id, "")
    return ""
