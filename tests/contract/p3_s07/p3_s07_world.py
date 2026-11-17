"""Helpers of the P3-S07 contract tests (40-phase-3.md P3-S07, propagation to source databases and
point-in-time queries; D18, #41, D33, #19).

Scope (owner, 2026-11-15): the embedder, the reranker and the decision model are not available. No
test of this step needs one: values are mapped by tier 0 (`std run --binding`, lexical) or by a
reviewer, so none is blocked-owner and nothing is skipped. No test needs a real source database
either (G-SRC: no input source databases exist): every source is a test container (the session's
`src_pg` and `src_ch`, or a PostgreSQL container the test starts and stops itself).

The plan names `propagate(bindings_changed)` called at the end of every command that changes current
mappings (`review pull`, `entity merge`, `entity split` reviews, `release apply` impact decisions),
`writeback apply` for mode D or W bindings with a confirmed action, one `writeback.apply` event per
binding "linked to the triggering event in the payload", "stdwork only" for mode R, the table
`work.writeback_pending(binding_id, since, reason)`, `std writeback apply --pending`, and
`std entity at --binding B --value V [--context JSON] --date D` with JSON output (the mapping
valid at D, the entity as written, the survivor as of D, the entity's names valid at D, the
events involved). It names no JSON key, no payload key, no exit code. The surface the tests use is
the smallest one; every choice is an owner item in evidence/P3-S07/progress.md:

- The command that triggers propagation (`std entity merge`, `std review pull --type skill`) is
  checked right after it ends: no `std events apply`, no `std writeback apply` in between (T01:
  "no extra command"). The source must show the survivor of a merge at once, so the command applies
  the outbox before it propagates.
- `std entity at` prints one JSON document on stdout. The tests read it key-agnostic: the entity
  IDs, the event IDs and the name texts that appear anywhere in it. Entity IDs are made at 5,000,001
  and up, event IDs at 7,000,001 and up (the test moves both sequences), so no other number of the
  document can be taken for one of them.
- The `writeback.apply` event "linked to the triggering event in the payload": an ID of an event
  that the command made appears as a value in the payload (an integer or its decimal text), and the
  binding ID appears as a value too (P1-S09: "payload: binding, batch, counts").
- After `std writeback apply --pending` has written the binding, `work.writeback_pending` has no
  row of it (the table has no other column that could say "done").

The world is a fresh stdref (`fresh_stdref`) with `skill` entities planted by the test's own SQL
(the migrations of stdref are done by `std db migrate`; the entities and their trusted names are
the planted input), a source table `public.t (id, skills)` of PostgreSQL or `t (id, skills,
country, note)` of ClickHouse, the confirmed binding of `t.skills` with write mode D (W in T03, R in
T05) and the DBA's script run (P1-S08), then `std run --binding` (tier 0). Nothing here imports
`standard.*` (03 §2). Expected values come from the plan's text and the planted input (L2).
"""

from __future__ import annotations

import contextlib
import json
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import p1_s04_world as s04
import psycopg
from contract.p0_s07.p0_s07_refdata import fresh_stdref
from contract.p1_s13.p1_s13_world import Rest
from contract.p2_s10.p2_s10_world import owner_run
from contract.p3_s04.p3_s04_world import add_argilla, plant_binding, rows
from contract.p3_s05.p3_s05_world import merge_args
from p1_s04_world import PG_NAME, make_env, pg_insert, pg_logins, pg_run, pg_source, set_env
from p1_s08_world import prepare
from p1_s09_world import apply_ok as pg_apply_ok
from p1_s09_world import connect, dba_script, n_tup_upd, open_source, quiesce
from p1_s12_world import ch_world, create_atomic_table, read_atomic
from support import gen
from support.cli import run_std
from support.containers import (
    DOCKER_IP,
    IMAGES,
    SRC_PG_NAME,
    ChServer,
    HttpService,
    PgServer,
    WorkDb,
    _connect_check,
    _host_port,
    _start,
    _wait_pg,
)

ENTITY_TYPE = "skill"
DATASET = "std_review_skill"
ENTITY_BASE = 5_000_000  # the first planted entity gets 5,000,001
EVENT_BASE = 7_000_000  # the first work event gets 7,000,001
FILLER = "x" * 40


