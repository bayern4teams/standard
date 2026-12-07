"""P1-S03 red team round 2: the three round-1 items the first fix left open, pinned (T90-T94).

(1) The `;` scan of `set-context` does not stop SQL comments: a `--` (or `/*`, `*/`) inside a
    context text hides the rest of the generated query (`LIMIT 0` in the check, the `WHERE ...`
    of the stream at run time). Every context text, decoded, must refuse `;`, `--`, `/*` and
    `*/` with the same one-line coded error (J11) — checked per entry, never through a merged
    map a `columns` key can shadow, and the validator itself refuses a context key outside the
    plan's set before the database is asked (the stream layer's whitelist stays defense-in-depth).
(2) `std bindings list` and the `no type found:` lines of `std bindings suggest` print raw
    source names: a column name holding a newline and tabs forged a whole extra row for the
    owner (RT row 5). The rendering escapes control characters (the JSON spelling, as
    `values.stream` already does for unstorable texts) so one stored row prints one line.
(3) `0 <= True <= 1` holds (bool is an int): a model answer `{"confidence": true}` passed the
    schema check (RT row 10). Booleans are refused; int and float in range stay accepted.

Repros lifted byte-level from evidence/P1-S03/redteam/test_rt_round1.py (RT[1d], RT[2c],
RT[5] conf_bool). The world, `set_context`, `refusal_problem` and `marker_rows` are the ones the
round-1 pinning file (`test_p1_s03_redteam1.py`) already pins.
"""

from __future__ import annotations

import contextlib
import hashlib
import http.server
import json
import random
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from p1_s03_world import (
    PG_NAME,
    PROMPT_FILE,
    binding,
    bindings,
    make_env,
    noise,
    pg_insert,
    pg_run,
    pg_source,
    profile_and_suggest,
    set_env,
    suggest_ok,
)
from support.cli import run_std
from support.containers import PgServer, WorkDb
from test_p1_s03_redteam1 import (
    DICT,
    ONE_TO_ONE,
    escaped,
    marker_rows,
    refusal_problem,
    set_context,
    world,
)

FORGED = "f\n99\tfake\tpublic.t.c\tzzq\tatomic\tconfirmed"
LIST_HEAD = "binding_id\tdb\tcolumn\tentity_type\tvalue_format\tstatus"
LIST_FIELDS = 6


def dash_escaped(spec: dict[str, Any]) -> str:
    """The JSON text of `spec` with every `-` written as the JSON escape `\\u002d`: the file
    holds no literal `-`, the decoded text holds the `--` comment."""
    raw = json.dumps(spec).replace("-", "\\u002d")
    assert "-" not in raw, "the file must hold no literal -"
    assert "--" in json.dumps(json.loads(raw)), "the decoded context must hold a --"
    return raw


def refusal(work_db: WorkDb, db: PgServer, code: int, printed: str, field: str, name: str) -> None:
    problem = refusal_problem(work_db, db, code, printed, field)
    assert problem is None, f"{name}: {problem}"


def validator_refusal(
    work_db: WorkDb, db: PgServer, code: int, printed: str, field: str, name: str
) -> None:
    """Refused as above, and by the validator itself: never the database's message (round-2
    note — a whitelist refusal reached the database code path and said so)."""
    refusal(work_db, db, code, printed, field, name)
    assert "refused by the database" not in printed, f"{name}: the database refused it:\n{printed}"


# ------------------------------------------------------------- T90/T91: SQL comment injection


