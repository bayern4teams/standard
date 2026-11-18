"""Red team probes P1-S03, round 1: six attacks on the `std bindings` commands.

Run from the repository root: `pytest evidence/P1-S03/redteam/test_rt_round1.py -s`
Every test prints `RT[n] ...` lines; REDTEAM.md quotes them. A failing `check` is a finding.
"""

from __future__ import annotations

import contextlib
import http.server
import json
import os
import sys
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import psycopg

REPO = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(REPO / "tests"), str(REPO / "tests" / "contract" / "p1_s03")]

# The two settings of tests/conftest.py that testcontainers reads at import time (not loaded here).
os.environ["RYUK_CONTAINER_IMAGE"] = (
    "testcontainers/ryuk:0.8.1"
    "@sha256:bf3f74a47dee0acda89aba4b2fc9c7fdcf994a084db02a2d06566f07baae022e"
)
os.environ["TESTCONTAINERS_RYUK_DISABLED"] = "true"

import hashlib  # noqa: E402
import random  # noqa: E402

from p1_s03_world import (  # noqa: E402
    CH_NAME,
    PG_NAME,
    binding,
    bindings,
    ch_client,
    ch_source,
    chq,
    confirm_args,
    confirm_text,
    events,
    make_env,
    owner_run,
    pg_run,
    pg_scalar,
    pg_source,
    profile_and_suggest,
    set_env,
    suggest_ok,
)
from support.cli import run_std  # noqa: E402
from support.containers import ChServer, PgServer, WorkDb  # noqa: E402

pytest_plugins = ["support.containers"]
SEED = 20261118


def check(condition: object, what: str = "") -> None:
    """Like assert, without S101 (this folder is outside the tests/ ruff exemption)."""
    if not condition:
        raise AssertionError(what)


def pr(tag: str, *a: object) -> None:
    print(f"RT[{tag}]", *a, flush=True)


