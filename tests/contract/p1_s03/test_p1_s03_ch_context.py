"""P1-S03: `std bindings set-context` on a ClickHouse binding and the `ch_context_dicts` check
(20-phase-1.md "Binding context", #126; owner decisions of 2026-11-11, progress.md).

The checks of the plan run on ClickHouse with `readonly=1`. A `ch_context_dicts` entry is valid
when `count() = uniqExact(key)` on its table; if not, "the context for ALIAS is dropped": the
stored context keeps `columns` and `join` and has no `ch_context_dicts`. `set-context` records
`binding.set_context` with actor type human and the binding as subject.
"""

from __future__ import annotations

import contextlib
import json
import random
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import psycopg
from p1_s03_world import (
    CH_NAME,
    binding,
    ch_client,
    ch_source,
    chq,
    confirm_args,
    confirm_text,
    context_json,
    events,
    make_env,
    noise,
    owner_run,
    suggest_ok,
)
from support.containers import ChServer, PgServer, WorkDb
from test_p1_s03_context import context_args, context_text

PEOPLE = 60
COMPANIES = 10
DUP_ID = 99  # twice in company_dup; no person has this company_id, so the join adds no row


def ctx(db: str, table: str) -> dict[str, Any]:
    return {
        "columns": {"country": "j.`country`"},
        "join": f"LEFT JOIN {chq(db)}.{chq(table)} j ON j.`id` = s.`company_id`",
        "ch_context_dicts": [
            {
                "name": "country",
                "table": f"{db}.{table}",
                "key": "id",
                "attr": "country",
                "source_key": "company_id",
            }
        ],
    }


def counts(db: ChServer, table: str) -> tuple[int, int, int, int]:
    """The test's own counts: count() and uniqExact(id) of the dictionary table, rows of the
    joined select, rows of `people`."""
    client = ch_client(db)
    try:
        d = chq(db.database)
        n, uniq = client.query(
            f"SELECT count(), uniqExact(id) FROM {d}.{chq(table)}"  # noqa: S608
        ).result_rows[0]
        joined = client.query(
            f"SELECT count() FROM {d}.people AS s {ctx(db.database, table)['join']}"  # noqa: S608
        ).result_rows[0][0]
        people = client.query(f"SELECT count() FROM {d}.people").result_rows[0][0]  # noqa: S608
    finally:
        client.close()
    return n, uniq, joined, people


