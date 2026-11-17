"""Helpers of the P3-S05 contract tests (40-phase-3.md P3-S05, merges; D33, #18).

The plan names `entities/merge.py`, the owner-only command `std entity merge --from A --into B
--reason R`, the event `entity.merge` (actor = the reviewer or the owner, applied through the
outbox), the rows `entity_redirect(A -> B)`, `A.status = 'merged'`, `B.version += 1`, the closing
and re-opening of A's `entity_external_map` rows on B with `via = 'merge'`, the mappings closed and
re-inserted on B with method `propagation` and the merge's `event_id`, and the review trigger
(an accepted `std_merge_suggest` item). It names no output text, no event subject, no payload key
and no exit code. The surface the tests use is the smallest one; every choice is an owner item in
evidence/P3-S05/progress.md:

- `std entity merge --from <entity_id> --into <entity_id> --reason R --actor NAME --actor-type
  human` is owner-only (02 §4): exit 3 without a terminal, a confirmation typed exactly as the
  command prints it (`type exactly: <text>`, the tests type back whatever it prints). A refused
  merge exits non-zero and changes nothing (no row, no `entity.merge` event).
- The merge may or may not apply the outbox itself; the tests run `std events apply` afterwards
  (idempotent), so they check the state the plan promises after both.
- The point-in-time query is P3-S07 (`std entity at`); the tests compute the plan's own rule
  (`valid_from <= D < valid_to`, redirects with `at <= D`) with their own SQL.

The world is a generated CIP release (the real file format) loaded and seeded: one entity per
concept (`field_of_study`, trusted names), then values, bindings and current mappings written with
the test's own SQL as tier 0 or a reviewer leaves them (`p3_s03_world.plant_values`). Nothing here
imports `standard.*` (03 §2). Expected values are the test's own calculation from its planted
input (L2).
"""

from __future__ import annotations

import contextlib
import json
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import psycopg
from contract.p0_s07.p0_s07_refdata import fresh_stdref, load_first, out, write_cip_release
from contract.p2_s10.p2_s10_world import owner_run
from contract.p3_s02.p3_s02_world import CIP
from contract.p3_s03.p3_s03_world import (
    CIP_TITLE,
    CIP_V1,
    Case,
    Plant,
    cip_rows,
    entity_of,
    plant_values,
)
from contract.p3_s04.p3_s04_world import events_apply, mapping_rows, rows
from support.cli import run_std
from support.containers import PgServer, WorkDb

T = CIP_TITLE
OWNER = "p3s05-owner"
REASON = "p3s05 duplicate concept"
ENTITY_TYPE = "field_of_study"

# role -> CIP code of the concept whose seeded entity plays it
CODES = {"A": "01.0102", "B": "02.0101", "X": "01.0103", "Y": "02.0102", "C": "03.0101"}

# value label -> (the value, its concept role, matched name or None, state, method, binding).
# a1..a3 are mapped to A (by tier 0 twice, in two bindings, and by a reviewer); `a4` has A as
# a text only and no mapping to an entity; `bb`, `cc` are mapped to B and C; `x1` to X.
PLANTS = (
    Plant("a1", T[CODES["A"]], CODES["A"], matched=T[CODES["A"]], binding="b1"),
    Plant("a2", "delta craft", CODES["A"], matched=T[CODES["A"]], binding="b2"),
    Plant("a3", "craft delta reviewed", CODES["A"], method="review", binding="b1"),
    Plant("a4", "delta unsure", None, state="needs_review", binding="b1"),
    Plant("bb", T[CODES["B"]], CODES["B"], matched=T[CODES["B"]], binding="b1"),
    Plant("x1", "epsilon craft", CODES["X"], method="review", binding="b1"),
    Plant("cc", T[CODES["C"]], CODES["C"], matched=T[CODES["C"]], binding="b1"),
)
AFFECTED_A = ("a1", "a2", "a3")  # every current mapping with entity_id = A
CONTROL = ("a4", "bb", "cc")  # mappings of other entities or no entity: never touched by A -> B


@dataclass
class MWorld:
    env: Path
    ref_url: str
    work_db: WorkDb
    e: dict[str, int]  # role (A, B, X, Y, C) -> entity_id
    v: dict[str, int]  # plant label -> value_id

    @property
    def work_url(self) -> str:
        return self.work_db.admin_url()