def q(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def work_rows(work: WorkDb, query: str, params: list[Any] | None = None) -> list[tuple[Any, ...]]:
    with psycopg.connect(work.admin_url(), autocommit=True) as conn:
        return conn.execute(query, params).fetchall()  # type: ignore[call-overload]


def context_args(binding_id: int, file: Path) -> list[str]:
    return [
        "bindings", "set-context", "--binding", str(binding_id), "--context-sql", str(file),
        "--actor", "rt-owner", "--actor-type", "human",
    ]  # fmt: skip


def context_text(binding_id: int, file: Path) -> str:
    return f"set context {binding_id} {hashlib.sha256(file.read_bytes()).hexdigest()}"


def set_ctx(env: Path, binding_id: int, raw: str, name: str) -> tuple[int, str]:
    file = env.parent / f"{name}.json"
    file.write_text(raw, encoding="utf-8")
    return owner_run(env, context_args(binding_id, file), context_text(binding_id, file))


@contextlib.contextmanager
def people_world(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, same: bool = False
) -> Iterator[tuple[Path, PgServer]]:
    """public.people(id, skills, notes, title) and public.marker(n) in a fresh source database.
    `same`: every `skills` value is 'x' (one group)."""
    rng = random.Random(SEED)  # noqa: S311
    with pg_source(src_pg) as db:
        pg_run(
            db,
            [
                "CREATE TABLE public.people (id int PRIMARY KEY, skills text, notes text, "
                "title text)",
                "CREATE TABLE public.marker (n int)",
            ],
        )
        rows = [
            (i, "x" if same else f"w{rng.randint(0, 10**9)}-{i}", f"note {i}", f"t{i}")
            for i in range(1, 41)
        ]
        with psycopg.connect(db.admin_url(db.database), autocommit=True) as conn:
            conn.cursor().executemany("INSERT INTO public.people VALUES (%s,%s,%s,%s)", rows)
        yield make_env(tmp_path, refdb, work_db, src_pg=db), db


def marker_count(db: PgServer) -> int:
    return int(pg_scalar(db, "SELECT count(*) FROM public.marker"))


# ----------------------------------------------------------------------------- RT-1: semicolon


def test_rt1_semicolon_json_escape(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    """RT-SQLI-03 variant: the `;` check reads the file text, the SQL is built from the decoded
    JSON. `\\u003b` is a `;` after json.loads."""
    with people_world(refdb, src_pg, work_db, tmp_path, same=True) as (env, db):
        suggest_ok(env, PG_NAME)
        bid = binding(work_db, "people", "skills")["binding_id"]
        payload = (
            'GROUP BY s."skills"; COMMIT; INSERT INTO public.marker VALUES (1); '
            "SELECT 1 FROM public.people s"
        )
        control = json.dumps({"join": payload})
        code, printed = set_ctx(env, bid, control, "literal")
        pr(
            "1a",
            "literal ; exit",
            code,
            "marker",
            marker_count(db),
            printed[-160:].replace("\n", "|"),
        )
        check(code != 0 and marker_count(db) == 0, "control: a literal ; must be refused")

        escaped = control.replace(";", "\\u003b")
        check(";" not in escaped, "the probe file must hold no literal ;")
        code, printed = set_ctx(env, bid, escaped, "escaped")
        stored = binding(work_db, "people", "skills")["context"]
        pr("1b", "escaped exit", code, "marker rows in the SOURCE db:", marker_count(db))
        pr(
            "1c",
            "stored context",
            json.dumps(stored)[:200],
            "printed:",
            printed[-200:].replace("\n", "|"),
        )
        check(marker_count(db) == 0, "set-context (read-only, LIMIT 0) wrote to the source db")
        check(
            ";" not in json.dumps(stored.get("join", "")),
            "a stored context holds a ;",
        )


def test_rt1_comment_in_context(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    with people_world(refdb, src_pg, work_db, tmp_path, same=True) as (env, _):
        suggest_ok(env, PG_NAME)
        bid = binding(work_db, "people", "skills")["binding_id"]
        raw = json.dumps({"join": 'GROUP BY s."skills" -- '})
        code, printed = set_ctx(env, bid, raw, "comment")
        stored = binding(work_db, "people", "skills")["context"]
        pr(
            "1d",
            "`--` in join: exit",
            code,
            "stored",
            json.dumps(stored),
            printed[-120:].replace("\n", "|"),
        )
        check(code != 0 and stored == {}, "a context with a `--` comment was stored")


# ----------------------------------------------------------------------------- RT-2: identifiers


def test_rt2_hostile_identifiers_pg(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    table = 't"; DROP TABLE x; --'
    forged = "f\n99\tfake\tpublic.t.c\tskill\tatomic\tconfirmed"
    # run 1 had a "p%s%(x)s" column: `std profile run` refused it cleanly (P0-S03)
    cols = ["skills", 'a"b', "c$$d", "p_s", "{c}{t}{n}", "k" * 63, "back\\slash", forged]
    with pg_source(src_pg) as db:
        ddl = ", ".join(f"{q(c)} text" for c in cols)
        pg_run(db, [f"CREATE TABLE public.{q(table)} ({ddl})"])
        values = ["%s", "{}", "a'b", 'q"q', "$$", "\\", "x; DROP TABLE y", "{types}"]
        marks = ", ".join(["%s"] * len(cols))
        with psycopg.connect(db.admin_url(db.database), autocommit=True) as conn:
            conn.cursor().executemany(
                f"INSERT INTO public.{q(table)} VALUES ({marks})",  # noqa: S608
                [tuple(values[(i + j) % len(values)] for j in range(len(cols))) for i in range(30)],
            )
        env = make_env(tmp_path, refdb, work_db, src_pg=db)
        r = profile_and_suggest(env, PG_NAME)
        pr("2a", "pg suggest exit", r.returncode, (r.stdout + r.stderr)[-300:].replace("\n", "|"))
        check(r.returncode == 0 and "Traceback" not in r.stderr, "suggest failed on hostile names")
        found = {(t, c) for (t, c) in bindings(work_db)}
        pr("2b", "bindings", len(found), "expected", len(cols))
        check(found == {(table, c) for c in cols}, "stored names differ from the source names")
        check(
            pg_scalar(db, "SELECT count(*) FROM information_schema.tables WHERE table_name = 'x'")
            == 0
        )
        lst = run_std(["bindings", "list"], env)
        lines = lst.stdout.splitlines()
        spoof = [ln for ln in lines if ln.startswith("99\t")]
        pr("2c", "list lines", len(lines), "forged row lines:", spoof)
        check(not spoof, "a column name forges a row of `std bindings list`")


def test_rt2_hostile_identifiers_ch(
    refdb: PgServer, src_ch: ChServer, work_db: WorkDb, tmp_path: Path
) -> None:
    table = "t`; DROP TABLE x; --"
    cols = ["skills", "a`b", "{c}{t}", "p%s%(x)s", "back\\slash"]
    with ch_source(src_ch) as db:
        client = ch_client(db)
        try:
            ddl = ", ".join(f"{chq(c)} String" for c in cols)
            client.command(f"CREATE TABLE {chq(table)} ({ddl}) ENGINE = MergeTree ORDER BY tuple()")
            for i in range(30):
                vals = ", ".join(
                    "'" + f"v%s{{}}{i}{j}".replace("\\", "\\\\") + "'" for j in range(len(cols))
                )
                client.command(f"INSERT INTO {chq(table)} VALUES ({vals})")  # noqa: S608
        finally:
            client.close()
        env = make_env(tmp_path, refdb, work_db, src_ch=db)
        r = profile_and_suggest(env, CH_NAME)
        pr("2d", "ch suggest exit", r.returncode, (r.stdout + r.stderr)[-300:].replace("\n", "|"))
        check(
            r.returncode == 0 and "Traceback" not in r.stderr, "suggest failed on hostile CH names"
        )
        found = set(bindings(work_db))
        pr("2e", "bindings", len(found), "expected", len(cols))
        check(found == {(table, c) for c in cols}, "stored names differ from the source names")


# ----------------------------------------------------------------------------- RT-3: bad context


def test_rt3_type_confused_context(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    cases = {
        "list": "[]",
        "empty": "",
        "join_int": '{"join": 5}',
        "join_null": '{"join": null}',
        "cols_list": '{"columns": []}',
        "cols_str": '{"columns": "x"}',
        "expr_int": '{"columns": {"domain": 5}}',
        "expr_null": '{"columns": {"domain": null}}',
        "dicts_str": '{"ch_context_dicts": "x"}',
        "nul": '{"join": "\\u0000"}',
        "deep": "[" * 3000,
    }
    with people_world(refdb, src_pg, work_db, tmp_path) as (env, _):
        suggest_ok(env, PG_NAME)
        bid = binding(work_db, "people", "skills")["binding_id"]
        bad: list[str] = []
        for name, raw in cases.items():
            code, printed = set_ctx(env, bid, raw, name)
            tb = "Traceback" in printed
            pr(
                "3",
                name,
                "exit",
                code,
                "traceback" if tb else "clean",
                printed[-140:].replace("\n", "|"),
            )
            if tb or code in (0, 139):
                bad.append(name)
        check(not bad, f"tracebacks or acceptance for: {bad}")
        check(binding(work_db, "people", "skills")["context"] == {}, "a bad context was stored")


# ----------------------------------------------------------------------------- RT-4: decisions


def test_rt4_resuggest_keeps_decisions_and_run_gate(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    with people_world(refdb, src_pg, work_db, tmp_path) as (env, _):
        suggest_ok(env, PG_NAME)
        a = binding(work_db, "people", "skills")
        b = binding(work_db, "people", "notes")
        c = binding(work_db, "people", "title")
        code, printed = owner_run(
            env, confirm_args(a["binding_id"], "skill", "atomic", "rt-owner"),
            confirm_text(a["binding_id"], "skill", "atomic"),
        )  # fmt: skip
        check(code == 0, f"confirm failed {code} {printed[-300:]}")
        code, printed = owner_run(
            env,
            ["bindings", "reject", "--binding", str(b["binding_id"]), "--reason", "rt",
             "--actor", "rt-owner", "--actor-type", "human"],
            f"reject binding {b['binding_id']}",
        )  # fmt: skip
        check(code == 0, f"reject failed {code} {printed[-300:]}")
        before = bindings(work_db)
        n_suggest = len(events(work_db, "binding.suggest"))
        out = suggest_ok(env, PG_NAME)
        after = bindings(work_db)
        pr("4a", "second suggest:", out.strip().splitlines()[0])
        for key in (("people", "skills"), ("people", "notes")):
            check(after[key] == before[key], f"a decided binding changed: {key}")
        new = len(events(work_db, "binding.suggest")) - n_suggest
        pr("4b", "new suggest events", new, "decided", before[("people", "skills")]["status"])
        check(new == len(after) - 2, f"suggest events for undecided columns: {new}")
        # D1: own SQL for the claims
        ev = work_rows(
            work_db,
            "SELECT action, actor_type, subject_kind, subject_id FROM work.decision_event "
            "WHERE action LIKE 'binding.%' ORDER BY event_id",
        )
        kinds = {(r[0], r[1]) for r in ev}
        pr("4c", "event kinds", sorted(kinds))
        check(("binding.suggest", "system") in kinds and ("binding.confirm", "human") in kinds)
        check(
            all(r[1] == "human" for r in ev if r[0] in ("binding.confirm", "binding.reject")),
            "a confirm/reject event is not human",
        )
        for label, row in (("rejected", b), ("suggested", c)):
            r = run_std(["run", "--binding", str(row["binding_id"])], env)
            pr(
                "4d",
                label,
                "run exit",
                r.returncode,
                (r.stdout + r.stderr)[-120:].replace("\n", "|"),
            )
            check(r.returncode != 0 and "Traceback" not in r.stderr, f"run on a {label} binding")
        for bad_id in ("999999", "-1", "0"):
            r = run_std(["run", "--binding", bad_id], env)
            pr(
                "4e",
                "run",
                bad_id,
                "exit",
                r.returncode,
                (r.stdout + r.stderr)[-120:].replace("\n", "|"),
            )
            check(r.returncode != 0 and "Traceback" not in r.stderr, f"run --binding {bad_id}")
        # a confirm of a rejected binding (state machine): record what happens
        code, printed = owner_run(
            env, confirm_args(b["binding_id"], "skill", "atomic", "rt-owner"),
            confirm_text(b["binding_id"], "skill", "atomic"),
        )  # fmt: skip
        pr(
            "4f",
            "confirm of a rejected binding: exit",
            code,
            "status",
            binding(work_db, "people", "notes")["status"],
        )


# ----------------------------------------------------------------------------- RT-5: model vote


class Stub(http.server.BaseHTTPRequestHandler):
    mode = "valid"
    seen: list[dict[str, Any]] = []  # noqa: RUF012

    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        Stub.seen.append(body)
        modes: dict[str, Any] = {
            "valid": {"entity_type": "skill", "confidence": 0.7},
            "out_of_enum": {"entity_type": "wizard", "confidence": 0.7},
            "conf_high": {"entity_type": "skill", "confidence": 7},
            "conf_str": {"entity_type": "skill", "confidence": "0.5"},
            "conf_bool": {"entity_type": "skill", "confidence": True},
            "list_type": {"entity_type": ["skill"], "confidence": 0.5},
            "missing": {"entity_type": "skill"},
        }
        status, content = 200, None
        if self.mode == "http500":
            status = 500
        elif self.mode == "not_json":
            content = "I think it is a skill"
        elif self.mode == "truncated":
            content = '{"entity_type": "sk'
        else:
            content = json.dumps(modes[self.mode])
        payload = json.dumps({"choices": [{"message": {"content": content}}]}).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *args: object) -> None:
        return


def test_rt5_model_vote_hostile_answers_and_values(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    with pg_source(src_pg) as db:
        pg_run(db, ["CREATE TABLE public.t_x (col_a text)"])
        hostile = ["{types}", "{{x}}", "<script>alert(1)</script>", "\"q\" & 's'", "{", "}", "%s"]
        rows = [(h,) for h in hostile] + [(f"zz{i}",) for i in range(30)]
        with psycopg.connect(db.admin_url(db.database), autocommit=True) as conn:
            conn.cursor().executemany("INSERT INTO public.t_x VALUES (%s)", rows)
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Stub)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            url = f"http://127.0.0.1:{server.server_address[1]}"
            env = make_env(tmp_path, refdb, work_db, src_pg=db, llm=(url, "rt-model"))
            set_env(env, STD_GPU_API_KEY="rt-dummy-key")
            p = run_std(["profile", "run", "--db", PG_NAME], env)
            check(p.returncode == 0, f"profile failed {p.stderr[-300:]}")
            prompt_sha = hashlib.sha256(
                (REPO / "src/standard/bindings/prompts/column_type_v1.txt").read_bytes()
            ).hexdigest()
            bad: list[str] = []
            for mode in ("valid", "out_of_enum", "conf_high", "conf_str", "conf_bool",
                         "list_type", "missing", "http500", "not_json", "truncated"):  # fmt: skip
                Stub.mode = mode
                Stub.seen.clear()
                r = run_std(["bindings", "suggest", "--db", PG_NAME], env)
                row = binding(work_db, "t_x", "col_a")
                vote = row["detection"]["model_vote"]
                pr("5", mode, "exit", r.returncode, "suggested", row["detection"]["suggested"],
                   "vote", json.dumps(vote)[:150])  # fmt: skip
                if r.returncode != 0 or "Traceback" in r.stderr:
                    bad.append(f"{mode}: suggest failed")
                    continue
                ok_vote = isinstance(vote, dict) and vote.get("prompt_sha256") == prompt_sha
                if not ok_vote:
                    bad.append(f"{mode}: no vote/sha recorded")
                elif mode in ("valid",) and vote.get("entity_type") != "skill":
                    bad.append(f"{mode}: valid vote not recorded")
                elif mode not in ("valid", "conf_bool") and "error" not in vote:
                    bad.append(f"{mode}: an invalid answer was accepted as a vote: {vote}")
            Stub.mode = "valid"
            Stub.seen.clear()
            run_std(["bindings", "suggest", "--db", PG_NAME], env)
            body = Stub.seen[0]
            text = body["messages"][0]["content"]
            pr(
                "5p",
                "temperature",
                body.get("temperature"),
                "seed",
                body.get("seed"),
                "schema",
                json.dumps(body.get("response_format"))[:120],
            )
            pr(
                "5q",
                "prompt has raw <script>:",
                "<script>" in text,
                "has escaped:",
                "&lt;script&gt;" in text,
                "has literal {types}:",
                "{types}" in text,
            )
            check("<script>" not in text, "a value reached the prompt unescaped")
            check(body.get("temperature") == 0 and "seed" in body)
            check(not bad, f"model vote findings: {bad}")
        finally:
            server.shutdown()


# ----------------------------------------------------------------------------- RT-6: concurrency


def test_rt6_concurrent_suggest_and_confirm(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    with people_world(refdb, src_pg, work_db, tmp_path) as (env, _):
        suggest_ok(env, PG_NAME)
        a = binding(work_db, "people", "skills")
        results: list[Any] = []

        def suggest() -> None:
            results.append(run_std(["bindings", "suggest", "--db", PG_NAME], env))

        threads = [threading.Thread(target=suggest) for _ in range(2)]
        for t in threads:
            t.start()
        code, printed = owner_run(
            env, confirm_args(a["binding_id"], "skill", "atomic", "rt-owner"),
            confirm_text(a["binding_id"], "skill", "atomic"),
        )  # fmt: skip
        for t in threads:
            t.join()
        pr("6a", "suggest exits", [r.returncode for r in results], "confirm exit", code)
        for r in results:
            check(r.returncode == 0 and "Traceback" not in r.stderr, r.stderr[-300:])
        rows = work_rows(
            work_db,
            "SELECT column_name, count(*) FROM work.source_binding GROUP BY 1 ORDER BY 1",
        )
        pr("6b", "bindings per column", rows)
        check(all(n == 1 for _, n in rows) and len(rows) == len(bindings(work_db)))
        after = binding(work_db, "people", "skills")
        pr(
            "6c",
            "confirmed binding after the race: status",
            after["status"],
            "type",
            after["entity_type"],
        )
        check(code != 0 or (after["status"] == "confirmed" and after["entity_type"] == "skill"))


# ----------------------------------------------------------------------------- D1: own SQL


def test_d1_sample_size_and_row_key_against_own_sql(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    with pg_source(src_pg) as db:
        pg_run(
            db,
            [
                "CREATE TABLE public.k1 (b text NOT NULL, a text NOT NULL, c text, "
                "PRIMARY KEY (b, a))",
                "CREATE TABLE public.k2 (u text, c text)",
                "CREATE UNIQUE INDEX k2_u ON public.k2 (u)",
                "CREATE TABLE public.k3 (u text NOT NULL, c text)",
                "CREATE UNIQUE INDEX k3_u ON public.k3 (u)",
                "CREATE TABLE public.k4 (u text NOT NULL, c text)",
                "CREATE UNIQUE INDEX k4_u ON public.k4 (u) WHERE c IS NOT NULL",
                "CREATE TABLE public.k5 (u text NOT NULL, c text, "
                "UNIQUE (u) DEFERRABLE INITIALLY DEFERRED)",
            ],
        )
        with psycopg.connect(db.admin_url(db.database), autocommit=True) as conn:
            conn.cursor().executemany(
                "INSERT INTO public.k1 VALUES (%s,%s,%s)",
                [(f"b{i}", f"a{i}", f"v{i % 1500}") for i in range(1600)],
            )
            for t in ("k2", "k3", "k4", "k5"):
                conn.cursor().executemany(
                    f"INSERT INTO public.{t} VALUES (%s,%s)",  # noqa: S608
                    [(f"u{i}", " " if i % 3 == 0 else f"v{i}") for i in range(30)],
                )
        env = make_env(tmp_path, refdb, work_db, src_pg=db)
        suggest_ok(env, PG_NAME)
        rows = work_rows(
            work_db,
            "SELECT table_name, column_name, row_key, detection->>'sample_size' "
            "FROM work.source_binding ORDER BY 1, 2",
        )
        for r in rows:
            pr("d1", r)
        own = pg_scalar(
            db, "SELECT count(DISTINCT c) FROM public.k1 WHERE c IS NOT NULL AND btrim(c) <> ''"
        )
        sizes = {(r[0], r[1]): int(r[3]) for r in rows}
        keys = {(r[0], r[1]): r[2] for r in rows}
        pr("d1", "own distinct c in k1:", own, "-> expected sample", min(1000, int(own)))
        check(sizes[("k1", "c")] == min(1000, int(own)), "sample_size differs from own SQL")
        check(keys[("k1", "c")] == ["b", "a"], "PK columns in index order")
        check(keys[("k2", "c")] is None, "unique index on a nullable column must give NULL")
        check(keys[("k3", "c")] == ["u"], "unique NOT NULL index gives its columns")
        pr(
            "d1",
            "k4 (partial unique):",
            keys[("k4", "c")],
            "k5 (deferrable unique):",
            keys[("k5", "c")],
        )
        check(keys[("k4", "c")] is None, "a partial unique index is no row key")
