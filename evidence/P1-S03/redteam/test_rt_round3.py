"""Red team P1-S03, round 3: four probes at the round-2 fix (`ab3f4b5`).

The fix (confirm.py + detect.py): `_check_texts` refuses `--`, `/*`, `*/` beside `;` in every
decoded context text, checks each entry under its own name and enforces the plan's context keys
itself; `render_field` prints a name holding a control character as its quoted JSON spelling in
`std bindings list` and the `no type found:` lines; `model_vote` refuses a bool confidence.

These probes attack exactly that new code: comment-marker boundaries and over-refusal controls
(N1); a legacy context holding `--` stored before the fix must be refused by `confirm`'s
re-validation, and a `columns` key named `join`/`ch_context_dicts` must be refused by the
validator itself (N2); the renderer against every line/record separator `splitlines` knows and
against an ANSI-escape injection (N3); the confidence check against the whole numeric/JSON
shape lattice: `1`, `1.0`, `-0.0`, `NaN`, `Infinity`, `null`, `1.0000001`, `-1`, `[0.5]`, `{}`,
a missing key, and the two bools (N4) — refuse-behavior consistency across both surfaces.

The round-2 FAIL repros (rows 3, 4, 5) re-run byte-level as their pinned tests:
`tests/contract/p1_s03/test_p1_s03_redteam2.py` (T90-T94).

Run from the repository root: `pytest evidence/P1-S03/redteam/test_rt_round3.py -s`.
REDTEAM.md quotes the `RT3[n]` lines. A failing `check` is a finding.
"""

from __future__ import annotations

import hashlib
import http.server
import json
import random
import threading
from pathlib import Path
from typing import Any

import psycopg

REPO = Path(__file__).resolve().parents[3]
import sys  # noqa: E402

sys.path[:0] = [str(REPO / "tests"), str(REPO / "tests" / "contract" / "p1_s03")]

import os  # noqa: E402

os.environ["RYUK_CONTAINER_IMAGE"] = (
    "testcontainers/ryuk:0.8.1"
    "@sha256:bf3f74a47dee0acda89aba4b2fc9c7fdcf994a084db02a2d06566f07baae022e"
)
os.environ["TESTCONTAINERS_RYUK_DISABLED"] = "true"

import pytest  # noqa: E402
from p1_s03_world import (  # noqa: E402
    PG_NAME,
    PROMPT_FILE,
    binding,
    bindings,
    confirm_args,
    confirm_text,
    events,
    make_env,
    noise,
    owner_run,
    pg_insert,
    pg_run,
    pg_source,
    profile_and_suggest,
    set_env,
)
from support.cli import run_std  # noqa: E402
from support.containers import PgServer, WorkDb  # noqa: E402
from test_p1_s03_redteam1 import (  # noqa: E402
    DICT,
    ONE_TO_ONE,
    marker_rows,
    refusal_problem,
    set_context,
    world,
)

pytest_plugins = ["support.containers"]
SEED = 20261208


@pytest.fixture
def rng() -> random.Random:
    return random.Random(SEED)


def check(condition: object, what: str) -> None:
    print(f"RT3 {what}", flush=True)
    assert condition, what