@dataclass
class Prop:
    """A source (PostgreSQL or ClickHouse) with the confirmed binding of `t.skills` and a fresh
    stdref. `read` gives `(id, skills, skills_std_id, skills_std_status)` of every source row."""

    kind: str
    env: Path
    ref_url: str  # admin URL of the fresh stdref
    work_db: WorkDb
    binding_id: int
    tag: str
    read: Callable[[], list[tuple[Any, ...]]]
    apply: Callable[[], None]  # `std writeback apply --binding ID`, which must exit 0
    updated: Callable[[], int] | None = None  # PostgreSQL: n_tup_upd of the source table
    source: Any = None  # PostgreSQL: the server handle of the source database

    @property
    def work_url(self) -> str:
        return self.work_db.admin_url()

    def state(self) -> dict[int, tuple[int | None, str | None]]:
        """Row id -> (ID, status) as the source shows them."""
        return {int(r[0]): (r[2], r[3]) for r in self.read()}

    def plant(self, *names: str) -> int:
        return plant_skill(self.ref_url, *names)

    def run(self) -> None:
        std_ok(self.env, "run", "--binding", str(self.binding_id))

    def value_ids(self) -> dict[str, int]:
        found = rows(
            self.work_url,
            "SELECT norm_value, value_id FROM work.observed_value WHERE binding_id = %s",
            (self.binding_id,),
        )
        return {str(n): int(v) for n, v in found}


# --------------------------------------------------------------------------- the CLI


def std_ok(env: Path, *args: str) -> str:
    r = run_std(list(args), env)
    text = (r.stdout or "") + (r.stderr or "")
    assert r.returncode == 0, f"`std {' '.join(args)}` exited {r.returncode}:\n{text[-2000:]}"
    return text


def merge(env: Path, a: int, b: int) -> tuple[int, str]:
    """`std entity merge --from a --into b` under a terminal (owner-only): (exit code, output)."""
    return owner_run(env, merge_args(a, b))


def entity_at(env: Path, binding_id: int, value: str, when: datetime) -> Any:
    """`std entity at --binding B --value V --date D`: it must exit 0 and print JSON."""
    r = run_std(
        [
            "entity",
            "at",
            "--binding",
            str(binding_id),
            "--value",
            value,
            "--date",
            when.isoformat(),
        ],
        env,
    )
    assert r.returncode == 0, (
        f"`std entity at --date {when.isoformat()}` exited {r.returncode}:\n"
        f"{((r.stdout or '') + (r.stderr or ''))[-2000:]}"
    )
    try:
        return json.loads(r.stdout)
    except ValueError as exc:
        raise AssertionError(f"`std entity at` did not print JSON: {r.stdout[-1000:]!r}") from exc


# --------------------------------------------------------------------------- reading the output


def ints_in(obj: Any) -> set[int]:
    """Every integer that appears as a value (or as a decimal text, or as a key) in a JSON value."""
    if isinstance(obj, bool):
        return set()
    if isinstance(obj, int):
        return {obj}
    if isinstance(obj, str):
        return {int(obj)} if obj.isdigit() else set()
    found: set[int] = set()
    if isinstance(obj, dict):
        for key, value in obj.items():
            found |= ints_in(key) | ints_in(value)
    elif isinstance(obj, list):
        for value in obj:
            found |= ints_in(value)
    return found


def text_of(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, default=str)


# --------------------------------------------------------------------------- the databases


def ref_app_url(renv: Path) -> str:
    """The `STD_REF_URL` of the `.env` of a fresh stdref."""
    for line in renv.read_text(encoding="utf-8").splitlines():
        if line.startswith("STD_REF_URL="):
            return line.partition("=")[2]
    raise AssertionError(f"no STD_REF_URL in {renv}")


def prepare_ids(ref_url: str, work_url: str) -> None:
    """Entity IDs and work event IDs start high, so that no other number is taken for one."""
    rows(ref_url, "SELECT setval('ref.entity_id_seq', %s)", (ENTITY_BASE,))
    rows(
        work_url,
        "SELECT setval(pg_get_serial_sequence('work.decision_event', 'event_id'), %s)",
        (EVENT_BASE,),
    )


