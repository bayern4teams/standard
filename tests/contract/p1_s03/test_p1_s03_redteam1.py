"""P1-S03 red team round 1: the `;` check of `std bindings set-context` reads the DECODED values.

Plan (20-phase-1.md, "Binding context"): "Any text containing a `;` character is refused, so no
second statement can be added." The SQL is built from the decoded JSON, so a `;` written as the
JSON escape `\\u003b` is a `;` too. A refused context writes nothing to the input database (the
tests ask that database for its own state) and stores nothing in stdwork. The error is one line
that names the field and the fix (J11); a value of the wrong JSON type gets the same one-line
error, never a traceback.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import random
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from p1_s03_world import (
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
from support.containers import PgServer, WorkDb

PEOPLE = 40
ONE_TO_ONE = 'LEFT JOIN "public"."sites_one" j ON j."company_id" = s."company_id"'
# Each payload ends the stream query, commits the read-only transaction and inserts into
# public.marker, then opens a select that the text after the payload completes (the query shape is
# pg_query: `SELECT <value>, (<expr>)::text AS c_<key>, count(*) ... FROM t s <join> WHERE ...`).
JOIN_PAYLOAD = (
    "GROUP BY 1; COMMIT; INSERT INTO public.marker VALUES (1); "
    'SELECT s."skills" FROM public.people s'
)
EXPR_PAYLOAD = (
    "1)::text AS c_domain FROM public.people s LIMIT 0; COMMIT; "
    "INSERT INTO public.marker VALUES (1); SELECT 1 AS a, (1"
)
DICT = {
    "name": "country",
    "table": "public.sites_one",
    "key": "company_id",
    "attr": "website",
    "source_key": "company_id",
}


@contextlib.contextmanager
def world(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> Iterator[tuple[Path, int, PgServer]]:
    """People and a one-to-one sites table, an empty `public.marker`, in a fresh source database;
    the suggested binding of `people.skills`."""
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
        people = [(i, words[i - 1], (i % 10) + 1) for i in range(1, PEOPLE + 1)]
        pg_insert(db, "public.people", ["id", "skills", "company_id"], people)
        sites = [(c, f"c{c}.example") for c in range(1, 11)]
        pg_insert(db, "public.sites_one", ["company_id", "website"], sites)
        env = make_env(tmp_path, refdb, work_db, src_pg=db)
        suggest_ok(env, PG_NAME)
        yield env, binding(work_db, "people", "skills")["binding_id"], db


def marker_rows(db: PgServer) -> int:
    """Rows the input database itself holds in `public.marker` (0 unless something wrote)."""
    return int(pg_scalar(db, "SELECT count(*) FROM public.marker"))


def set_context(env: Path, binding_id: int, raw: str, name: str) -> tuple[int, str]:
    """Run `std bindings set-context` on a context file with exactly the text `raw`."""
    file = env.parent / f"{name}.json"
    file.write_text(raw, encoding="utf-8")
    args = [
        "bindings", "set-context", "--binding", str(binding_id), "--context-sql", str(file),
        "--actor", "rt-owner", "--actor-type", "human",
    ]  # fmt: skip
    sha = hashlib.sha256(raw.encode()).hexdigest()
    return owner_run(env, args, f"set context {binding_id} {sha}")


def escaped(spec: dict[str, Any]) -> str:
    """The JSON text of `spec` with every `;` written as the JSON escape `\\u003b`."""
    raw = json.dumps(spec).replace(";", "\\u003b")
    assert ";" not in raw, "the file must hold no literal ;"
    assert ";" in json.dumps(json.loads(raw)), "the decoded context must hold a ;"
    return raw


def one_line_error(printed: str, field: str) -> str | None:
    """None when `printed` is exactly one `error:` line that names `field` and a `Fix:`;
    otherwise what is wrong with it."""
    lines = [ln for ln in printed.replace("\r", "").splitlines() if ln.strip()]
    if len(lines) != 1 or not lines[0].startswith("error:"):
        return f"not one `error:` line ({len(lines)} lines):\n{printed[-1500:]}"
    if field not in lines[0]:
        return f"the error does not name the field {field!r}: {lines[0]}"
    if "Fix:" not in lines[0]:
        return f"the error gives no fix (`Fix:`): {lines[0]}"
    return None


def refusal_problem(
    work_db: WorkDb, db: PgServer, code: int, printed: str, field: str
) -> str | None:
    """None when the context was refused with one clean error line and nothing was written to
    the input database or stdwork; otherwise what is wrong."""
    if marker_rows(db) != 0:
        return "set-context wrote to the input database"
    if code == 0:
        return f"the context was accepted:\n{printed[-1500:]}"
    if (problem := one_line_error(printed, field)) is not None:
        return problem
    if binding(work_db, "people", "skills")["context"] != {}:
        return "a refused context was kept"
    if events(work_db, "binding.set_context"):
        return "a refused context left an event"
    return None


def test_P1_S03_RT1_escaped_semicolon_in_join_is_refused_and_writes_nothing(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    with world(refdb, src_pg, work_db, tmp_path, rng) as (env, binding_id, db):
        code, printed = set_context(env, binding_id, escaped({"join": JOIN_PAYLOAD}), "join")
        problem = refusal_problem(work_db, db, code, printed, "join")
        assert problem is None, problem


def test_P1_S03_RT1_escaped_semicolon_in_expression_is_refused_and_writes_nothing(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    with world(refdb, src_pg, work_db, tmp_path, rng) as (env, binding_id, db):
        code, printed = set_context(
            env, binding_id, escaped({"columns": {"domain": EXPR_PAYLOAD}}), "expr"
        )
        problem = refusal_problem(work_db, db, code, printed, "domain")
        assert problem is None, problem


def test_P1_S03_RT1_escaped_semicolon_in_ch_context_dicts_is_refused(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    """Every string of the context that can become SQL is checked, not only the PostgreSQL ones:
    the `ch_context_dicts` texts become ClickHouse dictionary SQL."""
    with world(refdb, src_pg, work_db, tmp_path, rng) as (env, binding_id, db):
        spec = {"ch_context_dicts": [DICT | {"attr": "website; DROP TABLE public.people"}]}
        code, printed = set_context(env, binding_id, escaped(spec), "dicts")
        problem = refusal_problem(work_db, db, code, printed, "ch_context_dicts")
        assert problem is None, problem


def test_P1_S03_RT1_plain_semicolon_is_still_refused(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    """The control: a literal `;` in a join and in an expression is refused and writes nothing."""
    with world(refdb, src_pg, work_db, tmp_path, rng) as (env, binding_id, db):
        specs = {"join": {"join": JOIN_PAYLOAD}, "expr": {"columns": {"domain": EXPR_PAYLOAD}}}
        for name, spec in specs.items():
            code, printed = set_context(env, binding_id, json.dumps(spec), name)
            assert code != 0 and ";" in printed, f"{name}: not refused ({code}):\n{printed}"
            assert marker_rows(db) == 0, f"{name}: set-context wrote to the input database"
            assert binding(work_db, "people", "skills")["context"] == {}, f"{name}: context kept"
        assert events(work_db, "binding.set_context") == []


def test_P1_S03_RT1_clean_context_is_stored(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    """The control: a context without `;`, with escaped non-`;` characters, is stored as written."""
    with world(refdb, src_pg, work_db, tmp_path, rng) as (env, binding_id, db):
        spec = {"columns": {"domain": 'j."website"'}, "join": ONE_TO_ONE}
        raw = json.dumps(spec).replace("website", "\\u0077ebsite")
        assert json.loads(raw) == spec
        code, printed = set_context(env, binding_id, raw, "clean")
        assert code == 0, f"a clean context was refused ({code}):\n{printed[-1500:]}"
        assert binding(work_db, "people", "skills")["context"] == spec
        assert len(events(work_db, "binding.set_context")) == 1
        assert marker_rows(db) == 0


WRONG_TYPES = [
    ("join", {"join": 5}),
    ("join", {"join": None}),
    ("join", {"join": [ONE_TO_ONE]}),
    ("domain", {"columns": {"domain": 5}}),
    ("domain", {"columns": {"domain": None}}),
    ("domain", {"columns": {"domain": ['j."website"']}}),
    ("columns", {"columns": []}),
    ("columns", {"columns": 'j."website"'}),
]


def test_P1_S03_RT1_wrong_json_types_give_a_one_line_error(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    """A join or an expression that is not a text, and `columns` that is not an object, are
    refused with one `error:` line naming the field and the fix, never a traceback."""
    with world(refdb, src_pg, work_db, tmp_path, rng) as (env, binding_id, db):
        failures = []
        for i, (field, spec) in enumerate(WRONG_TYPES):
            code, printed = set_context(env, binding_id, json.dumps(spec), f"type{i}")
            problem = one_line_error(printed, field)
            if code == 0 or problem is not None or "Traceback" in printed:
                failures.append(f"{json.dumps(spec)}: exit {code}; {problem}")
        assert not failures, "\n".join(failures)
        assert binding(work_db, "people", "skills")["context"] == {}
        assert events(work_db, "binding.set_context") == []
        assert marker_rows(db) == 0
