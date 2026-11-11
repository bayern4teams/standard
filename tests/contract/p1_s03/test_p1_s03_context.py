"""P1-S03 contract test T05 and the other checks of `std bindings set-context` (20-phase-1.md
P1-S03 T05 and "Binding context", D11, #3, #126).

The owner writes the context and confirms it through `set-context` (owner-only). Before it is
stored: no `;` in the text; the full stream query runs with `LIMIT 0` in a read-only transaction
(an error means refused, with the database's message); the join gives at most one row per source row
(`count(*)` of the joined select equals `count(*)` of the table), otherwise the context is rejected
with the measured counts. `--context-sql FILE` holds the JSON object of the plan's example
(progress.md choice 4); the confirmation is `set context <id> <sha256 of the file>` (choice 3).
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import random
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import psycopg
from p1_s03_world import (
    PG_NAME,
    binding,
    confirm_args,
    confirm_text,
    context_json,
    events,
    make_env,
    noise,
    out,
    owner_run,
    pg_insert,
    pg_run,
    pg_scalar,
    pg_source,
    suggest_ok,
)
from support.cli import run_std
from support.containers import PgServer, WorkDb

PEOPLE = 60
DUPLICATED = {1: 3, 2: 2, 3: 2}  # company_id -> rows in the one-to-many table (others: 1)
ONE_TO_MANY = 'LEFT JOIN "public"."sites_many" j ON j."company_id" = s."company_id"'
ONE_TO_ONE = 'LEFT JOIN "public"."sites_one" j ON j."company_id" = s."company_id"'


def context_args(binding_id: int, file: Path) -> list[str]:
    return [
        "bindings", "set-context", "--binding", str(binding_id), "--context-sql", str(file),
        "--actor", "test-owner", "--actor-type", "human",
    ]  # fmt: skip


def context_text(binding_id: int, file: Path) -> str:
    return f"set context {binding_id} {hashlib.sha256(file.read_bytes()).hexdigest()}"


def ctx(join: str) -> dict[str, Any]:
    return {"columns": {"domain": 'j."website"'}, "join": join}


@contextlib.contextmanager
def world(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> Iterator[tuple[Path, int, PgServer]]:
    """People with a company, a one-to-many and a one-to-one sites table in a fresh source
    database, and the suggested binding of `people.skills`."""
    with pg_source(src_pg) as db:
        pg_run(
            db,
            [
                "CREATE TABLE public.people (id int PRIMARY KEY, skills text, company_id int)",
                "CREATE TABLE public.sites_many (company_id int, website text)",
                "CREATE TABLE public.sites_one (company_id int PRIMARY KEY, website text)",
            ],
        )
        words = noise(rng, PEOPLE)
        people = [(i, words[i - 1], (i % 10) + 1) for i in range(1, PEOPLE + 1)]
        pg_insert(db, "public.people", ["id", "skills", "company_id"], people)
        many = [(c, f"c{c}-{k}.example") for c in range(1, 11) for k in range(DUPLICATED.get(c, 1))]
        pg_insert(db, "public.sites_many", ["company_id", "website"], many)
        one = [(c, f"c{c}.example") for c in range(1, 11)]
        pg_insert(db, "public.sites_one", ["company_id", "website"], one)
        env = make_env(tmp_path, refdb, work_db, src_pg=db)
        suggest_ok(env, PG_NAME)
        yield env, binding(work_db, "people", "skills")["binding_id"], db


def counts(db: PgServer, join: str) -> tuple[int, int]:
    """The test's own counts: rows of the joined select, rows of the table."""
    joined = pg_scalar(db, f"SELECT count(*) FROM public.people s {join}")  # noqa: S608
    table = pg_scalar(db, "SELECT count(*) FROM public.people")
    return joined, table