def plant_skill(ref_url: str, *names: str) -> int:
    """An active `skill` entity in stdref with these trusted global names (lower case, single
    spaced, so the name text is its normalized text). The first is a `common` name, the others
    aliases. IDs come from the sequence, as the plan's allocator gives them."""
    with psycopg.connect(ref_url, autocommit=True) as conn:
        row = conn.execute("SELECT nextval('ref.entity_id_seq')").fetchone()
        assert row is not None
        eid = int(row[0])
        conn.execute(
            "INSERT INTO ref.entity (entity_id, entity_type, status, version, created_event_id) "
            "VALUES (%s, %s, 'active', 1, 0)",
            (eid, ENTITY_TYPE),
        )
        for i, name in enumerate(names):
            conn.execute(
                "INSERT INTO ref.entity_name (entity_id, entity_type, name, norm_name, name_type, "
                "source_kind, trusted) VALUES (%s, %s, %s, %s, %s, 'p3s07', true)",
                (eid, ENTITY_TYPE, name, name, "common" if i == 0 else "alias"),
            )
    return eid


def new_tag() -> str:
    return f"zz{uuid.uuid4().hex[:8]}"


def db_now(url: str) -> datetime:
    (row,) = rows(url, "SELECT clock_timestamp()")
    assert isinstance(row[0], datetime)
    return row[0]


def decision_events(work_url: str, after: int = 0) -> list[dict[str, Any]]:
    keys = ("event_id", "actor", "actor_type", "action", "subject_kind", "subject_id", "payload")
    found = rows(
        work_url,
        "SELECT event_id, actor, actor_type, action, subject_kind, subject_id, payload "
        "FROM work.decision_event WHERE event_id > %s ORDER BY event_id",
        (after,),
    )
    return [dict(zip(keys, r, strict=True)) for r in found]


def last_event(work_url: str) -> int:
    (row,) = rows(work_url, "SELECT coalesce(max(event_id), 0) FROM work.decision_event")
    return int(row[0])


def pending_rows(work_url: str) -> list[tuple[Any, ...]]:
    return rows(
        work_url, "SELECT binding_id, since, reason FROM work.writeback_pending ORDER BY binding_id"
    )


def current_entities(work_url: str, binding_id: int) -> dict[str, int | None]:
    """norm_value -> entity_id of the current mapping of every value of the binding."""
    found = rows(
        work_url,
        "SELECT v.norm_value, m.entity_id FROM work.value_mapping m "
        "JOIN work.observed_value v USING (value_id) WHERE v.binding_id = %s "
        "AND m.valid_to IS NULL",
        (binding_id,),
    )
    return {str(n): (None if e is None else int(e)) for n, e in found}


def redirects(ref_url: str) -> list[tuple[int, int]]:
    return [
        (int(a), int(b))
        for a, b in rows(
            ref_url,
            "SELECT old_entity_id, new_entity_id FROM ref.entity_redirect ORDER BY old_entity_id",
        )
    ]


def check_link(p: Prop, after: int, trigger_actions: tuple[str, ...]) -> None:
    """After the command: exactly one `writeback.apply` event of the binding, made by the command,
    whose payload names the binding and an event that the command made (the trigger)."""
    new = decision_events(p.work_url, after)
    applied = [e for e in new if e["action"] == "writeback.apply"]
    assert len(applied) == 1, (
        f"{len(applied)} writeback.apply events after the command, expected 1 per binding: "
        f"{[(e['event_id'], e['subject_kind'], e['subject_id']) for e in applied]}"
    )
    triggers = {e["event_id"] for e in new if e["action"] in trigger_actions}
    assert triggers, f"the command made no {trigger_actions} event: {[e['action'] for e in new]}"
    named = ints_in(applied[0]["payload"])
    assert p.binding_id in named, f"the payload does not name binding {p.binding_id}: {named}"
    assert triggers & named, (
        f"the payload of the writeback.apply event names none of the trigger events {triggers}: "
        f"{applied[0]['payload']}"
    )


# --------------------------------------------------------------------------- the PostgreSQL world