@contextlib.contextmanager
def world(
    refdb: PgServer, src_ch: ChServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> Iterator[tuple[Path, int, ChServer]]:
    """People with a company, a company table with unique IDs and one with a duplicated ID, in a
    fresh ClickHouse database, and the suggested binding of `people.skills`."""
    with ch_source(src_ch) as db:
        client = ch_client(db)
        d = chq(db.database)
        try:
            client.command(
                f"CREATE TABLE {d}.people (id UInt64, skills String, company_id UInt64) "
                "ENGINE = MergeTree ORDER BY id"
            )
            for t in ("company", "company_dup"):
                client.command(
                    f"CREATE TABLE {d}.{t} (id UInt64, country String) "
                    "ENGINE = MergeTree ORDER BY id"
                )
            words = noise(rng, PEOPLE)
            people = [[i, words[i - 1], (i % COMPANIES) + 1] for i in range(1, PEOPLE + 1)]
            cols = ["id", "skills", "company_id"]
            client.insert("people", people, column_names=cols, database=db.database)
            company = [[c, "FR" if c % 2 else "US"] for c in range(1, COMPANIES + 1)]
            cols = ["id", "country"]
            client.insert("company", company, column_names=cols, database=db.database)
            dup = [*company, [DUP_ID, "FR"], [DUP_ID, "US"]]
            client.insert("company_dup", dup, column_names=cols, database=db.database)
        finally:
            client.close()
        env = make_env(tmp_path, refdb, work_db, src_ch=db)
        suggest_ok(env, CH_NAME)
        yield env, binding(work_db, "people", "skills")["binding_id"], db


def test_P1_S03_clickhouse_context_is_checked_stored_and_recorded(
    refdb: PgServer, src_ch: ChServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    with world(refdb, src_ch, work_db, tmp_path, rng) as (env, binding_id, db):
        n, uniq, joined, people = counts(db, "company")
        assert n == uniq == COMPANIES and joined == people == PEOPLE

        # The LIMIT 0 run reaches ClickHouse: its message names the missing column.
        bad = {"columns": {"country": "s.`no_such_column`"}}
        file = context_json(tmp_path / "bad.json", bad)
        args, text = context_args(binding_id, file), context_text(binding_id, file)
        code, printed = owner_run(env, args, text)
        assert code != 0, f"an invalid expression was accepted:\n{printed[-2000:]}"
        assert "no_such_column" in printed, f"ClickHouse's message is missing:\n{printed[-2000:]}"
        assert binding(work_db, "people", "skills")["context"] == {}
        assert events(work_db, "binding.set_context") == [], "a refused context left an event"

        # A unique dictionary key: the context is stored as the owner wrote it.
        spec = ctx(db.database, "company")
        file = context_json(tmp_path / "ok.json", spec)
        args, text = context_args(binding_id, file), context_text(binding_id, file)
        code, printed = owner_run(env, args, text)
        assert code == 0, f"a valid ClickHouse context was refused ({code}):\n{printed[-2000:]}"
        assert binding(work_db, "people", "skills")["context"] == spec

        recorded = events(work_db, "binding.set_context")
        assert len(recorded) == 1, f"{len(recorded)} binding.set_context events, not 1"
        event = recorded[0]
        assert (event["actor"], event["actor_type"]) == ("test-owner", "human"), event
        assert (event["subject_kind"], event["subject_id"]) == ("binding", str(binding_id)), event


def test_P1_S03_duplicate_dictionary_key_drops_the_alias_context(
    refdb: PgServer, src_ch: ChServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    with world(refdb, src_ch, work_db, tmp_path, rng) as (env, binding_id, db):
        n, uniq, joined, people = counts(db, "company_dup")
        assert n == COMPANIES + 2 and uniq == COMPANIES + 1, f"no duplicate key: {n}, {uniq}"
        assert joined == people == PEOPLE, "the fixture's join must keep one row per source row"

        spec = ctx(db.database, "company_dup")
        file = context_json(tmp_path / "dup.json", spec)
        args, text = context_args(binding_id, file), context_text(binding_id, file)
        code, printed = owner_run(env, args, text)
        assert code == 0, f"set-context failed ({code}), ALIAS context only:\n{printed[-2000:]}"
        stored = binding(work_db, "people", "skills")["context"]
        assert not stored.get("ch_context_dicts"), f"the ALIAS context was kept: {stored}"
        assert stored.get("columns") == spec["columns"] and stored.get("join") == spec["join"]
        assert "company_dup" in printed, f"the owner is not told which table:\n{printed[-2000:]}"


def test_P1_S03_confirm_drops_a_stored_alias_context_with_a_duplicate_key(
    refdb: PgServer, src_ch: ChServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    """ "When the binding is confirmed, the app validates": a `ch_context_dicts` found in the
    binding whose key is no longer unique is dropped at confirmation; the binding is confirmed."""
    with world(refdb, src_ch, work_db, tmp_path, rng) as (env, binding_id, db):
        n, uniq, _, _ = counts(db, "company_dup")
        assert n != uniq
        spec = ctx(db.database, "company_dup")
        with psycopg.connect(work_db.admin_url(), autocommit=True) as conn:
            conn.execute(
                "UPDATE work.source_binding SET context = %s WHERE binding_id = %s",
                [json.dumps(spec), binding_id],
            )
        args = confirm_args(binding_id, "skill", "atomic", "test-owner")
        code, printed = owner_run(env, args, confirm_text(binding_id, "skill", "atomic"))
        assert code == 0, f"confirm failed ({code}):\n{printed[-2000:]}"
        row = binding(work_db, "people", "skills")
        assert row["status"] == "confirmed"
        assert not row["context"].get("ch_context_dicts"), f"kept: {row['context']}"
        assert row["context"].get("columns") == spec["columns"]
        assert len(events(work_db, "binding.confirm")) == 1
