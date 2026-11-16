"""P2-S03 fix round 1, tests that run the `std refdata seed` command (REDTEAM.md round 1, F2, F3e).

X10 is F2: since FIX1 `std refdata seed` needs a working `STD_ADMIN_URL` (ANALYZE runs on the owner
connection), and when that connection fails the "Fix:" text must name it (J11: the message says how
to fix the problem). X14 and X15 close a test gap (F3e): the backfill command
`std refdata seed --backfill-translit`, its idempotence and its refusal of `--type`. X14 and X15
may pass at once (the code was correct); their mutations are in evidence/P2-S03/TESTS_FAIL.md.

Small worlds on the empty `refdb`: a fresh stdref and the function's `work_db`; never
`refdb_loaded`.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import psycopg
from contract.p0_s07.p0_s07_refdata import fresh_stdref, load_first, out
from contract.p0_s10.p0_s10_refdata import write_geonames_release
from contract.p0_s13.p0_s13_refdata import seed_events
from support import gen
from support.cli import run_std
from support.containers import PgServer, WorkDb

VERSION = "2026-11-16-r1"
COUNT_ENTITIES = "SELECT count(*) FROM ref.entity"


def count(url: str, query: str) -> int:
    with psycopg.connect(url, autocommit=True) as conn:
        row = conn.execute(query).fetchone()
    assert row is not None
    return int(row[0])


# --------------------------------------------------------------------------- X10 (F2)


def test_P2_S03_X10_seed_with_a_wrong_admin_password_fails_and_names_std_admin_url(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    data_dir = tmp_path / "data"
    write_geonames_release(data_dir, VERSION, gen.rng("P2-S03-R1"))
    with fresh_stdref(refdb, work_db, tmp_path / "env", data_dir) as (env, ref_url):
        load_first(env, ref_url, "geonames", VERSION)
        assert count(ref_url, COUNT_ENTITIES) == 0 and not seed_events(work_db)
        parts = urlsplit(refdb.admin_url("postgres"))  # the owner URL with a password that is wrong
        bad = parts._replace(netloc=f"{parts.username}:wrong-password@{parts.netloc.split('@')[1]}")
        failed = run_std(["refdata", "seed"], env, extra_env={"STD_ADMIN_URL": bad.geturl()})
        entities_after = count(ref_url, COUNT_ENTITIES)
        events_after = len(seed_events(work_db))
        # Control: the same world seeds with the right password, so the failed run had work to do.
        good = run_std(["refdata", "seed"], env)
        assert good.returncode == 0, f"the control seed exited {good.returncode}:\n{out(good)}"
        assert count(ref_url, COUNT_ENTITIES) > 0, "the control seed created no entity"
    text = out(failed).replace(refdb.admin_password, "<password>")
    assert failed.returncode != 0, f"a wrong STD_ADMIN_URL password must fail:\n{text[-1500:]}"
    assert entities_after == 0 and events_after == 0, (
        f"the failed seed changed state: {entities_after} entities, {events_after} seed events"
    )
    fix = re.search(r"Fix:(.*?)(?:Detail:|\Z)", text, re.S)
    assert fix is not None, f"the message has no 'Fix:' text (J11):\n{text[-1500:]}"
    assert "STD_ADMIN_URL" in fix.group(1), (
        f"the 'Fix:' text must name STD_ADMIN_URL (the setting that failed), got: {fix.group(1)!r}"
    )


# --------------------------------------------------------------------------- X14 and X15 (F3e)

PLANT_ENTITY = (
    "INSERT INTO ref.entity (entity_id, entity_type, status, version, created_event_id) "
    "VALUES (-1, 'skill', 'active', 1, 0)"
)
PLANT_NAME = (
    "INSERT INTO ref.entity_name (entity_id, entity_type, name, norm_name, name_type, "
    "source_kind, trusted, translit_name) VALUES (-1, 'skill', %s, %s, 'alias', 'p2s03', true, %s)"
)
ROWS_SQL = "SELECT name, translit_name, xmin::text FROM ref.entity_name ORDER BY name_id"
# name, translit_name before the backfill (None: the name was seeded before stdref/0009).
# Expected keys: ASCII transliteration of the name (Russian Moskva, Berlin, Odessa).
BEFORE: list[tuple[str, str | None]] = [
    ("москва", None),
    ("берлин", None),
    ("plain ascii", None),
    ("kept name", "kept"),  # a name that has its key already is left alone
]
KEYS = {"москва": "moskva", "берлин": "berlin", "plain ascii": "plain ascii", "kept name": "kept"}


def test_P2_S03_X14_backfill_fills_missing_keys_and_a_second_run_changes_nothing(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    with fresh_stdref(refdb, work_db, tmp_path / "env", tmp_path / "data") as (env, ref_url):
        with psycopg.connect(ref_url, autocommit=True) as conn:
            conn.execute(PLANT_ENTITY)
            for name, key in BEFORE:
                conn.execute(PLANT_NAME, [name, name, key])
        first = run_std(["refdata", "seed", "--backfill-translit"], env)
        with psycopg.connect(ref_url, autocommit=True) as conn:
            after_first: list[Any] = conn.execute(ROWS_SQL).fetchall()
        second = run_std(["refdata", "seed", "--backfill-translit"], env)
        with psycopg.connect(ref_url, autocommit=True) as conn:
            after_second: list[Any] = conn.execute(ROWS_SQL).fetchall()
            conn.execute(PLANT_NAME, ["одесса", "одесса", None])  # a name seeded later, no key
        third = run_std(["refdata", "seed", "--backfill-translit"], env)
        with psycopg.connect(ref_url, autocommit=True) as conn:
            after_third: list[Any] = conn.execute(ROWS_SQL).fetchall()
    for label, r in (("first", first), ("second", second), ("third", third)):
        assert r.returncode == 0, f"{label} backfill exited {r.returncode}:\n{out(r)[-1500:]}"
    assert {n: k for n, k, _ in after_first} == KEYS, f"after the first run: {after_first}"
    assert after_second == after_first, "a second run rewrote or changed rows (not idempotent)"
    assert {n: k for n, k, _ in after_third} == {**KEYS, "одесса": "odessa"}, after_third
    assert after_third[: len(after_first)] == after_first, (
        "the third run rewrote rows that already had their key"
    )


def test_P2_S03_X15_backfill_refuses_a_type_and_changes_nothing(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    with fresh_stdref(refdb, work_db, tmp_path / "env", tmp_path / "data") as (env, ref_url):
        with psycopg.connect(ref_url, autocommit=True) as conn:
            conn.execute(PLANT_ENTITY)
            conn.execute(PLANT_NAME, ["москва", "москва", None])
        refused = run_std(["refdata", "seed", "--type", "skill", "--backfill-translit"], env)
        with psycopg.connect(ref_url, autocommit=True) as conn:
            rows = conn.execute(ROWS_SQL).fetchall()
    text = out(refused)
    assert refused.returncode != 0, f"--type with --backfill-translit must be refused:\n{text}"
    assert [(n, k) for n, k, _ in rows] == [("москва", None)], f"the refusal changed rows: {rows}"
    assert "--type" in text, f"the message must name --type (J11):\n{text[-1500:]}"