def pg_reader(db: PgServer) -> Callable[[], list[tuple[Any, ...]]]:
    def read() -> list[tuple[Any, ...]]:
        with connect(db) as conn:
            return [
                tuple(r)
                for r in conn.execute(
                    "SELECT id, skills, skills_std_id, skills_std_status FROM public.t ORDER BY id"
                ).fetchall()
            ]

    return read


@contextlib.contextmanager
def pg_prop(
    refdb: PgServer,
    src_pg: PgServer,
    work_db: WorkDb,
    tmp_path: Path,
    tag: str,
    values: list[str],
    *,
    mode: str = "D",
    svc: HttpService | None = None,
) -> Iterator[Prop]:
    """`public.t (id, skills)` with one row per element of `values`, the confirmed binding with
    write mode `mode` (D or W) and column action, the DBA's script run. Nothing is mapped yet."""
    (tmp_path / "data").mkdir()
    with contextlib.ExitStack() as stack:
        renv, ref_url = stack.enter_context(
            fresh_stdref(refdb, work_db, tmp_path / "refenv", tmp_path / "data")
        )
        db, login = open_source(stack, src_pg, mode)
        pg_run(db, ["CREATE TABLE public.t (id int PRIMARY KEY, skills text)"])
        pg_insert(db, "public.t", ["id", "skills"], list(enumerate(values, 1)))
        env = make_env(tmp_path, refdb, work_db, src_pg=db)
        set_env(env, STD_REF_URL=ref_app_url(renv))
        if svc is not None:
            add_argilla(env, svc)
        binding_id = prepare(env, work_db, PG_NAME, "t", "skills", mode)
        dba_script(env, db, work_db, binding_id, login)
        prepare_ids(ref_url, work_db.admin_url())
        yield Prop(
            "pg", env, ref_url, work_db, binding_id, tag, pg_reader(db),
            lambda: pg_apply_ok(env, binding_id), lambda: n_tup_upd(db), db,
        )  # fmt: skip


@dataclass
class ModeR:
    prop: Prop
    db: PgServer


@contextlib.contextmanager
def pg_read_only(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, tag: str, values: list[str]
) -> Iterator[ModeR]:
    """A PostgreSQL source whose confirmed write mode is R. The app user owns the table (it could
    write), so only the mode keeps the source untouched, as in P1-S04 T02."""
    (tmp_path / "data").mkdir()
    with (
        fresh_stdref(refdb, work_db, tmp_path / "refenv", tmp_path / "data") as (renv, ref_url),
        pg_logins(src_pg, 1) as [(user, password)],
        pg_source(src_pg, [(user, password)]) as db,
    ):
        pg_run(
            db,
            [
                "CREATE TABLE public.t (id int PRIMARY KEY, skills text)",
                f'ALTER TABLE public.t OWNER TO "{user}"',
            ],
        )
        pg_insert(db, "public.t", ["id", "skills"], list(enumerate(values, 1)))
        env = make_env(tmp_path, refdb, work_db, src_pg=db)
        set_env(env, STD_REF_URL=ref_app_url(renv))
        binding_id = s04.confirmed_binding(env, work_db, PG_NAME, "t", "skills")
        code, printed = s04.owner_run(
            env, s04.writemode_confirm_args(PG_NAME, "R"), s04.writemode_text(PG_NAME, "R")
        )
        assert code == 0, f"`std writemode confirm --mode R` exited {code}:\n{printed[-2000:]}"
        s04.as_user(env, SRC_PG_NAME, user, password)
        prepare_ids(ref_url, work_db.admin_url())
        prop = Prop("pg", env, ref_url, work_db, binding_id, tag, lambda: [], lambda: None, None)
        yield ModeR(prop, db)


def source_counters(db: PgServer) -> dict[str, Any]:
    """The 03 §10 proof for PostgreSQL: `pg_stat_user_tables` (n_tup_ins, n_tup_upd, n_tup_del) and
    `information_schema.columns` of the schema, read once no other session is connected."""
    quiesce(db)
    with connect(db, autocommit=True) as conn:
        return {
            "tuples": conn.execute(
                "SELECT relname, n_tup_ins, n_tup_upd, n_tup_del FROM pg_stat_user_tables "
                "WHERE schemaname = 'public' ORDER BY relname"
            ).fetchall(),
            "columns": conn.execute(
                "SELECT table_name, column_name, data_type FROM information_schema.columns "
                "WHERE table_schema = 'public' ORDER BY table_name, ordinal_position"
            ).fetchall(),
            "rows": conn.execute("SELECT * FROM public.t ORDER BY 1").fetchall(),
        }