def test_P1_S03_T05_one_to_many_join_is_rejected_with_both_counts(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    with world(refdb, src_pg, work_db, tmp_path, rng) as (env, binding_id, db):
        joined, table = counts(db, ONE_TO_MANY)
        assert joined > table == PEOPLE, f"the fixture does not duplicate rows: {joined}, {table}"
        file = context_json(tmp_path / "many.json", ctx(ONE_TO_MANY))
        args, text = context_args(binding_id, file), context_text(binding_id, file)

        code, printed = owner_run(env, args, text)
        assert code != 0, f"a one-to-many join was accepted:\n{printed[-2000:]}"
        for n in (joined, table):
            assert re.search(rf"(?<!\d){n}(?!\d)", printed), (
                f"the rejection does not name the count {n} (joined {joined}, table {table}):\n"
                f"{printed[-2000:]}"
            )
        assert binding(work_db, "people", "skills")["context"] == {}, "a rejected context was kept"

        # Without a terminal the command is owner-only (02 §4).
        r = run_std(args, env)
        assert r.returncode == 3, f"exit {r.returncode} without a TTY, not 3:\n{out(r)}"


def test_P1_S03_T05_one_to_one_join_is_stored(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    """The control of T05: the same command with a join that keeps one row per source row stores
    the context exactly as the owner wrote it."""
    with world(refdb, src_pg, work_db, tmp_path, rng) as (env, binding_id, db):
        joined, table = counts(db, ONE_TO_ONE)
        assert joined == table == PEOPLE
        spec = ctx(ONE_TO_ONE)
        file = context_json(tmp_path / "one.json", spec)
        args, text = context_args(binding_id, file), context_text(binding_id, file)
        code, printed = owner_run(env, args, text)
        assert code == 0, f"a one-to-one join was refused ({code}):\n{printed[-2000:]}"
        assert binding(work_db, "people", "skills")["context"] == spec


def test_P1_S03_T05_confirm_rejects_a_stored_context_that_duplicates_rows(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    """ "When the binding is confirmed, the app validates": a one-to-many context found in the
    binding at confirmation stops it, with the counts, and no `binding.confirm` event."""
    with world(refdb, src_pg, work_db, tmp_path, rng) as (env, binding_id, db):
        joined, table = counts(db, ONE_TO_MANY)
        with psycopg.connect(work_db.admin_url(), autocommit=True) as conn:
            conn.execute(
                "UPDATE work.source_binding SET context = %s WHERE binding_id = %s",
                [json.dumps(ctx(ONE_TO_MANY)), binding_id],
            )
        args = confirm_args(binding_id, "skill", "atomic", "test-owner")
        code, printed = owner_run(env, args, confirm_text(binding_id, "skill", "atomic"))
        assert code != 0, f"a binding with a one-to-many context was confirmed:\n{printed[-2000:]}"
        for n in (joined, table):
            assert re.search(rf"(?<!\d){n}(?!\d)", printed), (
                f"count {n} missing:\n{printed[-2000:]}"
            )
        assert binding(work_db, "people", "skills")["status"] == "suggested"
        assert events(work_db, "binding.confirm") == []


def test_P1_S03_T05_semicolon_and_invalid_expression_are_refused(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    with world(refdb, src_pg, work_db, tmp_path, rng) as (env, binding_id, _):
        # Any text with a `;` is refused, so no second statement can be added.
        semi = ctx(ONE_TO_ONE) | {"columns": {"domain": 'j."website"; DROP TABLE public.people'}}
        file = context_json(tmp_path / "semi.json", semi)
        args, text = context_args(binding_id, file), context_text(binding_id, file)
        code, printed = owner_run(env, args, text)
        assert code != 0 and ";" in printed, f"a `;` was not refused ({code}):\n{printed[-2000:]}"
        assert binding(work_db, "people", "skills")["context"] == {}

        # The LIMIT 0 run reaches the database: its message names the missing column.
        bad = ctx(ONE_TO_ONE) | {"columns": {"domain": 'j."no_such_column"'}}
        file = context_json(tmp_path / "bad.json", bad)
        args, text = context_args(binding_id, file), context_text(binding_id, file)
        code, printed = owner_run(env, args, text)
        assert code != 0, f"an invalid expression was accepted:\n{printed[-2000:]}"
        assert "no_such_column" in printed, f"the database's message is missing:\n{printed[-2000:]}"
        assert binding(work_db, "people", "skills")["context"] == {}


def test_P1_S03_set_context_records_binding_set_context(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    """Owner decision of 2026-11-11: `set-context` records the action `binding.set_context` with
    actor type human and the binding as subject. A refused context records nothing."""
    with world(refdb, src_pg, work_db, tmp_path, rng) as (env, binding_id, _):
        file = context_json(tmp_path / "many.json", ctx(ONE_TO_MANY))
        code, printed = owner_run(
            env, context_args(binding_id, file), context_text(binding_id, file)
        )
        assert code != 0, f"a one-to-many join was accepted:\n{printed[-2000:]}"
        assert events(work_db, "binding.set_context") == [], "a refused context left an event"

        file = context_json(tmp_path / "one.json", ctx(ONE_TO_ONE))
        code, printed = owner_run(
            env, context_args(binding_id, file), context_text(binding_id, file)
        )
        assert code == 0, f"a one-to-one join was refused ({code}):\n{printed[-2000:]}"
        recorded = events(work_db, "binding.set_context")
        assert len(recorded) == 1, f"{len(recorded)} binding.set_context events, not 1"
        event = recorded[0]
        assert (event["actor"], event["actor_type"]) == ("test-owner", "human"), event
        assert (event["subject_kind"], event["subject_id"]) == ("binding", str(binding_id)), event
