"""Shared helpers of the P1-S06 contract tests (20-phase-1.md P1-S06, `std run` with tier 0).

Every test drives the `std` CLI in a subprocess (03 §1.1) and reads the outcome in the `work.*`
tables of its own work database with its own SQL as `std_admin` (D1).

The world of a test (`world`):

- a source table `public.t (id, v)` in a fresh database of the session's `src_pg`, filled with
  spellings of generated values (case and padding variants, so the number of distinct values `N`
  is smaller than the number of rows, and blanks);
- a confirmed `skill` binding of `t.v`, written with `std_admin` (P1-S03 is built and locked; its
  confirmation needs a terminal, which a run test does not need);
- reference data planted with the test's own SQL in the session's plain `refdb` (committed, because
  the CLI is another process; removed again at the end): entities of type `skill` with trusted
  names, so every value has a known tier-0 outcome:
  `resolved` (one entity has the name), `ambiguous` (two entities have it), `unresolved` (none
  has it) and `invalid` (blank). The loaded releases of `refdb_loaded` are not needed: the
  behaviour under test is the run, not the matcher (P1-S05).

Expected values come from the plan's text and from the test's own construction and SQL (L2).
Nothing here imports `standard.*` (03 §2). The readings of the plan the tests lock are listed in
evidence/P1-S06/progress.md.
"""

from __future__ import annotations

import contextlib
import dataclasses
import json
import re
import subprocess
import time
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import psycopg
from psycopg import sql
from psycopg.rows import dict_row
from support.cli import run_std
from support.containers import SRC_PG_NAME, PgServer, WorkDb, write_env

NAME = SRC_PG_NAME.lower()  # the `source_db.name` and `.env` block of the source
ENTITY_TYPE = "skill"
STATES = ("resolved", "needs_review", "ambiguous", "invalid", "unresolved")
NON_FINAL = ("needs_review", "ambiguous", "unresolved")  # step 5: re-evaluated on a new fingerprint
# Step 6: the action of the event that goes with a mapping row of each state.
ACTION_OF_STATE = {
    "resolved": "mapping.auto_approve",
    "needs_review": "suggestion.record",
    "ambiguous": "suggestion.record",
    "invalid": "suggestion.record",
    "unresolved": "suggestion.record",
}
MAPPING_ACTIONS = ("mapping.auto_approve", "suggestion.record")
ALREADY_ACTIVE = "run already active for binding"  # step 2
SHA256_HEX = re.compile(r"[0-9a-f]{64}")

MAPPING_SQL = (
    "SELECT m.mapping_id, m.value_id, v.norm_value, m.state, m.entity_id, m.method, m.candidates, "
    "m.reason, m.ref_fingerprint, m.event_id, m.valid_from, m.valid_to FROM work.value_mapping m "
    "JOIN work.observed_value v USING (value_id) WHERE v.binding_id = %s ORDER BY m.mapping_id"
)


def out(r: subprocess.CompletedProcess[str]) -> str:
    return ((r.stdout or "") + (r.stderr or ""))[-3000:]


# --------------------------------------------------------------------------- the source database


@contextlib.contextmanager
def source_database(src_pg: PgServer) -> Iterator[PgServer]:
    """A fresh database of the session's PostgreSQL source server (dropped at the end)."""
    name = f"p1s06_{uuid.uuid4().hex[:12]}"
    ident = sql.Identifier(name)
    with psycopg.connect(src_pg.admin_url("postgres"), autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE DATABASE {}").format(ident))
        conn.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(ident))
    try:
        yield dataclasses.replace(src_pg, database=name)
    finally:
        with psycopg.connect(src_pg.admin_url("postgres"), autocommit=True) as conn:
            conn.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(ident))


def spellings(norm: str, k: int) -> list[str]:
    """`k` raw spellings of the lower-case, single-spaced text `norm` that differ only in case and
    padding (the plan's norm_value folds both)."""
    variants = [norm, norm.upper(), f"  {norm} ", norm.title()]
    return [variants[i % len(variants)] for i in range(k)]


# --------------------------------------------------------------------------- the world


