"""Red team P1-S03, round 2: five probes at the round-1 fix (`_check_texts` in confirm.py).

Round 1 (1b9d746) failed the medium `;` case; the fix (IMPL 79c3fec) checks the DECODED JSON in
`_check_texts`: types first, then `;` in `json.dumps(value)` and in the field name. These probes
attack exactly that function: a `columns` key named `ch_context_dicts` shadows the dicts entry in
its own `texts` map (skipping both the type check and the `;` scan of the real dicts); a context
that holds a `;` but was stored before the fix (legacy row: written straight into stdwork); the
row-count guard's scope (a comma join naming another table, no `;` anywhere); and the over-
refusal control (a full-width `；` is not a `;`).

Run from the repository root: `pytest evidence/P1-S03/redteam/test_rt_round2.py -s`
REDTEAM.md quotes the `RT2[n]` lines. A failing `check` is a finding.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import random
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import psycopg

REPO = Path(__file__).resolve().parents[3]
import sys  # noqa: E402

sys.path[:0] = [str(REPO / "tests"), str(REPO / "tests" / "contract" / "p1_s03")]

os_env_keys = ("RYUK_CONTAINER_IMAGE", "TESTCONTAINERS_RYUK_DISABLED")
import os  # noqa: E402

os.environ["RYUK_CONTAINER_IMAGE"] = (
    "testcontainers/ryuk:0.8.1"
    "@sha256:bf3f74a47dee0acda89aba4b2fc9c7fdcf994a084db02a2d06566f07baae022e"
)
os.environ["TESTCONTAINERS_RYUK_DISABLED"] = "true"
assert os_env_keys  # keep the import block honest

from p1_s03_world import (  # noqa: E402
    PG_NAME,
    binding,
    events,
    make_env,
    noise,
    owner_run,
    pg_insert,
    pg_run,
    pg_scalar,
    pg_source,
    suggest_ok,
)
from support.containers import PgServer, WorkDb  # noqa: E402

pytest_plugins = ["support.containers"]
SEED = 20261208
PEOPLE = 40
ONE_TO_ONE = 'LEFT JOIN "public"."sites_one" j ON j."company_id" = s."company_id"'
DICT = {
    "name": "country",
    "table": "public.sites_one",
    "key": "company_id",
    "attr": "website",
    "source_key": "company_id",
}


def check(condition: object, what: str = "") -> None:
    """Like assert, without S101 (this folder is outside the tests/ ruff exemption)."""
    if not condition:
        raise AssertionError(what)


def pr(tag: str, *a: object) -> None:
    print(f"RT2[{tag}]", *a, flush=True)


def work_rows(work: WorkDb, query: str) -> list[tuple[Any, ...]]:
    with psycopg.connect(work.admin_url(), autocommit=True) as conn:
        return conn.execute(query).fetchall()  # type: ignore[call-overload]


def set_ctx(env: Path, binding_id: int, raw: str, name: str) -> tuple[int, str]:
    file = env.parent / f"{name}.json"
    file.write_text(raw, encoding="utf-8")
    sha = hashlib.sha256(raw.encode()).hexdigest()
    args = [
        "bindings", "set-context", "--binding", str(binding_id), "--context-sql", str(file),
        "--actor", "rt-owner", "--actor-type", "human",
    ]  # fmt: skip
    return owner_run(env, args, f"set context {binding_id} {sha}")


@contextlib.contextmanager
def world(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, marker_rows: int = 0
) -> Iterator[tuple[Path, int, PgServer]]:
    """people(id, skills, company_id) + sites_one (one-to-one) + an empty-or-seeded marker, and
    the suggested binding of `people.skills`."""
    rng = random.Random(SEED)  # noqa: S311
    with pg_source(src_pg) as db:
        pg_run(
            db,
            [
                "CREATE TABLE public.people (id int PRIMARY KEY, skills text, company_id int)",
                "CREATE TABLE public.sites_one (company_id int PRIMARY KEY, website text)",
                "CREATE TABLE public.marker (n int)",
            ],
        )
        words = noise(rng, PEOPLE)
        pg_insert(db, "public.people", ["id", "skills", "company_id"], [
            (i, words[i - 1], (i % 10) + 1) for i in range(1, PEOPLE + 1)
        ])  # fmt: skip
        pg_insert(db, "public.sites_one", ["company_id", "website"], [
            (c, f"c{c}.example") for c in range(1, 11)
        ])  # fmt: skip
        if marker_rows:
            pg_insert(db, "public.marker", ["n"], [(i,) for i in range(marker_rows)])
        env = make_env(tmp_path, refdb, work_db, src_pg=db)
        suggest_ok(env, PG_NAME)
        yield env, binding(work_db, "people", "skills")["binding_id"], db


def marker_count(db: PgServer) -> int:
    return int(pg_scalar(db, "SELECT count(*) FROM public.marker"))


def clean_refusal(printed: str) -> bool:
    """One `error:` line, no traceback (J11)."""
    lines = [ln for ln in printed.replace("\r", "").splitlines() if ln.strip()]
    return len(lines) == 1 and lines[0].startswith("error:") and "Traceback" not in printed


# ------------------------------------------------------- R2-1/2: the shadow key of _check_texts


def test_rt2_shadow_key_skips_the_guard_check_anyway(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    """`_check_texts` builds `texts = {"ch_context_dicts": dicts, **columns}`: a columns key named
    `ch_context_dicts` overwrites the dicts entry, so the dicts' `;` and the shadow value's type
    are never checked there. Question: does anything downstream still refuse the context (the
    stream layer's CONTEXT_KEYS whitelist) before the database is asked or anything is stored?"""
    with world(refdb, src_pg, work_db, tmp_path) as (env, bid, db):
        shadowed = {
            "ch_context_dicts": [DICT | {"attr": "website; DROP TABLE public.people"}],
            "columns": {"ch_context_dicts": "1"},
        }
        raw = json.dumps(shadowed).replace(";", "\\u003b")
        check(";" not in raw and ";" in json.dumps(json.loads(raw)))
        code, printed = set_ctx(env, bid, raw, "shadow_semicolon")
        pr("1a", "shadowed ; exit", code, "clean" if clean_refusal(printed) else "NOT CLEAN",
           printed[-220:].replace("\n", "|"))  # fmt: skip
        pr("1b", "stored", json.dumps(binding(work_db, "people", "skills")["context"]),
           "marker", marker_count(db), "events", len(events(work_db, "binding.set_context")))
        check(marker_count(db) == 0, "set-context wrote to the source db")
        check(code != 0, f"shadowed ; context accepted (exit {code})")
        check(
            binding(work_db, "people", "skills")["context"] == {},
            "a shadowed context was stored",
        )

        for name, val in (("int", "5"), ("dict", '{"a": 1}'), ("list", '["a;b"]')):
            raw = json.dumps({"columns": {"ch_context_dicts": json.loads(val)}})
            code, printed = set_ctx(env, bid, raw, f"shadow_{name}")
            tb = "Traceback" in printed
            pr("2", f"shadow value {name}: exit", code, "traceback" if tb else "clean",
               printed[-160:].replace("\n", "|"))  # fmt: skip
            check(code != 0 and not tb, f"shadow {name}: accepted or traceback")
        check(binding(work_db, "people", "skills")["context"] == {}, "a shadowed context stored")


# ------------------------------------------------- R2-3: a legacy stored context with a `;`


def test_rt3_legacy_stored_semicolon_is_refused_by_confirm(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    """The guard only runs at `set-context`; a context stored before the fix (or by any other
    write) stays in stdwork. `confirm` validates the stored context again — a stored `;` must be
    refused there too, with a clean error and no confirm."""
    legacy = {"join": 'GROUP BY s."skills"; COMMIT; INSERT INTO public.marker VALUES (1); SELECT s."skills" FROM public.people s'}  # fmt: skip
    with world(refdb, src_pg, work_db, tmp_path) as (env, bid, db):
        with psycopg.connect(work_db.admin_url(), autocommit=True) as conn:
            conn.execute(
                "UPDATE work.source_binding SET context = %s::jsonb WHERE binding_id = %s",
                [json.dumps(legacy), bid],
            )
        pr("3a", "legacy context written straight into stdwork (simulates a pre-fix row)")
        code, printed = owner_run(
            env,
            ["bindings", "confirm", "--binding", str(bid), "--type", "skill",
             "--format", "atomic", "--actor", "rt-owner", "--actor-type", "human"],
            f"confirm binding {bid} skill atomic",
        )  # fmt: skip
        row = binding(work_db, "people", "skills")
        pr("3b", "confirm of a stored ; context: exit", code, "status", row["status"],
           "clean" if clean_refusal(printed) else "NOT CLEAN", printed[-200:].replace("\n", "|"))  # fmt: skip
        check(marker_count(db) == 0, "confirm wrote to the source db")
        check(code != 0, "confirm accepted a stored context holding a ;")
        check(row["status"] == "suggested", f"status after the refused confirm: {row['status']}")
        check(not events(work_db, "binding.confirm"), "a refused confirm recorded a confirm event")


# ------------------------------------------------- R2-4: the row-count guard's scope


def test_rt4_comma_join_reaches_another_table(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    """No `;`, no comment: `join` = `, public.marker m` (PostgreSQL comma join = cross join) with
    exactly one row in marker passes `count(*) joined == count(*) table` and the LIMIT 0 check, so
    the stored context reads a column of a table the binding never named. What does the guard
    refuse here?"""
    spec = {"join": ", public.marker m", "columns": {"domain": "m.n"}}
    with world(refdb, src_pg, work_db, tmp_path, marker_rows=1) as (env, bid, db):
        code, printed = set_ctx(env, bid, json.dumps(spec), "commajoin")
        stored = binding(work_db, "people", "skills")["context"]
        pr("4", "comma-join context: exit", code, "stored", json.dumps(stored)[:160],
           "marker", marker_count(db), printed[-120:].replace("\n", "|"))  # fmt: skip
        check(marker_count(db) == 1, "the context run wrote to the source db")
        # finding statement: accepted means the check only enforces 1-row, not the joined table
        pr("4x", "accepted" if code == 0 and stored == spec else "refused")


# ------------------------------------------------- R2-5: over-refusal control


def test_rt5_fullwidth_semicolon_and_escapes_are_stored(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    """The control on the fix: a full-width `；` (U+FF1B) is not a `;` and a legit one-to-one join
    with a `\\u0077` escape must still be stored byte-exact. Over-refusal would push owners back
    around the guard."""
    spec = {"columns": {"domain": 'j."website" || \'；\''}, "join": ONE_TO_ONE}
    raw = json.dumps(spec).replace("website", "\\u0077ebsite")
    check(json.loads(raw) == spec)
    with world(refdb, src_pg, work_db, tmp_path) as (env, bid, db):
        code, printed = set_ctx(env, bid, raw, "fullwidth")
        stored = binding(work_db, "people", "skills")["context"]
        pr("5", "full-width ； + escape: exit", code, "stored equal:", stored == spec,
           printed[-140:].replace("\n", "|"))  # fmt: skip
        check(code == 0 and stored == spec, "a context without a real ; was refused")
