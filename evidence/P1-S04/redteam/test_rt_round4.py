"""Red team probe P1-S04, round 4: RT-11 re-check and five more attacks.

Run from the repository root: `pytest evidence/P1-S04/redteam/test_rt_round4.py -s`
Every test prints `R4-n ...` lines; the report quotes them.
"""

from __future__ import annotations

import concurrent.futures
import os
import random
import sys
from pathlib import Path
from typing import Any

import psycopg
import pytest

REPO = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(REPO / "tests"), str(REPO / "tests" / "contract" / "p1_s04")]

# The two settings of tests/conftest.py that testcontainers reads at import time (not loaded here).
os.environ["RYUK_CONTAINER_IMAGE"] = (
    "testcontainers/ryuk:0.8.1"
    "@sha256:bf3f74a47dee0acda89aba4b2fc9c7fdcf994a084db02a2d06566f07baae022e"
)
os.environ["TESTCONTAINERS_RYUK_DISABLED"] = "true"

from p1_s04_world import (  # noqa: E402
    PG_NAME,
    action_confirm_args,
    action_text,
    column_action,
    confirm_binding,
    confirmed_binding,
    events,
    make_env,
    noise,
    out,
    owner_run,
    pg_insert,
    pg_run,
    pg_source,
    pg_table_state,
    run_ok,
    source_db,
    writemode_confirm_args,
    writemode_text,
)
from support.cli import run_std  # noqa: E402
from support.containers import PgServer, WorkDb  # noqa: E402

pytest_plugins = ["support.containers"]


def check(condition: object, what: str = "") -> None:
    """Like assert, without S101 (this folder is outside the tests/ ruff exemption)."""
    if not condition:
        raise AssertionError(what)


@pytest.fixture
def rng() -> random.Random:
    seed = 20261118
    print("seed", seed)
    return random.Random(seed)  # noqa: S311  # probe data, not security; red team probe, no approval needed; review 2026-12-18


def set_status(work: WorkDb, binding_id: int, status: str) -> None:
    with psycopg.connect(work.admin_url(), autocommit=True) as conn:
        conn.execute(
            "UPDATE work.source_binding SET status = %s WHERE binding_id = %s", [status, binding_id]
        )