def write_batches(work_url: str, binding_id: int) -> int:
    (row,) = rows(
        work_url, "SELECT count(*) FROM work.write_batch WHERE binding_id = %s", (binding_id,)
    )
    return int(row[0])


# --------------------------------------------------------------------------- a source that stops


@contextlib.contextmanager
def own_pg_server() -> Iterator[PgServer]:
    """A PostgreSQL 16.15 container of the test's own (the session's source server stays up for the
    other tests): same image, digest and limits as the `src_pg` fixture."""
    image, digest = IMAGES["src_pg"]
    password = gen.secret()
    env = {"POSTGRES_USER": "src_admin", "POSTGRES_PASSWORD": password, "POSTGRES_DB": "src"}
    c = _start("src_pg", f"{image}@{digest}", port=5432, env=env, digest=digest)
    try:
        _wait_pg(c, "src_pg", "src_admin", "src")
        srv = PgServer("src_pg", DOCKER_IP, _host_port(c, 5432), "src_admin", password, "src", c)
        _connect_check(srv.admin_url("src"), "src_pg")
        yield srv
    finally:
        c.stop()


def stop_source(srv: PgServer) -> None:
    srv.container.get_wrapped_container().stop()


def restart_source(srv: PgServer, p: Prop) -> None:
    """Start the stopped container again. Docker gives it a new host port: the server handles
    and the `.env` of the world follow it (the data stays: it is the same container)."""
    srv.container.get_wrapped_container().start()
    port = _host_port(srv.container, 5432)
    srv.port = p.source.port = port
    _wait_pg(srv.container, "src_pg", "src_admin", "src")
    set_env(p.env, **{f"SRC_{SRC_PG_NAME}_PORT": str(port)})


# --------------------------------------------------------------------------- point in time


@dataclass
class Pit:
    """A fresh stdref and a PostgreSQL source `public.t (id, v)` with a confirmed binding of `t.v`
    (a `skill` column); no mode, no column action: only mappings are made."""

    env: Path
    ref_url: str
    work_db: WorkDb
    binding_id: int

    @property
    def work_url(self) -> str:
        return self.work_db.admin_url()


@contextlib.contextmanager
def pit_world(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, values: list[str]
) -> Iterator[Pit]:
    (tmp_path / "data").mkdir()
    with (
        fresh_stdref(refdb, work_db, tmp_path / "refenv", tmp_path / "data") as (renv, ref_url),
        pg_source(src_pg) as db,
    ):
        pg_run(db, ["CREATE TABLE public.t (id serial PRIMARY KEY, v text)"])
        pg_insert(db, "public.t", ["v"], [(v,) for v in values])
        env = make_env(tmp_path, refdb, work_db, src_pg=db)
        set_env(env, STD_REF_URL=ref_app_url(renv))
        prepare_ids(ref_url, work_db.admin_url())
        yield Pit(env, ref_url, work_db, plant_binding(work_db, ENTITY_TYPE))


def review_change(work_url: str, value_id: int, entity_id: int) -> tuple[int, datetime]:
    """What `std review pull` writes for a reviewer who changes a value's entity: a `review.approve`
    event by a human, the current mapping closed and a `resolved` one opened, both at one instant.
    Returns (the event, the instant). The plan does not say how a review reaches a value that tier 0
    resolved, so the test makes the rows itself."""
    with psycopg.connect(work_url, autocommit=True) as conn:
        ev = conn.execute(
            "INSERT INTO work.decision_event (actor, actor_type, action, subject_kind, subject_id) "
            "VALUES ('p3s07-reviewer', 'human', 'review.approve', 'value', %s) RETURNING event_id",
            (str(value_id),),
        ).fetchone()
        old = conn.execute(
            "SELECT mapping_id, tier, ref_fingerprint FROM work.value_mapping "
            "WHERE value_id = %s AND valid_to IS NULL",
            (value_id,),
        ).fetchone()
        now = conn.execute("SELECT clock_timestamp()").fetchone()
        assert ev is not None and old is not None and now is not None
        conn.execute("UPDATE work.value_mapping SET valid_to = %s WHERE mapping_id = %s",
                     (now[0], old[0]))  # fmt: skip
        conn.execute(
            "INSERT INTO work.value_mapping (value_id, state, entity_id, match_type, method, tier, "
            "ref_fingerprint, event_id, valid_from) "
            "VALUES (%s, 'resolved', %s, 'exact', 'review', %s, %s, %s, %s)",
            (value_id, entity_id, old[1], old[2], ev[0], now[0]),
        )
    return int(ev[0]), now[0]