@contextlib.contextmanager
def same_world(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> Iterator[tuple[Path, int, PgServer]]:
    """`test_p1_s03_redteam1.world` with one twist (RT[1d]'s `same=True` people): every `skills`
    value is `x`, so the `GROUP BY ... --` join passes the one-row-per-row count check for the
    WRONG reason (one group holding all rows) and only the comment rule can refuse it — RT[1d]
    byte-level fidelity, where a noise-skills world refuses on the counts and hides the finding."""
    with pg_source(src_pg) as db:
        pg_run(
            db,
            [
                "CREATE TABLE public.people (id int PRIMARY KEY, skills text, company_id int)",
                "CREATE TABLE public.sites_one (company_id int PRIMARY KEY, website text)",
                "CREATE TABLE public.marker (n int)",
            ],
        )
        pg_insert(
            db, "public.people", ["id", "skills", "company_id"],
            [(i, "x", (i % 10) + 1) for i in range(1, 41)],
        )  # fmt: skip
        pg_insert(
            db, "public.sites_one", ["company_id", "website"],
            [(c, f"c{c}.example") for c in range(1, 11)],
        )  # fmt: skip
        env = make_env(tmp_path, refdb, work_db, src_pg=db)
        suggest_ok(env, PG_NAME)
        yield env, binding(work_db, "people", "skills")["binding_id"], db


def test_P1_S03_T90_line_comment_in_join_is_refused(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    """RT[1d] byte-level: `GROUP BY s."skills" -- ` is stored today; the comment hides the
    `LIMIT 0` of the check and the runtime WHERE of the stream query."""
    with same_world(refdb, src_pg, work_db, tmp_path, rng) as (env, binding_id, db):
        for name, join in (
            ("rt1d", 'GROUP BY s."skills" -- '),
            ("hidden_limit", f"{ONE_TO_ONE} -- "),
        ):
            code, printed = set_context(env, binding_id, json.dumps({"join": join}), name)
            problem = refusal_problem(work_db, db, code, printed, "join")
            assert problem is None, f"{name}: {problem}"


def test_P1_S03_T90_line_comment_written_as_json_escapes_is_refused(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    """The round-1 `\\u003b` lesson applied to comments: the scan runs on the decoded values, so
    a `--` written as `\\u002d\\u002d` is a comment too."""
    with same_world(refdb, src_pg, work_db, tmp_path, rng) as (env, binding_id, db):
        code, printed = set_context(
            env, binding_id, dash_escaped({"join": 'GROUP BY s."skills" -- '}), "escaped"
        )
        refusal(work_db, db, code, printed, "join", "escaped --")
        assert "--" not in str(binding(work_db, "people", "skills")["context"])


def test_P1_S03_T91_block_comment_markers_are_refused_everywhere(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    """`/*` and `*/` carry the same hiding as `--`; the rule holds in an expression, in a join
    and in the texts of `ch_context_dicts` (they become ClickHouse dictionary SQL)."""
    cases = {
        "expr_open": {"columns": {"domain": "j.\"website\" || 'x' /* hide"}},
        "expr_close": {"columns": {"domain": 'j."website" */ }'}},
        "dict": {"ch_context_dicts": [DICT | {"attr": "website-- DROP"}]},
    }
    fields = {"expr_open": "domain", "expr_close": "domain", "dict": "ch_context_dicts"}
    with world(refdb, src_pg, work_db, tmp_path, rng) as (env, binding_id, db):
        for name, spec in cases.items():
            code, printed = set_context(env, binding_id, json.dumps(spec), name)
            problem = refusal_problem(work_db, db, code, printed, fields[name])
            assert problem is None, f"{name}: {problem}"


def test_P1_S03_T91_context_key_outside_the_plan_is_refused_by_the_validator(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    """A `columns` key named `ch_context_dicts` shadowed the dicts entry inside `_check_texts`
    (red team round 2, N1): the validator itself must refuse a key outside the plan's context
    keys with one clean line — never the stream layer's message after the database path — and
    a shadow holding a `;` must be caught by the dicts scan that no longer gets shadowed."""
    with world(refdb, src_pg, work_db, tmp_path, rng) as (env, binding_id, db):
        shadowed = {
            "ch_context_dicts": [DICT | {"attr": "website; DROP TABLE public.people"}],
            "columns": {"ch_context_dicts": "1"},
        }
        code, printed = set_context(env, binding_id, escaped(shadowed), "shadow")
        problem = refusal_problem(work_db, db, code, printed, "ch_context_dicts")
        assert problem is None, f"shadowed ;: {problem}"
        assert "refused by the database" not in printed, f"shadowed ;: {printed}"

        code, printed = set_context(
            env, binding_id, json.dumps({"columns": {"ch_context_dicts": 5}}), "shadow_int"
        )
        problem = refusal_problem(work_db, db, code, printed, "ch_context_dicts")
        assert problem is None, f"shadow int: {problem}"
        assert "refused by the database" not in printed, f"shadow int: {printed}"

        code, printed = set_context(
            env, binding_id, json.dumps({"columns": {"wizard": "1"}}), "unknown_key"
        )
        validator_refusal(work_db, db, code, printed, "wizard", "unknown key")


def test_P1_S03_T91_look_alike_dashes_are_stored_byte_exact(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    """Over-refusal control (RT2[5] shape): single hyphens, an en dash and an escape are not
    comments — such a context stores byte-exact with one event."""
    spec = {
        "columns": {"domain": "j.\"website\" || '–' || '-'"},
        "join": ONE_TO_ONE,
    }
    raw = json.dumps(spec).replace("website", "\\u0077ebsite")
    assert json.loads(raw) == spec
    with world(refdb, src_pg, work_db, tmp_path, rng) as (env, binding_id, db):
        from p1_s03_world import events  # local: the only test here reading events

        code, printed = set_context(env, binding_id, raw, "lookalike")
        assert code == 0, f"a clean context was refused ({code}):\n{printed[-1500:]}"
        assert binding(work_db, "people", "skills")["context"] == spec
        assert len(events(work_db, "binding.set_context")) == 1
        assert marker_rows(db) == 0


# ------------------------------------------------------- T93: newline in a name forges a row


def q(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


@contextlib.contextmanager
def forged_world(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> Iterator[tuple[Path, str]]:
    """public.people(id, skills, <FORGED>) with noise values; RT[2c]'s newline-and-tabs column
    name, with the round-1 PASSes' hostile quotes dropped (they are pinned by RT1 already).
    Yields the `.env` and the stdout of `std bindings suggest` (stderr only on failure)."""
    with pg_source(src_pg) as db:
        pg_run(
            db,
            [f"CREATE TABLE public.people (id int PRIMARY KEY, skills text, {q(FORGED)} text)"],
        )
        words = noise(rng, 40)
        pg_insert(
            db, "public.people", ["id", "skills", FORGED],
            [(i, words[i - 1], words[40 - i]) for i in range(1, 41)],
        )  # fmt: skip
        env = make_env(tmp_path, refdb, work_db, src_pg=db)
        r = profile_and_suggest(env, PG_NAME)
        yield env, r.stdout


def test_P1_S03_T93_suggest_output_cannot_be_forged(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    """The `no type found:` lines: with RT[2c]'s column name the raw print added the line
    `99\\tfake\\tpublic.t.c\\t...` to the suggest output. Every line of that output keeps one of
    its two shapes, and the hostile name shows as its JSON spelling, one line, escaped."""
    with forged_world(refdb, src_pg, work_db, tmp_path, rng) as (env, suggested):
        lines = suggested.splitlines()
        shapes = "std bindings suggest:", "no type found:"
        foreign = [ln for ln in lines if not ln.startswith(shapes)]
        assert not foreign, f"forged or unexpected suggest lines: {foreign}"
        assert not [ln for ln in lines if ln.startswith("99\t")]
        quoted = json.dumps(f"public.people.{FORGED}", ensure_ascii=True)
        assert any(quoted in ln for ln in lines), f"no escaped spelling in:\n{suggested[-800:]}"


def test_P1_S03_T93_list_output_cannot_be_forged(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    """RT[2c] byte-level: `std bindings list` printed 10 lines with 8 bindings — the forged row
    `99\\tfake\\tpublic.t.c\\tskill\\tatomic\\tconfirmed\\t...`. After the fix: exactly one line
    per stored binding, every line with exactly six tab-separated fields, the hostile column
    present as one line holding its JSON spelling."""
    with forged_world(refdb, src_pg, work_db, tmp_path, rng) as (env, _suggested):
        found = bindings(work_db)
        assert ("people", FORGED) in found, "the hostile column got no binding"
        lst = run_std(["bindings", "list"], env)
        assert lst.returncode == 0, f"list failed:\n{lst.stderr[-300:]}"
        lines = lst.stdout.splitlines()
        assert lines[0] == LIST_HEAD, f"header changed: {lines[0]!r}"
        body = lines[1:]
        assert len(body) == len(found), (
            f"list lines {len(body)} for {len(found)} bindings:\n{lst.stdout}"
        )
        assert not [ln for ln in body if ln.startswith("99\t")], f"forged row lines: {body}"
        bad = [ln for ln in body if len(ln.split("\t")) != LIST_FIELDS]
        assert not bad, f"lines are not 6 fields: {bad}"
        quoted = json.dumps(f"public.people.{FORGED}", ensure_ascii=True)
        hit = sum(1 for ln in body if quoted in ln)
        assert hit == 1, f"hostile column not one escaped line:\n{lst.stdout}"


# ------------------------------------------------------- T94: bool passes `0 <= x <= 1`


class Stub(http.server.BaseHTTPRequestHandler):
    """The RT-5 stub, trimmed to the confidence shapes; lifted byte-level from the round-1 probe."""

    mode = "valid"

    def do_POST(self) -> None:
        self.rfile.read(int(self.headers["Content-Length"]))
        modes: dict[str, Any] = {
            "valid": {"entity_type": "skill", "confidence": 0.7},
            "conf_bool_true": {"entity_type": "skill", "confidence": True},
            "conf_bool_false": {"entity_type": "skill", "confidence": False},
            "conf_int_one": {"entity_type": "skill", "confidence": 1},
            "conf_str": {"entity_type": "skill", "confidence": "0.5"},
        }
        payload = json.dumps(
            {"choices": [{"message": {"content": json.dumps(modes[self.mode])}}]}
        ).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *args: object) -> None:
        return


def test_P1_S03_T94_boolean_confidence_is_refused_by_the_schema(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    """RT[5] conf_bool: `0 <= True <= 1` accepted the vote `{"confidence": true}` and suggested
    `skill`. A boolean is refused as outside the schema (recorded error, nothing suggested);
    the existing range rules keep their shape: 0.7 and the int 1 are votes, `"0.5"` is not."""
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Stub)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{server.server_address[1]}"
        with pg_source(src_pg) as db:
            pg_run(db, ["CREATE TABLE public.t_x (col_a text)"])
            pg_insert(
                db, "public.t_x", ["col_a"], [(v,) for v in noise(rng, 30)]
            )  # fmt: skip
            env = make_env(tmp_path, refdb, work_db, src_pg=db, llm=(url, "rt-model"))
            set_env(env, STD_GPU_API_KEY="rt-dummy-key")
            prompt_sha = hashlib.sha256(PROMPT_FILE.read_bytes()).hexdigest()
            prof = run_std(["profile", "run", "--db", PG_NAME], env)
            assert prof.returncode == 0, f"profile failed:\n{(prof.stdout + prof.stderr)[-300:]}"
            for mode, is_vote in (
                ("valid", True),
                ("conf_bool_true", False),
                ("conf_bool_false", False),
                ("conf_int_one", True),
                ("conf_str", False),
            ):
                Stub.mode = mode
                r = run_std(["bindings", "suggest", "--db", PG_NAME], env)
                assert r.returncode == 0 and "Traceback" not in r.stderr, (
                    f"{mode}: suggest failed ({r.returncode}):\n{(r.stdout + r.stderr)[-300:]}"
                )
                row = binding(work_db, "t_x", "col_a")
                vote = row["detection"]["model_vote"]
                assert isinstance(vote, dict) and vote.get("prompt_sha256") == prompt_sha, (
                    f"{mode}: no vote/prompt hash: {vote}"
                )
                if is_vote:
                    assert vote.get("entity_type") == "skill", f"{mode}: not recorded: {vote}"
                    assert vote.get("confidence") in (0.7, 1), f"{mode}: vote lost: {vote}"
                    assert "error" not in vote, f"{mode}: a number got an error: {vote}"
                else:
                    assert "error" in vote, f"{mode}: accepted as a vote: {vote}"
                    assert vote.get("entity_type") is None and "confidence" not in vote, (
                        f"{mode}: refused but its type/confidence leaked: {vote}"
                    )
                    assert row["detection"]["suggested"] in (None, "none"), (
                        f"{mode}: suggested {row['detection']['suggested']} on a refused vote"
                    )
    finally:
        server.shutdown()