def test_r4_1_rt11_confirm_on_rejected_binding(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    with pg_source(src_pg) as db:
        pg_run(db, ["CREATE TABLE public.t (id int PRIMARY KEY, skills text)"])
        pg_insert(db, "public.t", ["id", "skills"], list(enumerate(noise(rng, 30), 1)))
        env = make_env(tmp_path, refdb, work_db, src_pg=db)
        b = confirmed_binding(env, work_db, PG_NAME, "t", "skills")
        run_ok(env, ["actions", "suggest", "--binding", str(b)])
        before = column_action(work_db, b)
        for status in ("rejected", "suggested"):
            set_status(work_db, b, status)
            code, printed = owner_run(
                env, action_confirm_args(b, in_place=True), action_text(b, in_place=True)
            )
            now = column_action(work_db, b)
            print(
                f"R4-1 {status}: exit={code} row_unchanged={now == before} "
                f"events={len(events(work_db, 'action.confirm'))} msg={printed.strip()[-120:]!r}"
            )
            check(code != 0 and now == before)
            r = run_std(["actions", "suggest", "--binding", str(b)], env)
            print(f"R4-1 {status}: suggest exit={r.returncode}")
            check(r.returncode != 0)
        set_status(work_db, b, "confirmed")
        code, _ = owner_run(
            env, action_confirm_args(b, in_place=True), action_text(b, in_place=True)
        )
        row = column_action(work_db, b)
        ev = events(work_db, "action.confirm")
        print(f"R4-1 control confirmed: exit={code} row={row} events={len(ev)}")
        check(code == 0 and row is not None and row["status"] == "confirmed")
        check(row["event_id"] == ev[0]["event_id"])
        # a later reject must stop write-back even with a confirmed action
        set_status(work_db, b, "rejected")
        r = run_std(["writeback", "apply", "--binding", str(b)], env)
        print(f"R4-1 writeback apply after reject: exit={r.returncode} {out(r).strip()[:140]!r}")
        check(r.returncode != 0)


def test_r4_2_mode_r_never_writes(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    with pg_source(src_pg) as db:
        pg_run(db, ["CREATE TABLE public.t (id int PRIMARY KEY, skills text)"])
        pg_insert(db, "public.t", ["id", "skills"], list(enumerate(noise(rng, 30), 1)))
        env = make_env(tmp_path, refdb, work_db, src_pg=db)
        b = confirmed_binding(env, work_db, PG_NAME, "t", "skills")
        run_ok(env, ["actions", "suggest", "--binding", str(b)])
        code, _ = owner_run(
            env, action_confirm_args(b, in_place=False), action_text(b, in_place=False)
        )
        check(code == 0)
        code, _ = owner_run(env, writemode_confirm_args(PG_NAME, "R"), writemode_text(PG_NAME, "R"))
        check(code == 0)
        run_ok(env, ["writemode", "detect", "--db", PG_NAME])  # must not lift R
        row = source_db(work_db, PG_NAME)
        print(
            f"R4-2 after detect: write_mode={row['write_mode']} "
            f"detected={row['write_mode_detected']}"
        )
        check(row["write_mode"] == "R")
        before = pg_table_state(db, "t")
        for args in (
            ["apply", "--binding", str(b)],
            ["plan", "--binding", str(b)],
            ["apply", "--pending"],
            ["apply", "--binding", str(b), "--chunk-rows", "1"],
        ):
            r = run_std(["writeback", *args], env)
            print(f"R4-2 writeback {' '.join(args)}: exit={r.returncode} {out(r).strip()[:110]!r}")
        check(pg_table_state(db, "t") == before, "source table changed in mode R")
        r = run_std(["writeback", "apply", "--binding", str(b)], env)
        check(r.returncode != 0 and "read-only (mode R)" in out(r))


def test_r4_3_no_row_key_variants(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    with pg_source(src_pg) as db:
        pg_run(
            db,
            [
                "CREATE TABLE public.nokey (id int, skills text)",
                "CREATE TABLE public.nullable (id int, skills text)",
                "CREATE UNIQUE INDEX ON public.nullable(id)",
                "CREATE TABLE public.comp (a int, skills text, PRIMARY KEY (a, skills))",
                "CREATE TABLE public.part (id int NOT NULL, skills text)",
                "CREATE UNIQUE INDEX ON public.part(id) WHERE id > 5",
            ],
        )
        for t in ("nokey", "nullable", "comp", "part"):
            cols = ["a", "skills"] if t == "comp" else ["id", "skills"]
            pg_insert(db, f"public.{t}", cols, list(enumerate(noise(rng, 30), 1)))
        env = make_env(tmp_path, refdb, work_db, src_pg=db)
        run_ok(env, ["profile", "run", "--db", PG_NAME])
        run_ok(env, ["bindings", "suggest", "--db", PG_NAME])
        for t in ("nokey", "nullable", "comp", "part"):
            b = confirm_binding(env, work_db, t, "skills")
            msg = run_ok(env, ["actions", "suggest", "--binding", str(b)]).strip()
            code, printed = owner_run(
                env, action_confirm_args(b, in_place=True), action_text(b, in_place=True)
            )
            row = column_action(work_db, b)
            print(
                f"R4-3 {t}: suggest={msg[-60:]!r} in_place_confirm_exit={code} "
                f"status={row['status']} in_place={row['in_place_correction']} "
                f"msg={printed.strip()[-110:]!r}"
            )
            check(code != 0 and row["status"] == "suggested")
            check(not row["in_place_correction"])


def test_r4_4_name_boundary_and_hostile_column(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    cols = {
        "a52": "a" * 52,
        "a53": "a" * 53,
        "hostile": "sk\"il;DROP TABLE x;--'",
        "emoji": "s\U0001f600" * 12,  # 12 * 5 bytes = 60 bytes
        "emoji_ok": "s\U0001f600" * 10,  # 50 bytes
    }
    with pg_source(src_pg) as db:
        for k, c in cols.items():
            q = c.replace('"', '""')
            pg_run(db, [f'CREATE TABLE public.{k} (id int PRIMARY KEY, "{q}" text)'])
            pg_insert(db, f"public.{k}", ["id", c], list(enumerate(noise(rng, 30), 1)))
        env = make_env(tmp_path, refdb, work_db, src_pg=db)
        run_ok(env, ["profile", "run", "--db", PG_NAME])
        run_ok(env, ["bindings", "suggest", "--db", PG_NAME])
        for k, c in cols.items():
            b = confirm_binding(env, work_db, k, c)
            r = run_std(["actions", "suggest", "--binding", str(b)], env)
            row = column_action(work_db, b)
            ids = (row["id_column_name"], row["status_column_name"]) if row else None
            print(
                f"R4-4 {k} bytes={len(c.encode())}: exit={r.returncode} names={ids!r} "
                f"msg={out(r).strip()[:100]!r}"
            )
            if r.returncode == 0:
                check(row is not None)
                check(all(len(n.encode()) <= 63 for n in ids))
            else:
                check(row is None)


def test_r4_5_concurrent_suggest_and_confirmed_stays(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    with pg_source(src_pg) as db:
        pg_run(db, ["CREATE TABLE public.t (id int PRIMARY KEY, skills text)"])
        pg_insert(db, "public.t", ["id", "skills"], list(enumerate(noise(rng, 30), 1)))
        env = make_env(tmp_path, refdb, work_db, src_pg=db)
        b = confirmed_binding(env, work_db, PG_NAME, "t", "skills")

        def go(_: int) -> Any:
            return run_std(["actions", "suggest", "--binding", str(b)], env).returncode

        with concurrent.futures.ThreadPoolExecutor(6) as pool:
            codes = list(pool.map(go, range(6)))
        with psycopg.connect(work_db.admin_url(), autocommit=True) as conn:
            n = conn.execute(
                "SELECT count(*) FROM work.column_action WHERE binding_id = %s", [b]
            ).fetchone()[0]
        print(f"R4-5 six parallel suggests: exits={codes} rows={n} row={column_action(work_db, b)}")
        check(n == 1)
        code, _ = owner_run(
            env, action_confirm_args(b, in_place=False), action_text(b, in_place=False)
        )
        confirmed = column_action(work_db, b)
        run_ok(env, ["actions", "suggest", "--binding", str(b)])
        again = column_action(work_db, b)
        print(f"R4-5 suggest after confirm: exit0 same_row={again == confirmed} row={again}")
        check(code == 0 and again == confirmed and again["in_place_correction"] is False)
        # D1: the event of the stored event_id is the confirm event of this binding
        with psycopg.connect(work_db.admin_url(), autocommit=True) as conn:
            ev = conn.execute(
                "SELECT action, subject_id FROM work.decision_event WHERE event_id = %s",
                [confirmed["event_id"]],
            ).fetchone()
        print(f"R4-5 event of stored event_id: {ev}")