@contextlib.contextmanager
def merge_world(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> Iterator[MWorld]:
    """CIP v1 loaded (`active`) and seeded, then the values and mappings planted."""
    data_dir = tmp_path / "data"
    write_cip_release(data_dir, CIP_V1, cip_rows({}, {}, []))
    with fresh_stdref(refdb, work_db, tmp_path / "env", data_dir) as (env, ref_url):
        load_first(env, ref_url, CIP, CIP_V1)
        seeded = run_std(["refdata", "seed"], env)
        assert seeded.returncode == 0, (
            f"`std refdata seed` exited {seeded.returncode}:\n{out(seeded)[-2000:]}"
        )
        case = Case("merge", "cip", {}, {}, PLANTS)
        values, _ = plant_values(work_db, ref_url, CIP, case)
        entities = {role: entity_of(ref_url, CIP, code) for role, code in CODES.items()}
        assert len(set(entities.values())) == len(entities), f"entities of the roles: {entities}"
        yield MWorld(env, ref_url, work_db, entities, values)


# --------------------------------------------------------------------------- the CLI


def merge_args(a: int, b: int, reason: str = REASON) -> list[str]:
    return [
        "entity", "merge", "--from", str(a), "--into", str(b), "--reason", reason,
        "--actor", OWNER, "--actor-type", "human",
    ]  # fmt: skip


def merge_ok(
    w: MWorld, a: int, b: int, answer: Callable[[str], str] | None = None
) -> tuple[int, str]:
    """`std entity merge --from a --into b` under a terminal (owner-only), which must exit 0; then
    `std events apply`. Checked at once so that a missing command stops the test here."""
    code, printed = owner_run(w.env, merge_args(a, b), answer)
    assert code == 0, f"`std entity merge --from {a} --into {b}` exited {code}:\n{printed[-2000:]}"
    events_apply(w.env)
    return code, printed


def refuse(w: MWorld, a: int, b: int, why: str) -> None:
    """`std entity merge --from a --into b` must exit non-zero and change nothing: no row of the
    entities, redirects, external maps, names, mappings and no `entity.merge` event, also after
    `std events apply`."""
    before = snapshot(w)
    code, printed = owner_run(w.env, merge_args(a, b))
    assert code != 0, (
        f"the merge {a} -> {b} ({why}) exited 0, expected a refusal:\n{printed[-1500:]}"
    )
    events_apply(w.env)
    after = snapshot(w)
    assert after == before, (
        f"the refused merge {a} -> {b} ({why}) changed state: "
        f"{[k for k in before if before[k] != after[k]]}"
    )


# --------------------------------------------------------------------------- reading the databases


def snapshot(w: MWorld) -> dict[str, Any]:
    """Everything a merge may change, read with the test's own SQL."""
    ref = w.ref_url
    return {
        "entity": rows(ref, "SELECT entity_id, status, version FROM ref.entity ORDER BY entity_id"),
        "redirect": rows(
            ref,
            "SELECT old_entity_id, new_entity_id, event_id, at FROM ref.entity_redirect "
            "ORDER BY old_entity_id",
        ),
        "external": rows(
            ref,
            "SELECT entity_id, concept_id, match_type, via, event_id, valid_from, valid_to "
            "FROM ref.entity_external_map ORDER BY concept_id, valid_from, entity_id",
        ),
        "names": rows(
            ref, "SELECT name_id, entity_id, valid_to FROM ref.entity_name ORDER BY name_id"
        ),
        "mapping": mapping_rows(w.work_db),
        "merge_events": [r[0] for r in merge_event_ids(w)],
    }


def merge_event_ids(w: MWorld) -> list[tuple[Any, ...]]:
    return rows(
        w.work_url,
        "SELECT event_id FROM work.decision_event WHERE action = 'entity.merge' ORDER BY event_id",
    )


def merge_events(w: MWorld) -> list[dict[str, Any]]:
    found = rows(
        w.work_url,
        "SELECT event_id, actor, actor_type, subject_kind, subject_id, reason, evidence, payload "
        "FROM work.decision_event WHERE action = 'entity.merge' ORDER BY event_id",
    )
    keys = ("event_id", "actor", "actor_type", "subject_kind", "subject_id", "reason", "evidence",
            "payload")  # fmt: skip
    return [dict(zip(keys, r, strict=True)) for r in found]


def event_text(event: dict[str, Any]) -> str:
    """Everything an event says, as one text (reason, evidence and payload)."""
    return json.dumps(
        [event["reason"], event["evidence"], event["payload"]], sort_keys=True, default=str
    )


def entity_row(w: MWorld, entity_id: int) -> tuple[str, int]:
    (row,) = rows(
        w.ref_url, "SELECT status, version FROM ref.entity WHERE entity_id = %s", (entity_id,)
    )
    return str(row[0]), int(row[1])


def resolve(w: MWorld, entity_id: int) -> int:
    (row,) = rows(w.ref_url, "SELECT public_api.resolve(%s)", (entity_id,))
    return int(row[0])


def redirect_of(w: MWorld, entity_id: int) -> list[tuple[Any, ...]]:
    return rows(
        w.ref_url,
        "SELECT old_entity_id, new_entity_id, event_id, at FROM ref.entity_redirect "
        "WHERE old_entity_id = %s",
        (entity_id,),
    )


def history(w: MWorld, label: str) -> list[dict[str, Any]]:
    """Every `work.value_mapping` row of a value in ID order (current and closed)."""
    keys = ("mapping_id", "state", "entity_id", "method", "event_id", "valid_from", "valid_to")
    found = rows(
        w.work_url,
        "SELECT mapping_id, state, entity_id, method, event_id, valid_from, valid_to "
        "FROM work.value_mapping WHERE value_id = %s ORDER BY mapping_id",
        (w.v[label],),
    )
    return [dict(zip(keys, r, strict=True)) for r in found]


def db_now(url: str) -> datetime:
    (row,) = rows(url, "SELECT clock_timestamp()")
    assert isinstance(row[0], datetime)
    return row[0]


def mapped_at(hist: list[dict[str, Any]], when: datetime) -> list[int | None]:
    """The entity of the mapping valid at `when` (40-phase-3.md P3-S07: `valid_from <= D <
    valid_to`): the test's own point-in-time rule."""
    return [
        h["entity_id"]
        for h in hist
        if h["valid_from"] <= when and (h["valid_to"] is None or when < h["valid_to"])
    ]


def plant_entity_of_type(ref_url: str, entity_type: str) -> int:
    """An `active` entity of another type, with its ID from the sequence, as the plan's allocator
    gives them."""
    with psycopg.connect(ref_url, autocommit=True) as conn:
        row = conn.execute("SELECT nextval('ref.entity_id_seq')").fetchone()
        assert row is not None
        eid = int(row[0])
        conn.execute(
            "INSERT INTO ref.entity (entity_id, entity_type, status, version, created_event_id) "
            "VALUES (%s, %s, 'active', 1, 0)",
            (eid, entity_type),
        )
    return eid