@dataclass
class World:
    refdb: PgServer
    src: PgServer
    work_db: WorkDb
    env: Path
    binding_id: int
    prefix: str
    expected: dict[str, str] = field(default_factory=dict)  # norm value -> state of its first run
    entity_of: dict[str, int] = field(default_factory=dict)  # norm value -> its one entity
    planted_entities: list[int] = field(default_factory=list)
    planted_events: list[int] = field(default_factory=list)  # work event IDs put in applied_event
    blanks: int = 0  # the number of blank spellings in the source (they are one distinct value)

    # ---- connections
    def work(self) -> psycopg.Connection[Any]:
        return psycopg.connect(self.work_db.admin_url(), autocommit=True, row_factory=dict_row)

    def ref(self) -> psycopg.Connection[Any]:
        return psycopg.connect(self.refdb.admin_url("stdref"), autocommit=True)

    def source(self) -> psycopg.Connection[Any]:
        return psycopg.connect(self.src.admin_url(self.src.database), autocommit=True)

    def rows(self, query: str, params: list[Any] | None = None) -> list[dict[str, Any]]:
        with self.work() as conn:
            return conn.execute(query, params).fetchall()  # type: ignore[arg-type]

    def scalar(self, query: str, params: list[Any] | None = None) -> Any:
        rows = self.rows(query, params)
        assert len(rows) == 1, rows
        return next(iter(rows[0].values()))

    # ---- the CLI
    def std_run(self, *extra: str) -> subprocess.CompletedProcess[str]:
        return run_std(["run", "--binding", str(self.binding_id), *extra], self.env)

    def run_ok(self, *extra: str) -> dict[str, Any]:
        """`std run`, which must exit 0; returns the new `work.run` row (the one of this call)."""
        before = self.scalar("SELECT coalesce(max(run_id), 0) AS n FROM work.run")
        r = self.std_run(*extra)
        assert r.returncode == 0, f"`std run` exited {r.returncode}:\n{out(r)}"
        runs = self.rows("SELECT * FROM work.run WHERE run_id > %s ORDER BY run_id", [before])
        assert len(runs) == 1, f"`std run` wrote {len(runs)} work.run rows, not 1: {runs}"
        run = runs[0]
        assert run["status"] == "done", run
        assert run["binding_id"] == self.binding_id, run
        return run

    # ---- reading work.*
    def mappings(self) -> list[dict[str, Any]]:
        """Every value_mapping row of the binding, current or closed, oldest first."""
        return self.rows(MAPPING_SQL, [self.binding_id])

    def current(self) -> dict[str, dict[str, Any]]:
        """The current mapping (`valid_to IS NULL`) of every value, by norm value."""
        return {m["norm_value"]: m for m in self.mappings() if m["valid_to"] is None}

    def event_count(self) -> int:
        return int(self.scalar("SELECT count(*) AS n FROM work.decision_event"))

    def distinct_values(self) -> int:
        return int(
            self.scalar(
                "SELECT count(*) AS n FROM work.observed_value WHERE binding_id = %s",
                [self.binding_id],
            )
        )

    def non_final_now(self) -> int:
        """The number of values whose current mapping is needs_review, ambiguous or unresolved:
        what step 5 re-evaluates when the fingerprint changed."""
        return sum(1 for m in self.current().values() if m["state"] in NON_FINAL)

    def clock(self) -> Any:
        """The database clock (the time axis of valid_from, D33)."""
        return self.scalar("SELECT clock_timestamp() AS t")

    # ---- the source
    def add_source_values(self, norms: list[str]) -> None:
        with self.source() as conn, conn.cursor() as cur:
            cur.executemany(
                "INSERT INTO public.t (v) VALUES (%s)",
                [(s,) for n in norms for s in spellings(n, 2)],
            )

    # ---- reference data (stdref, committed; removed by `world` at the end)
    def plant_entity(self, names: list[str]) -> int:
        """An active `skill` entity with these trusted global names (name text = norm name)."""
        with self.ref() as conn:
            row = conn.execute("SELECT nextval('ref.entity_id_seq')").fetchone()
            assert row is not None
            entity_id = int(row[0])
            conn.execute(
                "INSERT INTO ref.entity (entity_id, entity_type, status, version, created_event_id)"
                " VALUES (%s, %s, 'active', 1, 0)",
                [entity_id, ENTITY_TYPE],
            )
            for n in names:
                self._plant_name(conn, entity_id, n)
        self.planted_entities.append(entity_id)
        return entity_id

    @staticmethod
    def _plant_name(conn: psycopg.Connection[Any], entity_id: int, norm: str) -> None:
        conn.execute(
            "INSERT INTO ref.entity_name (entity_id, entity_type, name, norm_name, name_type, "
            "source_kind, trusted) VALUES (%s, %s, %s, %s, 'alias', 'p1s06', true)",
            [entity_id, ENTITY_TYPE, norm, norm],
        )

    def plant_alias(self, norm: str, entity_id: int) -> int:
        """What the alias handler of the plan does (the handler itself is not built in Phase 1):
        a work event `alias.add` that is applied, a trusted global name on the entity in stdref and
        the event in `ref.applied_event`. Returns the event ID.

        The event ID is chosen above every ID of `ref.applied_event` (that table is shared by the
        session's tests, and the fingerprint reads max(event_id)); the identity sequence of
        work.decision_event is moved past it, so later events of the run do not collide."""
        with self.ref() as ref, self.work() as work:
            row = ref.execute("SELECT coalesce(max(event_id), 0) FROM ref.applied_event").fetchone()
            assert row is not None
            event_id = (
                max(int(row[0]), self.scalar("SELECT max(event_id) AS n FROM work.decision_event"))
                + 1
            )
            work.execute(
                "INSERT INTO work.decision_event (event_id, actor, actor_type, action, "
                "subject_kind, subject_id, payload) OVERRIDING SYSTEM VALUE "
                "VALUES (%s, 'p1-s06', 'human', 'alias.add', 'entity', %s, %s)",
                [event_id, str(entity_id), json.dumps({"entity_id": entity_id, "norm_name": norm})],
            )
            work.execute(
                "INSERT INTO work.outbox_state (event_id, applied_at) VALUES (%s, now())",
                [event_id],
            )
            work.execute(
                "SELECT setval(pg_get_serial_sequence('work.decision_event', 'event_id'), %s)",
                [event_id],
            )
            self._plant_name(ref, entity_id, norm)
            ref.execute("INSERT INTO ref.applied_event (event_id) VALUES (%s)", [event_id])
        self.planted_events.append(event_id)
        return event_id

    def new_policy_version(self) -> None:
        """Append a version of the type's policy with the same values (the table is append-only);
        only the policy version of the fingerprint changes."""
        with self.work() as work:
            event = work.execute(
                "INSERT INTO work.decision_event (actor, actor_type, action, subject_kind, "
                "subject_id, reason) VALUES ('p1-s06', 'system', 'policy.change', 'policy', %s, "
                "'new version, same values') RETURNING event_id",
                [ENTITY_TYPE],
            ).fetchone()
            assert event is not None
            event_id = event["event_id"]
            work.execute(
                "INSERT INTO work.match_policy_version (entity_type, version, error_target, "
                "audit_rate, enabled_tiers, tier0_paused, event_id) "
                "SELECT entity_type, version + 1, error_target, audit_rate, enabled_tiers, "
                "tier0_paused, %s FROM work.match_policy WHERE entity_type = %s",
                [event_id, ENTITY_TYPE],
            )