def q(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


# ------------------------------------------------- N1: comment-marker boundaries + controls


def test_n1_comment_markers_and_overrefusal_boundary(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    """The new COMMENT_MARKERS rule: every spelling of `--` refused (literal, uppercase-escaped
    `\\u002D\\u002D`, in a dict text, in a dict `name`); `/*` alone and `*/` alone refused; the
    controls that must STILL store: an em dash, single `/`/`*` (an expression with `*`), a lone
    `-`, a lone `/` and a lone `*` inside dict texts."""
    refusals = {
        "dash_uppercase_escape": (
            '{"join": "GROUP BY s.\\"skills\\" \\u002D\\u002d hide"}',
            "join",
        ),
        "dash_in_dict_name": (json.dumps({"ch_context_dicts": [DICT | {"name": "x--y"}]}), "ch_context_dicts"),
        "dash_in_dict_table": (json.dumps({"ch_context_dicts": [DICT | {"table": "p--ublic"}]}), "ch_context_dicts"),
        "slash_star_only": (json.dumps({"columns": {"domain": "/* open"}}), "domain"),
        "star_slash_only": (json.dumps({"columns": {"domain": "x */ close"}}), "domain"),
    }  # fmt: skip
    stores = {
        "em_dash_and_star": {
            "columns": {"domain": "j.\"website\" || '—' || '*' || '/' || '-'"},
            "join": ONE_TO_ONE,
        },
    }
    with world(refdb, src_pg, work_db, tmp_path, rng) as (env, binding_id, db):
        for name, (raw, field) in refusals.items():
            code, printed = set_context(env, binding_id, raw, name)
            problem = refusal_problem(work_db, db, code, printed, field)
            check(problem is None, f"RT3[1a] refuse {name}: {problem}")
        # the marker scan is on the DECODED text: an escaped `--` is the same comment
        raw = json.dumps({"join": 'GROUP BY s."skills" -- '}).replace("--", "\\u002d\\u002d")
        assert "--" not in raw
        code, printed = set_context(env, binding_id, raw, "dash_lower_escape")
        problem = refusal_problem(work_db, db, code, printed, "join")
        check(problem is None, f"RT3[1c] escaped --: {problem}")
        # the store control runs LAST: a stored context is state the refusal checks forbid
        for name, spec in stores.items():
            code, printed = set_context(env, binding_id, json.dumps(spec), name)
            check(
                code == 0 and binding(work_db, "people", "skills")["context"] == spec,
                f"RT3[1b] store {name} byte-exact: exit {code} "
                f"{binding(work_db, 'people', 'skills')['context']} {printed[-200:]}",
            )


# ------------------------- N2: legacy stored `--` refused at confirm; validator-level shadows


def test_n2_legacy_comment_context_and_validator_shadows(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    """A context with `--` stored BEFORE the fix (simulated: direct UPDATE, the round-2 N3 way)
    must be refused when `std bindings confirm` re-validates it — clean one-line error naming the
    field, status still `suggested`, no `binding.confirm` event, no write to the source. Same
    payload refused at BOTH surfaces (set-context and confirm), and a `columns` key named `join`
    or `ch_context_dicts` refused by the validator itself, never by the stream layer."""
    payload = json.dumps({"join": 'GROUP BY s."skills" -- '})
    with world(refdb, src_pg, work_db, tmp_path, rng) as (env, binding_id, db):
        code, printed = set_context(env, binding_id, payload, "surface_set")
        problem = refusal_problem(work_db, db, code, printed, "join")
        check(problem is None, f"RT3[2a] set-context refuses --: {problem}")

        with psycopg.connect(work_db.admin_url(), autocommit=True) as c:
            c.execute(
                "UPDATE work.source_binding SET context = %s::jsonb WHERE binding_id = %s",
                [payload, binding_id],
            )
        args = confirm_args(binding_id, "skill", "atomic", "rt-owner")
        code, printed2 = owner_run(env, args, confirm_text(binding_id, "skill", "atomic"))
        lines = [ln for ln in printed2.splitlines() if ln.strip().startswith("error:")]
        check(
            code == 1
            and len(lines) == 1
            and "join" in lines[0]
            and "Fix:" in lines[0]
            and "Traceback" not in printed2,
            f"RT3[2b] confirm of a stored -- context: exit {code} {lines}",
        )
        row = binding(work_db, "people", "skills")
        check(
            row["status"] == "suggested"
            and not events(work_db, "binding.confirm")
            and marker_rows(db) == 0,
            f"RT3[2c] refused confirm changed state: status {row['status']} "
            f"events {len(events(work_db, 'binding.confirm'))} marker {marker_rows(db)}",
        )

        # reset the directly-stored legacy row before the shadow probes (they assert a refusal
        # leaves NO context; the legacy payload above was stored by the test's own UPDATE)
        with psycopg.connect(work_db.admin_url(), autocommit=True) as c:
            c.execute(
                "UPDATE work.source_binding SET context = '{}'::jsonb WHERE binding_id = %s",
                [binding_id],
            )
        for name, spec in (
            ("join_shadow", {"columns": {"join": "1"}}),
            ("dicts_shadow", {"columns": {"ch_context_dicts": "x"}}),
        ):
            code, printed3 = set_context(env, binding_id, json.dumps(spec), name)
            field = list(spec["columns"])[0]
            problem = refusal_problem(work_db, db, code, printed3, field)
            check(
                problem is None and "refused by the database" not in printed3,
                f"RT3[2d] validator refuses key {name}: exit {code} {printed3[-200:]} {problem}",
            )
        # (the shadow payloads hold no marker: they are refused for the key name, by the validator)


# ------------------------------------------------- N3: renderer vs every separator + ANSI


HOSTILE = {
    "cr": "r\rcarriage",
    "vtab": "v\x0bvertical",
    "ansi": "a\x1b[31mRED\x1b[0m",
    "nel": "n\u0085nel",
    "lsep": "l\u2028line-sep",
    "psep": "p\u2029para-sep",
    "del": "d\x7fdel",
    "fs": "f\x0cform-feed",
}
UNSAFE = set("\x00\x01\x02\x03\x04\x05\x06\x07\x08\x0b\x0c\x0e\x0f") | {
    chr(c) for c in range(0x10, 0x20)
} | {"\x7f", "\u0085", "\u2028", "\u2029"}


def test_n3_renderer_escapes_every_line_separator(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    """RT[2c]'s route with the full separator lattice (CR, VT, FF, NEL, LS, PS, DEL, ANSI ESC —
    everything `splitlines` splits on plus the terminal-escape byte): `std bindings list` and the
    `no type found:` lines print physical `\n` lines only, six fields each, no unsafe character
    anywhere in stdout, every hostile name present exactly once as its quoted JSON spelling."""
    with pg_source(src_pg) as db:
        cols = ", ".join(f"{q(n)} text" for n in HOSTILE.values())
        pg_run(db, [f"CREATE TABLE public.people (id int PRIMARY KEY, skills text, {cols})"])
        words = noise(rng, 40)
        rows = [
            (i, words[i - 1], *(f"v{i}" for _ in HOSTILE)) for i in range(1, 41)
        ]  # fmt: skip
        pg_insert(
            db,
            "public.people",
            ["id", "skills", *HOSTILE.values()],
            rows,
        )
        env = make_env(tmp_path, refdb, work_db, src_pg=db)
        r = profile_and_suggest(env, PG_NAME)
        check(r.returncode == 0, f"RT3[3] suggest exit {r.returncode}: {(r.stdout + r.stderr)[-300:]}")
        sug = r.stdout.split("\n")
        foreign = [ln for ln in sug if ln and not ln.startswith(("std bindings suggest:", "no type found:"))]
        check(not foreign, f"RT3[3a] forged suggest lines: {foreign}")  # fmt: skip
        check(not any(ch in ln for ln in sug for ch in UNSAFE), "RT3[3b] raw control byte in suggest output")
        lst = run_std(["bindings", "list"], env)
        check(lst.returncode == 0, f"RT3[3d] list exit {lst.returncode}")
        lines = lst.stdout.split("\n")
        body = [ln for ln in lines[1:] if ln]
        found = bindings(work_db)
        check(
            len(body) == len(found),
            f"RT3[3e] list lines {len(body)} for {len(found)} bindings:\n{lst.stdout!r}",
        )
        check(not any(ch in lst.stdout for ch in UNSAFE), "RT3[3f] raw control byte in list output")
        bad = [ln for ln in body if len(ln.split("\t")) != 6]
        check(not bad, f"RT3[3g] lines not 6 fields: {bad!r}")
        for name in HOSTILE.values():
            quoted = json.dumps(f"public.people.{name}", ensure_ascii=True)
            hits = sum(1 for ln in body if quoted in ln)
            check(hits == 1, f"RT3[3h] list: {hits} escaped lines for {name!r}")
        plain = [ln for ln in body if "\tpublic.people.skills\t" in ln]
        check(len(plain) == 1, f"RT3[3i] plain names must print unquoted: {plain!r}")


# ------------------------------------------------- N4: confidence shape lattice


class Stub(http.server.BaseHTTPRequestHandler):
    mode = "valid"

    def do_POST(self) -> None:
        self.rfile.read(int(self.headers["Content-Length"]))
        modes: dict[str, Any] = {
            "valid": {"entity_type": "skill", "confidence": 0.7},
            "bool_true": {"entity_type": "skill", "confidence": True},
            "bool_false": {"entity_type": "skill", "confidence": False},
            "int_one": {"entity_type": "skill", "confidence": 1},
            "float_one": {"entity_type": "skill", "confidence": 1.0},
            "minus_zero": {"entity_type": "skill", "confidence": -0.0},
            "zero": {"entity_type": "skill", "confidence": 0},
            "over_one": {"entity_type": "skill", "confidence": 1.0000001},
            "minus_one": {"entity_type": "skill", "confidence": -1},
            "str_one": {"entity_type": "skill", "confidence": "1"},
            "null": {"entity_type": "skill", "confidence": None},
            "list": {"entity_type": "skill", "confidence": [0.5]},
            "obj": {"entity_type": "skill", "confidence": {}},
            "missing": {"entity_type": "skill"},
            "nan": {"entity_type": "skill", "confidence": float("nan")},
            "inf": {"entity_type": "skill", "confidence": float("inf")},
        }
        # json.dumps writes the bare `NaN`/`Infinity` literals; json.loads reads them back,
        # exactly like the OpenAI-style endpoint a hostile or broken model drives.
        body = json.dumps(modes[self.mode])
        payload = json.dumps({"choices": [{"message": {"content": body}}]}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *args: object) -> None:
        return


def test_n4_confidence_shape_lattice(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    """T94 extended to the whole lattice: votes accepted = 0.7, the int 1, 1.0, -0.0, 0; refused
    = True, False, 1.0000001, -1, "1", null, [0.5], {}, a missing key, NaN, Infinity. Every
    refusal: exit 0, no traceback, suggested none, the vote keeps the prompt SHA plus an error,
    and nothing of the refused answer leaks (same shape across all 11 refusals)."""
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Stub)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    modes = [
        ("valid", True), ("bool_true", False), ("bool_false", False),
        ("int_one", True), ("float_one", True), ("minus_zero", True),
        ("zero", True), ("over_one", False), ("minus_one", False),
        ("str_one", False), ("null", False), ("list", False),
        ("obj", False), ("missing", False), ("nan", False), ("inf", False),
    ]  # fmt: skip
    try:
        url = f"http://127.0.0.1:{server.server_address[1]}"
        with pg_source(src_pg) as db:
            pg_run(db, ["CREATE TABLE public.t_x (col_a text)"])
            pg_insert(db, "public.t_x", ["col_a"], [(v,) for v in noise(rng, 30)])
            env = make_env(tmp_path, refdb, work_db, src_pg=db, llm=(url, "rt-model"))
            set_env(env, STD_GPU_API_KEY="rt-dummy-key")
            prompt_sha = hashlib.sha256(PROMPT_FILE.read_bytes()).hexdigest()
            prof = run_std(["profile", "run", "--db", PG_NAME], env)
            check(prof.returncode == 0, f"RT3[4] profile exit {prof.returncode}")
            for mode, is_vote in modes:
                Stub.mode = mode
                r = run_std(["bindings", "suggest", "--db", PG_NAME], env)
                row = binding(work_db, "t_x", "col_a")
                vote = row["detection"]["model_vote"]
                ok = (
                    r.returncode == 0
                    and "Traceback" not in r.stderr
                    and isinstance(vote, dict)
                    and vote.get("prompt_sha256") == prompt_sha
                )
                if is_vote:
                    ok = ok and "error" not in vote and vote.get("entity_type") == "skill"
                else:
                    ok = (
                        ok
                        and "error" in vote
                        and vote.get("entity_type") is None
                        and "confidence" not in vote
                        and row["detection"]["suggested"] in (None, "none")
                    )
                check(ok, f"RT3[4a] {mode} (vote={is_vote}): exit {r.returncode} vote {vote}")
    finally:
        server.shutdown()