def mapping_history(work_url: str, value_id: int) -> list[dict[str, Any]]:
    keys = ("mapping_id", "entity_id", "event_id", "valid_from", "valid_to")
    found = rows(
        work_url,
        "SELECT mapping_id, entity_id, event_id, valid_from, valid_to FROM work.value_mapping "
        "WHERE value_id = %s ORDER BY mapping_id",
        (value_id,),
    )
    return [dict(zip(keys, r, strict=True)) for r in found]


def valid_at(history: list[dict[str, Any]], when: datetime) -> list[dict[str, Any]]:
    """The mapping rows with `valid_from <= when < valid_to` (40-phase-3.md P3-S07): the test's own
    point-in-time rule."""
    return [
        h
        for h in history
        if h["valid_from"] <= when and (h["valid_to"] is None or when < h["valid_to"])
    ]


# --------------------------------------------------------------------------- the ClickHouse world


@contextlib.contextmanager
def ch_prop(
    refdb: PgServer,
    src_ch: ChServer,
    work_db: WorkDb,
    tmp_path: Path,
    tag: str,
    values: list[str],
    *,
    svc: HttpService | None = None,
) -> Iterator[Prop]:
    """`<fresh database>.t (id, skills, country, note)` with one row per element of `values`, the
    confirmed binding in mode D (the app user is restricted as the plan says), the DBA's script
    run."""
    (tmp_path / "data").mkdir()
    data = [[i, v, None, FILLER] for i, v in enumerate(values, 1)]
    with (
        fresh_stdref(refdb, work_db, tmp_path / "refenv", tmp_path / "data") as (renv, ref_url),
        ch_world(
            refdb, src_ch, work_db, tmp_path, build=lambda c, d: create_atomic_table(c, d, data)
        ) as w,
    ):
        set_env(w.env, STD_REF_URL=ref_app_url(renv))
        if svc is not None:
            add_argilla(w.env, svc)
        prepare_ids(ref_url, work_db.admin_url())

        def read() -> list[tuple[Any, ...]]:
            return [(r[0], r[1], r[3], r[4]) for r in read_atomic(w)]

        yield Prop("ch", w.env, ref_url, work_db, w.binding_id, tag, read, w.apply_ok)


# --------------------------------------------------------------------------- the review queue


def review_answer(entity_id: int) -> dict[str, Any]:
    """The answers of one review record: another entity than the candidates, by its ID (P2-S07)."""
    return {
        "choice": "other_entity",
        "match_type": "exact",
        "alias_scope": "binding",
        "other_entity_id": str(entity_id),
    }


def answer_in_argilla(p: Prop, svc: HttpService, answers: dict[str, int]) -> None:
    """`std review push --type skill`, then a reviewer submits `norm value -> entity` through the
    Argilla REST API. The dataset of an earlier test is removed first (its name is fixed by the
    type; it is the tests' own data)."""
    rest = Rest(svc)
    rest.wait_ready()
    old = rest.dataset(DATASET)
    if old is not None:
        rest.ok("DELETE", f"/api/v1/datasets/{old['id']}")
    std_ok(p.env, "review", "push", "--type", ENTITY_TYPE)
    records = {
        int(r["metadata"]["value_id"]): r for r in rest.records(rest.must_dataset(DATASET)["id"])
    }
    ids = p.value_ids()
    reviewer = rest.new_user()
    for norm, entity in answers.items():
        rest.submit(reviewer, records[ids[norm]]["id"], review_answer(entity), "submitted")