def build_binding(work_db: WorkDb) -> int:
    """A source_db row as `std profile run` writes it and a confirmed `skill` atomic binding of
    `public.t.v` (no context), written with std_admin."""
    with psycopg.connect(work_db.admin_url(), autocommit=True) as conn:
        ev = conn.execute(
            "INSERT INTO work.decision_event (actor, actor_type, action, subject_kind, subject_id) "
            "VALUES ('p1-s06', 'system', 'binding.confirm', 'binding', 'p1-s06') RETURNING event_id"
        ).fetchone()
        db = conn.execute(
            "INSERT INTO work.source_db (name, kind, env_prefix) VALUES (%s, 'postgres', %s) "
            "RETURNING db_id",
            [NAME, f"SRC_{NAME.upper()}_"],
        ).fetchone()
        assert ev is not None and db is not None
        row = conn.execute(
            "INSERT INTO work.source_binding (db_id, schema_name, table_name, column_name, "
            "data_type, entity_type, value_format, context, status, event_id) "
            "VALUES (%s, 'public', 't', 'v', 'text', %s, 'atomic', '{}'::jsonb, 'confirmed', %s) "
            "RETURNING binding_id",
            [db[0], ENTITY_TYPE, ev[0]],
        ).fetchone()
    assert row is not None
    return int(row[0])


@contextlib.contextmanager
def world(
    refdb: PgServer,
    src_pg: PgServer,
    work_db: WorkDb,
    tmp_path: Path,
    *,
    resolved: int = 8,
    ambiguous: int = 3,
    unresolved: int = 6,
    bulk: int = 0,
) -> Iterator[World]:
    """The world of one test. The first run is expected to give `resolved` values with exactly one
    entity, `ambiguous` values with two, `unresolved` values with none, and one blank value
    (`invalid`); `N = resolved + ambiguous + unresolved + 1` distinct values. `bulk` more rows with
    distinct random values that no entity has (a source large enough for a run to last)."""
    prefix = f"zz p1s06 {uuid.uuid4().hex[:10]}"
    with source_database(src_pg) as db:
        env = write_env(tmp_path / "env", refdb=refdb, work_db=work_db.name, src_pg=db)
        w = World(refdb, db, work_db, env, build_binding(work_db), prefix)
        try:
            with w.source() as conn:
                conn.execute("CREATE TABLE public.t (id serial PRIMARY KEY, v text)")
            groups = {
                "resolved": [f"{prefix} r{i}" for i in range(resolved)],
                "ambiguous": [f"{prefix} a{i}" for i in range(ambiguous)],
                "unresolved": [f"{prefix} u{i}" for i in range(unresolved)],
            }
            for norm in groups["resolved"]:
                w.entity_of[norm] = w.plant_entity([norm])
            for norm in groups["ambiguous"]:
                w.plant_entity([norm])
                w.plant_entity([norm])
            for state, norms in groups.items():
                w.expected.update({n: state for n in norms})
                w.add_source_values(norms)
            blanks = ["", "   ", "", "\t"]
            with w.source() as conn, conn.cursor() as cur:
                cur.executemany("INSERT INTO public.t (v) VALUES (%s)", [(b,) for b in blanks])
            w.expected[""] = "invalid"
            w.blanks = len(blanks)
            if bulk:
                with w.source() as conn:
                    conn.execute(
                        "INSERT INTO public.t (v) SELECT %s || ' b' || md5(g::text) "
                        "FROM generate_series(1, %s) g",
                        [prefix, bulk],
                    )
            yield w
        finally:
            with w.ref() as ref:
                ref.execute(
                    "DELETE FROM ref.entity_name WHERE entity_id = ANY(%s)", [w.planted_entities]
                )
                ref.execute(
                    "DELETE FROM ref.entity WHERE entity_id = ANY(%s)", [w.planted_entities]
                )
                ref.execute(
                    "DELETE FROM ref.applied_event WHERE event_id = ANY(%s)", [w.planted_events]
                )


# --------------------------------------------------------------------------- locks and counts


def lock_held(w: World) -> bool:
    """True while a session of this work database holds the advisory lock of step 2,
    `pg_try_advisory_lock(hashtext('std.run'), binding_id)`, which pg_locks shows as classid =
    the first key and objid = the second."""
    return bool(
        w.scalar(
            "SELECT count(*) > 0 AS held FROM pg_locks WHERE locktype = 'advisory' AND granted "
            "AND objsubid = 2 AND database = (SELECT oid FROM pg_database WHERE datname = "
            "current_database()) AND classid = (hashtext('std.run')::bigint & 4294967295)::oid "
            "AND objid = (%s::bigint & 4294967295)::oid",
            [w.binding_id],
        )
    )


def wait_until(cond: Callable[[], bool], what: str, timeout: float = 900.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if cond():
            return
        time.sleep(0.05)
    raise AssertionError(f"timed out after {timeout:.0f} s waiting for {what}")


def state_count(counts: dict[str, Any], state: str) -> Any:
    """The number a run's `counts` gives for `state`. The plan says only that "counts per state go
    to run.counts": the number is read at the top level (`{"resolved": 8}`) or one level down
    (`{"states": {"resolved": 8}}`), progress.md choice 7."""
    if isinstance(counts.get(state), int):
        return counts[state]
    for value in counts.values():
        if isinstance(value, dict) and isinstance(value.get(state), int):
            return value[state]
    return None
