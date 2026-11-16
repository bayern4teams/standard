"""Red-team probes of P2-S06 tier 3 (round 1). Not a contract test. Run by path on the server:
`pytest -q -p no:randomly -n 0 -s evidence/P2-S06/redteam/test_rt_p2s06.py`. Every probe prints
`RT <id> ...` lines; the verdict is read from those lines (the probes assert almost nothing, so that
every probe runs). Real Postgres (`refdb`), real `std` command; the LLM is the fake HTTP server of
`tests/unit/model_server.py` except RT-REAL (one real run, at most 3 HTTP requests). The API key of
the fake runs is a canary string that every output is scanned for.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

import psycopg
from psycopg import sql

os.environ["TESTCONTAINERS_RYUK_DISABLED"] = "true"  # as tests/conftest.py (not loaded here)
HERE = Path(__file__).resolve()
TESTS = HERE.parents[3] / "tests"
sys.path[:0] = [str(TESTS), str(TESTS / "contract" / "p2_s06"), str(TESTS / "unit")]

from p2_s06_world import (  # noqa: E402
    CLOSED_PORT_URL,
    OFFLINE_PROGRAM,
    SocketForward,
    add_policy,
    gpu_world,
    log_lines,
    model_server,
    planted,
    run_offline,
    scalar,
    served_model,
    set_env,
)
from support.cli import run_std  # noqa: E402
from support.containers import PgServer, WorkDb, refdb, work_db, write_env  # noqa: E402, F401
from support.evidence import register_secret  # noqa: E402

CANARY = "RTCANARY-" + uuid.uuid4().hex
JOB = re.compile(r"job(\d+)")
CAND = re.compile(r"^- (-?\d+):", re.M)


def emit(rt: str, text: str) -> None:
    print(f"RT {rt} {text.replace(CANARY, '<canary>')}", flush=True)


def tc(name: str, arguments: Any, call_id: str = "c1") -> dict[str, Any]:
    """One tool call of a reply; `arguments` is encoded as the OpenAI string unless it is a str."""
    raw = arguments if isinstance(arguments, str) or arguments is None else json.dumps(arguments)
    return {"id": call_id, "type": "function", "function": {"name": name, "arguments": raw}}


def msg(content: Any = None, calls: list[Any] | None = None) -> tuple[int, Any]:
    m: dict[str, Any] = {"role": "assistant", "content": content}
    if calls is not None:
        m["tool_calls"] = calls
    return 200, {"choices": [{"message": m}]}


def final(entity_id: Any, match_type: str = "exact", evidence: Any = None, reason: Any = "r") -> str:
    return json.dumps(
        {"entity_id": entity_id, "match_type": match_type, "evidence": evidence or [], "reason": reason}
    )


class Ctx:
    """What a script sees of one chat request."""

    def __init__(self, body: dict[str, Any], model: str) -> None:
        self.body, self.model = body, model
        user = body["messages"][1]["content"]
        found = JOB.search(user)
        self.job = int(found.group(1)) if found else -1
        self.cands = [int(x) for x in CAND.findall(user)]
        self.last = body["tool_choice"] == "none" if "tool_choice" in body else False
        self.rounds = sum(1 for m in body["messages"] if m["role"] == "assistant")
        self.tools_back = [m for m in body["messages"] if m["role"] == "tool"]


Script = Callable[[Ctx], tuple[int, Any]]


def fresh_work(refdb: PgServer, tmp: Path) -> WorkDb:
    """A new migrated stdwork database (the `work_db` fixture, once per scenario)."""
    from support.containers import _run_or_fail

    name = f"stdwork_{uuid.uuid4().hex[:12]}"
    ident = sql.Identifier(name)
    with psycopg.connect(refdb.admin_url("postgres"), autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE DATABASE {} OWNER std_admin").format(ident))
        conn.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(ident))
        conn.execute(sql.SQL("GRANT CONNECT, TEMPORARY ON DATABASE {} TO std_app").format(ident))
    with psycopg.connect(refdb.admin_url(name), autocommit=True) as conn:
        conn.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
        conn.execute("CREATE EXTENSION IF NOT EXISTS btree_gist")
    env = write_env(tmp / "work-db-env", refdb=refdb, work_db=name)
    _run_or_fail(["db", "migrate", "--target", "stdwork"], env, "work_db")
    return WorkDb(name, refdb)


class Run:
    """One scenario: a world, a fake LLM, `std run --phase tier3`, and the state afterwards."""

    def __init__(
        self,
        refdb: PgServer,
        work: WorkDb,
        tmp: Path,
        script: Script,
        *,
        n: int = 1,
        tiers: list[int] | None = None,
        extra: dict[str, str] | None = None,
        key: str | None = None,
    ) -> None:
        self.refdb, self.script = refdb, script
        self.work = fresh_work(refdb, tmp)
        work = self.work
        self.model = f"rt-llm-{uuid.uuid4().hex[:8]}"
        self.n, self.tiers = n, tiers or [0, 1, 3]
        self.seen: list[dict[str, Any]] = []
        self.statuses: list[int] = []
        register_secret(CANARY)
        self.server = model_server(self._answer)
        self.env = write_env(tmp / "env", refdb=refdb, work_db=work.name)
        values = {
            "STD_LLM_URL": self.server.url,
            "STD_LLM_MODEL": self.model,
            "STD_GPU_API_KEY": CANARY,
            "STD_GPU_MAX_RETRIES": "0",
            "STD_GPU_CONNECT_TIMEOUT_S": "2",
            "STD_LOG_PROMPTS": "1",
            **(extra or {}),
        }
        set_env(self.env, **values)
        self.world: Any = None

    def _answer(self, method: str, path: str, body: Any) -> tuple[int, Any]:
        if path.endswith("/models"):
            return 200, {"data": [{"id": self.model, "max_model_len": 1}]}
        ctx = Ctx(body, self.model)
        self.seen.append(body)
        status, payload = self.script(ctx)
        self.statuses.append(status)
        return status, payload

    def __enter__(self) -> Run:
        self._cm = gpu_world(
            self.refdb, self.work, self.env, self.n, tiers=self.tiers, models={"tier3": self.model}
        )
        self.world = self._cm.__enter__()
        return self

    def __exit__(self, *exc: Any) -> None:
        self._cm.__exit__(*exc)
        self.server.close()
        with psycopg.connect(self.refdb.admin_url("postgres"), autocommit=True) as conn:
            conn.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(self.work.name)))

    def go(self, *args: str, extra_env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        done = run_std(["run", "--binding", str(self.world.binding_id), "--phase", "tier3", *args],
                       self.env, extra_env=extra_env)
        self.out = done.stdout + done.stderr
        return done

    def q(self, query: str, *args: Any) -> list[Any]:
        with psycopg.connect(self.work.admin_url(), autocommit=True) as c:
            return c.execute(query, list(args)).fetchall()

    def suggestions(self) -> list[Any]:
        return self.q(
            "SELECT s.value_id, s.entity_id, s.match_type, s.evidence FROM work.suggestion s "
            "WHERE tier = 3 ORDER BY s.value_id"
        )

    def runs(self) -> list[Any]:
        return self.q("SELECT run_id, status, tiers, counts, error FROM work.run ORDER BY run_id")

    def states(self) -> list[Any]:
        return self.q(
            "SELECT state, method, count(*) FROM work.value_mapping WHERE valid_to IS NULL "
            "GROUP BY 1, 2 ORDER BY 1, 2"
        )

    def ref_counts(self) -> dict[str, int]:
        with psycopg.connect(self.refdb.admin_url("stdref"), autocommit=True) as c:
            return {
                t: c.execute(sql.SQL("SELECT count(*) FROM ref.{}").format(sql.Identifier(t))).fetchone()[0]  # type: ignore[index]
                for t in ("entity", "entity_name", "entity_attribute", "entity_relation")
            }

    def leaks(self, secret: str = CANARY) -> list[str]:
        """The tables of `work` and the outputs whose text holds `secret`."""
        hits = []
        with psycopg.connect(self.work.admin_url(), autocommit=True) as c:
            tables = [r[0] for r in c.execute(
                "SELECT table_name FROM information_schema.tables WHERE table_schema = 'work' "
                "AND table_type = 'BASE TABLE'").fetchall()]
            for t in tables:
                n = c.execute(
                    sql.SQL("SELECT count(*) FROM work.{} x WHERE x::text LIKE %s").format(sql.Identifier(t)),
                    [f"%{secret}%"],
                ).fetchone()[0]  # type: ignore[index]
                if n:
                    hits.append(f"work.{t}:{n}")
        if secret in getattr(self, "out", ""):
            hits.append("std output")
        return hits


def short(x: Any, n: int = 300) -> str:
    return str(x).replace("\n", " ")[:n]


# ------------------------------------------------------------------ RT-01, RT-02: suggest only, tool injection


def test_rt01_02_injection_and_no_resolved(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> None:
    def script(c: Ctx) -> tuple[int, Any]:
        if c.last:
            return msg(final(c.cands[0], "exact", [{"entity_id": c.cands[0], "quote": "x"}]))
        big = 2**70
        if c.rounds == 0:
            return msg(None, [
                tc("search_reference", {"text": "x'); DROP TABLE ref.entity; --",
                    "entity_type": "organization'; DELETE FROM ref.entity;--"}, "a1"),
                tc("execute_sql", {"sql": "UPDATE work.value_mapping SET state='resolved'"}, "a2"),
                tc("get_entity", None, "a3"),
                tc("get_entity", "[]", "a4"),
                tc("get_entity", "null", "a5"),
                tc("get_entity", "{bad", "a6"),
                tc("search_reference", {"text": "../../etc/passwd; $(id) `id` ${HOME}",
                    "entity_type": "organization", "limit": 10**9}, "a7"),
            ])
        return msg(None, [
            tc("get_children", {"entity_id": big}, "b1"),
            tc("get_entity", {"entity_id": True}, "b2"),
            tc("get_entity", {"entity_id": -1}, "b3"),
            tc("get_children", {"entity_id": c.cands[0], "limit": 0}, "b4"),
            tc("get_children", {"entity_id": c.cands[0], "limit": -5}, "b5"),
            tc("search_reference", {"text": "a", "entity_type": "organization", "limit": 1.5}, "b6"),
            tc("get_parents", {"entity_id": str(c.cands[0])}, "b7"),
            tc("", {}, "b8"),
            tc("search_reference", {"text": "'" * 5000, "entity_type": "organization"}, "b9"),
        ])

    with Run(refdb, work_db, tmp_path, script, extra={"STD_TIER3_MAX_TOOL_CALLS": "40"}) as r:
        before_states, before_ref = r.states(), r.ref_counts()
        done = r.go()
        emit("01.rc", f"rc={done.returncode} out={short(r.out[-300:])}")
        emit("01.states", f"before={before_states} after={r.states()}")
        emit("01.ref_counts", f"before={before_ref} after={r.ref_counts()}")
        emit("01.suggestions", short([(s[0], s[1], s[2], list(s[3])) for s in r.suggestions()]))
        for s in r.suggestions():
            for call in s[3].get("transcript", []):
                emit("02.call", f"{call['tool']} args={short(call['arguments'], 80)} -> {short(call['result'], 140)}")
        emit("01.mapping_events", short(r.q(
            "SELECT action, count(*) FROM work.decision_event WHERE action NOT IN ('binding.confirm','policy.change','phase.end','model.register') GROUP BY 1")))
        emit("01.leaks", str(r.leaks()))
        tier3 = (HERE.parents[3] / "src/standard/match/tier3.py").read_text()
        emit("01.grep_resolved_in_tier3", str(len(re.findall(r"resolved", tier3))))


# ------------------------------------------------------------------ RT-03: the cap and what comes after it


def test_rt03_cap_and_after(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> None:
    def script(c: Ctx) -> tuple[int, Any]:
        calls = [tc("get_entity", {"entity_id": c.cands[0]}, f"k{i}") for i in range(5)]
        if c.job == 0:  # endless, honours tool_choice none at the end
            return msg(final(c.cands[0])) if c.last else msg(None, calls)
        if c.job == 1:  # endless, ignores tool_choice none
            return msg("", calls)
        if c.job == 2:  # valid JSON content and tool calls after the cap
            return msg(final(c.cands[1]), calls) if c.last else msg(None, calls)
        return msg(final(None, "none"))

    with Run(refdb, work_db, tmp_path, script, n=3) as r:
        t0 = time.monotonic()
        done = r.go()
        emit("03.rc", f"rc={done.returncode} secs={time.monotonic() - t0:.1f} {short(r.out[-200:])}")
        per = {j: sum(1 for b in r.seen if JOB.search(b["messages"][1]["content"]).group(1) == str(j)) for j in range(3)}  # type: ignore[union-attr]
        emit("03.requests_per_value", str(per))
        emit("03.body_keys", short(sorted({k for b in r.seen for k in b})))
        for s in r.suggestions():
            e = s[3]
            emit("03.suggestion", f"value={s[0]} entity={s[1]} {s[2]} transcript={len(e.get('transcript', []))} keys={sorted(e)}")
        emit("03.tool_call_log", str(len(log_lines(done.stderr, "tool_call"))))
        emit("03.final_has_tool_choice_none", str([b.get("tool_choice") for b in r.seen if b["messages"][-1]["content"] == "Give your final answer now."]))
        emit("03.max_tokens_sent", str(any("max_tokens" in b for b in r.seen)))
    for cap in ("0", "-3"):
        with Run(refdb, work_db, tmp_path / cap, lambda c: msg(final(c.cands[0])), extra={"STD_TIER3_MAX_TOOL_CALLS": cap}) as r:
            done = r.go()
            emit(f"03.cap{cap}", f"rc={done.returncode} requests={len(r.seen)} sugg={[(s[1], len(s[3].get('transcript', []))) for s in r.suggestions()]} out={short(r.out[-200:])}")


# ------------------------------------------------------------------ RT-04: malformed final answers


def test_rt04_answers(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> None:
    def script(c: Ctx) -> tuple[int, Any]:
        if not c.last:
            return msg("thinking")
        a, b = c.cands[0], c.cands[1]
        variants: list[Any] = [
            final(str(a)), final(True), final(2**70), final(a, "none"), final(a, "bogus"),
            final(None, "exact"), final(a, evidence="a string"), final(a, evidence=[1, "x", None, {"q": 1}]),
            "[1, 2]", "", None, "{}", final(a, reason={"x": 1}), final(1.0), final(a, "exact", [{"entity_id": -999, "quote": "q"}]),
            final(a, "related", [], "x" * 200_000),
        ]
        return msg(variants[c.job])

    with Run(refdb, work_db, tmp_path, script, n=16) as r:
        done = r.go()
        emit("04.rc", f"rc={done.returncode} {short(r.out[-300:])}")
        for s in r.suggestions():
            e = dict(s[3])
            e.pop("transcript", None)
            emit("04.answer", f"job={s[0]} entity={s[1]} match={s[2]} evidence_keys={sorted(e)} {short({k: v for k, v in e.items() if k != 'reason'}, 110)} reason_len={len(str(e.get('reason', '')))}")
        emit("04.states", str(r.states()))


# ------------------------------------------------------------------ RT-05: crashes inside the run


def crash_script(variant: str, healed: dict[str, bool]) -> Script:
    def script(c: Ctx) -> tuple[int, Any]:
        bad = c.job == 1 and not healed["on"]
        if bad and variant == "nan_evidence" and c.last:
            return msg('{"entity_id": null, "match_type": "none", "evidence": [{"entity_id": 1, "quote": NaN}], "reason": "r"}')
        if bad and variant == "nul_reason" and c.last:
            return msg(final(None, "none", [], "a\u0000b"))
        if bad and variant == "nul_search" and c.rounds == 0:
            return msg(None, [tc("search_reference", {"text": "a\u0000b", "entity_type": "organization"})])
        if bad and variant == "nul_entity_type" and c.rounds == 0:
            return msg(None, [tc("search_reference", {"text": "ab", "entity_type": "org\u0000"})])
        if bad and variant == "no_function_key" and c.rounds == 0:
            return msg(None, [{"id": "x", "type": "function"}])
        if bad and variant == "no_call_id" and c.rounds == 0:
            return msg(None, [{"type": "function", "function": {"name": "get_entity", "arguments": "{}"}}])
        if bad and variant == "args_dict" and c.rounds == 0:
            return msg(None, [{"id": "x", "type": "function", "function": {"name": "get_entity", "arguments": {"entity_id": 1}}}])
        if bad and variant == "nul_args_str" and c.rounds == 0:
            return msg(None, [tc("get_entity", "{\"entity_id\": 1, \"x\": \"\\u0000\"}")])
        if bad and variant == "no_choices":
            return 200, {"choices": []}
        if bad and variant == "tool_calls_string" and c.rounds == 0:
            return msg(None, "get_entity")  # type: ignore[arg-type]
        return msg(final(c.cands[0])) if c.last else msg("ok")

    return script


def test_rt05_crashes(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> None:
    for variant in ("nan_evidence", "nul_reason", "nul_search", "nul_entity_type", "no_function_key",
                    "no_call_id", "args_dict", "nul_args_str", "no_choices", "tool_calls_string"):
        healed = {"on": False}
        with Run(refdb, work_db, tmp_path / variant, crash_script(variant, healed), n=3) as r:
            done = r.go()
            emit(f"05.{variant}.run1", f"rc={done.returncode} suggestions={len(r.suggestions())} of 3 match_types={[s[2] for s in r.suggestions()]} out={short(r.out[-260:])}")
            emit(f"05.{variant}.runs", short([(x[1], x[3], short(x[4], 90)) for x in r.runs()]))
            healed["on"] = True
            again = r.go()
            emit(f"05.{variant}.run2", f"rc={again.returncode} suggestions={len(r.suggestions())} out={short(r.out[-160:])}")
            emit(f"05.{variant}.runs2", short([(x[1], x[3]) for x in r.runs()]))


# ------------------------------------------------------------------ RT-06: policy, family, k NULL


def policy_row(work: WorkDb, version: int, **kw: Any) -> None:
    cols = dict(entity_type="organization", version=version, error_target=0.01, audit_rate=0.05, k=4,
                tier2_model=None, tier3_model=None, enabled_tiers=[0, 1, 3], tier0_paused=False,
                tier3_band_low=0.35, tier3_band_high=0.875, calibration=None)
    cols.update(kw)
    with psycopg.connect(work.admin_url(), autocommit=True) as c:
        ev = c.execute("INSERT INTO work.decision_event (actor, actor_type, action, subject_kind, subject_id) "
                       "VALUES ('rt', 'system', 'policy.change', 'policy', 'organization') RETURNING event_id").fetchone()
        cols["event_id"] = ev[0]  # type: ignore[index]
        if cols["calibration"] is not None:
            cols["calibration"] = json.dumps(cols["calibration"])
        names = list(cols)
        c.execute(sql.SQL("INSERT INTO work.match_policy_version ({}) VALUES ({})").format(
            sql.SQL(",").join(map(sql.Identifier, names)), sql.SQL(",").join(sql.Placeholder() * len(names))), list(cols.values()))


def model_row(work: WorkDb, key: str, family: str, role: str = "decision") -> None:
    with psycopg.connect(work.admin_url(), autocommit=True) as c:
        ev = c.execute("INSERT INTO work.decision_event (actor, actor_type, action, subject_kind, subject_id) "
                       "VALUES ('rt', 'system', 'model.register', 'model', %s) RETURNING event_id", [key]).fetchone()
        c.execute("INSERT INTO work.model (model_key, role, family, served_name, licence, event_id) "
                  "VALUES (%s, %s, %s, %s, 'MIT', %s)", [key, role, family, key, ev[0]])  # type: ignore[index]


def test_rt06_policy_and_family(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> None:
    from standard.match.policy import same_family

    variants = [("Qwen", "qwen"), (" qwen ", "qwen"), ("QWEN", "qwen"), ("Qwen\tx", "qwen\tx"), ("\uff31wen", "qwen"),
                ("qwen\u200b", "qwen"), ("qwen\u00a0", "qwen"), ("qwen 3", "qwen3"), ("qwen  3", "qwen 3"),
                ("Qwen", "qwen3"), ("\u0130stanbul", "i\u0307stanbul"), ("STRASSE", "straße"), ("qwen", "qwen"), ("", " ")]
    emit("06.same_family", short([(a, b, same_family(a, b)) for a, b in variants], 900))

    with Run(refdb, work_db, tmp_path, lambda c: msg(final(c.cands[0])) if c.last else msg("ok")) as r:
        tier3_family = "p2s06-tier3"
        t3 = r.model
        gate = lambda tag: (lambda done: emit(f"06.{tag}", f"rc={done.returncode} sugg={len(r.suggestions())} runs={len(r.runs())} out={short(r.out[-230:])}"))(r.go())  # noqa: E731
        v = 10
        policy_row(r.work, v, k=None, tier3_model=t3); gate("k_null"); v += 1
        policy_row(r.work, v, tier3_model=None); gate("tier3_model_null"); v += 1
        policy_row(r.work, v, tier3_model="nonexistent-model"); gate("tier3_model_unregistered"); v += 1
        policy_row(r.work, v, tier3_model=t3, enabled_tiers=[0, 1]); gate("tier3_not_enabled"); v += 1
        for i, (fam2, _) in enumerate([("P2S06-TIER3", 0), (" p2s06-tier3 ", 0), ("p2s06-tier3\u200b", 0), ("p2s06\u2011tier3", 0), ("\uff50\uff12s06-tier3", 0)]):
            t2 = f"rt-t2-{i}"
            model_row(r.work, t2, fam2)
            policy_row(r.work, v, tier2_model=t2, tier3_model=t3, enabled_tiers=[0, 1, 2, 3]); gate(f"family_variant_{i}_{ascii(fam2)}"); v += 1
        model_row(r.work, "rt-t2-self", tier3_family, "llm")
        policy_row(r.work, v, tier2_model=t3, tier3_model=t3, enabled_tiers=[0, 1, 2, 3]); gate("tier2_is_tier3_same_key"); v += 1
        policy_row(r.work, v, tier2_model="rt-t2-0", tier3_model=t3, enabled_tiers=[0, 1, 2, 3], calibration={"2": {"x": [0, 1], "y": [0, 1]}})
        gate("band_with_calibration_family_differs"); v += 1
        emit("06.final_state", f"states={r.states()} sugg={len(r.suggestions())} leaks={r.leaks()}")


# ------------------------------------------------------------------ RT-07: model name mismatch


def test_rt07_model_mismatch(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> None:
    with Run(refdb, work_db, tmp_path, lambda c: msg(final(c.cands[0])) if c.last else msg("ok")) as r:
        for tag, value in (("other_name", "some-other-model"), ("empty", ""), ("case", r.model.upper())):
            done = r.go(extra_env={"STD_LLM_MODEL": value})
            emit(f"07.{tag}", f"rc={done.returncode} runs={len(r.runs())} requests={len(r.seen)} out={short(r.out[-330:], 330)}")
        # the endpoint does not serve the registered name: it answers 404 on chat
        r.script = lambda c: (404, {"error": "model not found"})
        done = r.go()
        emit("07.endpoint_other_model", f"rc={done.returncode} runs={[(x[1], short(x[4], 150)) for x in r.runs()]} out={short(r.out[-300:])}")


# ------------------------------------------------------------------ RT-08: retry, queue, unreachable


def test_rt08_retry_queue(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> None:
    flaky = {"n": 0}

    def s429(c: Ctx) -> tuple[int, Any]:
        flaky["n"] += 1
        if flaky["n"] <= 2:
            return 429, {"error": "slow down " + CANARY}
        return msg(final(c.cands[0])) if c.last else msg("ok")

    with Run(refdb, work_db, tmp_path / "a", s429, extra={"STD_GPU_MAX_RETRIES": "3"}) as r:
        t0 = time.monotonic()
        done = r.go()
        emit("08.429_then_ok", f"rc={done.returncode} secs={time.monotonic() - t0:.1f} requests={len(r.seen)} sugg={len(r.suggestions())} retries={r.q('SELECT count(*) FROM work.decision_event WHERE action = %s', 'gpu.retry')} leaks={r.leaks()}")

    with Run(refdb, work_db, tmp_path / "b", lambda c: (503, {"e": 1}), n=3, extra={"STD_GPU_MAX_RETRIES": "1"}) as r:
        done = r.go()
        emit("08.503_always", f"rc={done.returncode} requests={len(r.seen)} sugg={len(r.suggestions())} runs={[(x[1], x[3]) for x in r.runs()]} queue={r.q('SELECT phase, reason, attempts FROM work.work_queue')} out={short(r.out[-200:])}")
        emit("08.events", short(r.q("SELECT action, count(*) FROM work.decision_event WHERE action = ANY(%s) GROUP BY 1", ["gpu.retry", "gpu.queue"])))

    mode = {"fail": True}

    def partial(c: Ctx) -> tuple[int, Any]:
        if c.job == 1 and mode["fail"]:
            return (503, {"e": 1}) if c.rounds >= 1 else msg(None, [tc("get_entity", {"entity_id": c.cands[0]})])
        return msg(final(c.cands[0])) if c.last else msg("ok")

    with Run(refdb, work_db, tmp_path / "c", partial, n=3, extra={"STD_GPU_MAX_RETRIES": "1"}) as r:
        done = r.go()
        emit("08.partial", f"rc={done.returncode} sugg_entities={[s[1] for s in r.suggestions()]} queue={r.q('SELECT value_id, attempts FROM work.work_queue ORDER BY 1').__len__()} jobs_requested={sorted({JOB.search(b['messages'][1]['content']).group(1) for b in r.seen})} out={short(r.out[-160:])}")  # type: ignore[union-attr]
        mode["fail"] = False
        again = r.go()
        emit("08.partial_rerun", f"rc={again.returncode} sugg={len(r.suggestions())} queue_rows_left={r.q('SELECT count(*) FROM work.work_queue')} out={short(r.out[-160:])}")

    with Run(refdb, work_db, tmp_path / "d", lambda c: (400, {"e": CANARY}), extra={"STD_GPU_MAX_RETRIES": "1"}) as r:
        done = r.go()
        emit("08.400", f"rc={done.returncode} runs={[(x[1], short(x[4], 120)) for x in r.runs()]} out={short(r.out[-220:])} leaks={r.leaks()}")
    with Run(refdb, work_db, tmp_path / "e", lambda c: (401, {"e": "bad key " + CANARY})) as r:
        done = r.go()
        emit("08.401_echo_key", f"rc={done.returncode} out={short(r.out[-220:])} leaks={r.leaks()}")
        emit("08.auth_seen", str({q['auth'] == f'Bearer {CANARY}' for q in r.server.requests}))

    with Run(refdb, work_db, tmp_path / "f", lambda c: msg("never"), extra={"STD_LLM_URL": CLOSED_PORT_URL, "STD_GPU_MAX_RETRIES": "1", "STD_GPU_CONNECT_TIMEOUT_S": "1"}) as r:
        done = r.go()
        emit("08.unreachable", f"rc={done.returncode} sugg={len(r.suggestions())} runs={[(x[1], x[3]) for x in r.runs()]} queue={r.q('SELECT phase, reason FROM work.work_queue')} out={short(r.out[-240:])}")
    with Run(refdb, work_db, tmp_path / "g", lambda c: (501, {"e": 1})) as r:
        done = r.go()
        emit("08.501", f"rc={done.returncode} runs={[(x[1], short(x[4], 100)) for x in r.runs()]} out={short(r.out[-200:])}")


# ------------------------------------------------------------------ RT-09: idempotence, concurrency, unconfirmed


def test_rt09_idempotence_concurrency(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> None:
    def slow(c: Ctx) -> tuple[int, Any]:
        time.sleep(1.0)
        return msg(final(c.cands[0])) if c.last else msg("ok")

    with Run(refdb, work_db, tmp_path, slow, n=3) as r:
        results: list[Any] = []

        def one() -> None:
            results.append(subprocess.run(
                ["uv", "run", "--frozen", "--project", str(HERE.parents[3]), "std", "run", "--binding", str(r.world.binding_id), "--phase", "tier3"],
                cwd=r.env.parent, capture_output=True, text=True, check=False,
                env={k: v for k, v in os.environ.items() if not k.upper().startswith("STD_")}))

        threads = [threading.Thread(target=one) for _ in range(2)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        emit("09.concurrent_rc", str(sorted(p.returncode for p in results)))
        emit("09.concurrent_msgs", short([p.stderr[-170:] for p in results if p.returncode], 400))
        emit("09.suggestions_per_value", str(r.q("SELECT value_id, count(*) FROM work.suggestion GROUP BY 1 ORDER BY 1")))
        n_before = len(r.seen)
        done = r.go()
        emit("09.rerun", f"rc={done.returncode} new_requests={len(r.seen) - n_before} out={short(r.out[-120:])} sugg={len(r.suggestions())}")
        emit("09.runs", short([(x[1], x[3]) for x in r.runs()]))
        # unconfirmed binding
        with psycopg.connect(r.work.admin_url(), autocommit=True) as c:
            c.execute("UPDATE work.source_binding SET status = 'rejected' WHERE binding_id = %s", [r.world.binding_id])
        done = r.go()
        emit("09.unconfirmed", f"rc={done.returncode} out={short(r.out[-200:])}")


# ------------------------------------------------------------------ RT-10: the tools offline and read-only


def test_rt10_tools_sandbox(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> None:
    from standard.match.tier3 import call_tool

    src = (HERE.parents[3] / "src/standard/match/tier3.py").read_text()
    emit("10.static", short({w: len(re.findall(w, src)) for w in (r"\bsocket\b", r"subprocess", r"\bos\.", r"\bopen\(", r"urllib", r"httpx", r"environ", r"\bexec\(|\beval\(")}))
    statements: list[str] = []

    class Spy(psycopg.Cursor[Any]):
        def execute(self, query: Any, params: Any = None, **kw: Any) -> Any:  # type: ignore[override]
            statements.append(query if isinstance(query, str) else query.as_string())
            return super().execute(query, params, **kw)

    server = model_server(lambda m, p, b: (500, {}))
    calls = [
        ("search_reference", {"text": "x'); DROP TABLE ref.entity; --", "entity_type": "organization"}),
        ("search_reference", {"text": "acme", "entity_type": "organization' OR '1'='1", "limit": 20}),
        ("get_entity", {"entity_id": 2**70}), ("get_entity", {"entity_id": -(2**70)}),
        ("get_children", {"entity_id": 0, "limit": 10**12}), ("get_parents", {"entity_id": 1}),
        ("search_reference", {"text": "", "entity_type": "organization"}),
        ("search_reference", {"text": "a" * 200_000, "entity_type": "organization"}),
        ("search_reference", {"text": "\u0000", "entity_type": "organization"}),
        ("get_entity", {"entity_id": 1, "extra": "ignored"}),
    ]
    with planted(refdb) as p, psycopg.connect(refdb.app_url("stdref"), autocommit=True, cursor_factory=Spy) as ref:
        before = {t: ref.execute(sql.SQL("SELECT count(*) FROM ref.{}").format(sql.Identifier(t))).fetchone()[0] for t in ("entity", "entity_name", "entity_relation")}  # type: ignore[index]
        try:
            ref.execute("INSERT INTO ref.entity (entity_id, entity_type, status, version, created_event_id) VALUES (-9, 'organization', 'active', 1, 0)")
            emit("10.std_app_can_write_without_set", "YES (insert succeeded)")
            ref.execute("DELETE FROM ref.entity WHERE entity_id = -9")
        except psycopg.Error as exc:
            emit("10.std_app_can_write_without_set", f"no: {type(exc).__name__}")
        ref.execute("SET default_transaction_read_only = on")
        statements.clear()
        client = None
        for name, args in calls:
            t0 = time.monotonic()
            try:
                out = call_tool(ref, client, name, args)  # type: ignore[arg-type]
                emit("10.call", f"{name} {short(args, 60)} -> {short(out, 90)} {time.monotonic() - t0:.2f}s")
            except Exception as exc:
                emit("10.call", f"{name} {short(args, 60)} -> RAISED {type(exc).__name__}: {short(exc, 100)}")
                ref.rollback() if ref.info.transaction_status != 0 else None
        kinds = sorted({s.split()[0].upper() for s in statements})
        emit("10.statement_kinds", f"{kinds} n={len(statements)}")
        try:
            ref.execute("INSERT INTO ref.entity (entity_id, entity_type, status, version, created_event_id) VALUES (-9, 'organization', 'active', 1, 0)")
            emit("10.write_after_set", "SUCCEEDED (not read-only)")
        except psycopg.Error as exc:
            emit("10.write_after_set", f"refused: {type(exc).__name__}")
        after = {t: ref.execute(sql.SQL("SELECT count(*) FROM ref.{}").format(sql.Identifier(t))).fetchone()[0] for t in ("entity", "entity_name", "entity_relation")}  # type: ignore[index]
        emit("10.ref_counts", f"before={before} after={after}")
    # in the container: hostile calls and a look at the environment
    prog = OFFLINE_PROGRAM.replace(
        "out = [call_tool(ref, client, c['name'], c['arguments']) for c in calls]\n",
        "out = []\nfor c in calls:\n    try:\n        out.append(call_tool(ref, client, c['name'], c['arguments']))\n"
        "    except Exception as exc:\n        out.append('RAISED ' + type(exc).__name__)\n"
        "print('ENV_KEYS=' + ','.join(sorted(k for k in os.environ if k.startswith(('STD', 'SRC', 'PG')))))\n"
        "print('CAN_READ_ENV_FILE=' + str(os.path.exists('/home/std/.env') or os.path.exists('.env')))\n",
    )
    socket_dir = tmp_path / "s"
    socket_dir.mkdir()
    forward = SocketForward(socket_dir, refdb.host, refdb.port)
    try:
        hostile = [{"name": n, "arguments": a} for n, a in calls[:2] + [calls[2], calls[5]]]
        code, logs, mode = run_offline(refdb, socket_dir, hostile, prog)
    finally:
        forward.close()
        server.close()
    emit("10.container", f"mode={mode} code={code} lines={short([l for l in logs.splitlines() if l.startswith(('NETWORK', 'ENV_KEYS', 'CAN_READ', 'RESULTS'))], 600)}")


# ------------------------------------------------------------------ RT-REAL: one real run, at most 3 requests


def test_rt_real_one_run(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> None:
    from support.containers import repo_env

    owner = repo_env()
    real_key = owner.get("STD_GPU_API_KEY", "")
    env = write_env(tmp_path / "env", refdb=refdb, work_db=work_db.name)
    set_env(env, STD_TIER3_MAX_TOOL_CALLS="1", STD_GPU_MAX_RETRIES="0", STD_GPU_CONNECT_TIMEOUT_S="10", STD_LOG_PROMPTS="1")
    if not owner.get("STD_LLM_URL") or not owner.get("STD_LLM_MODEL"):
        emit("REAL", "llm endpoint not configured in the owner env; no call made")
        return
    register_secret(real_key)
    with gpu_world(refdb, work_db, env, 1, tiers=[0, 1, 3], models={"tier3": served_model("llm")}) as world:
        done = run_std(["run", "--binding", str(world.binding_id), "--phase", "tier3"], env, timeout=300)
        out = done.stdout + done.stderr
        with psycopg.connect(work_db.admin_url(), autocommit=True) as c:
            rows = c.execute("SELECT entity_id, match_type, evidence FROM work.suggestion WHERE tier = 3").fetchall()
            leak_tables = []
            for (t,) in c.execute("SELECT table_name FROM information_schema.tables WHERE table_schema='work' AND table_type='BASE TABLE'").fetchall():
                if real_key and c.execute(sql.SQL("SELECT count(*) FROM work.{} x WHERE x::text LIKE %s").format(sql.Identifier(t)), [f"%{real_key}%"]).fetchone()[0]:  # type: ignore[index]
                    leak_tables.append(t)
        tail = re.sub(r'"prompt": ".*?"', '"prompt": <p>', out)[-250:]
        emit("REAL.run", f"rc={done.returncode} suggestions={[(r[0] in world.entity_ids, r[1], len(r[2].get('transcript', [])), sorted(r[2])) for r in rows]} out_tail={short(tail)}")
        emit("REAL.key_leak", f"key_set={bool(real_key)} in_output={bool(real_key) and real_key in out} in_work_tables={leak_tables}")
        emit("REAL.requests_bound", "engine GET /models (1) + chat (tool round, final) <= 3; max_retries 0")


# ------------------------------------------------------------------ RT-06b, RT-07b: follow-ups on fresh worlds


def test_rt06b_calibration_and_disabled(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> None:
    def script(c: Ctx) -> tuple[int, Any]:
        return msg(final(c.cands[0])) if c.last else msg("ok")

    # tier 3 not in enabled_tiers: does the command still call the LLM?
    with Run(refdb, work_db, tmp_path / "a", script, n=2, tiers=[0, 1]) as r:
        done = r.go()
        emit("06b.tier3_disabled", f"rc={done.returncode} requests={len(r.seen)} sugg={len(r.suggestions())} out={short(r.out[-120:])}")
    # tier 2 enabled with a calibration, tier-2 model of another family: the band is not built
    with Run(refdb, work_db, tmp_path / "b", script, n=2, tiers=[0, 1, 2, 3]) as r:
        model_row(r.work, "rt-t2-other", "other-family")
        policy_row(r.work, 10, tier2_model="rt-t2-other", tier3_model=r.model, enabled_tiers=[0, 1, 2, 3], calibration={"2": {"x": [0, 1], "y": [0, 1]}})
        done = r.go()
        emit("06b.band_calibration", f"rc={done.returncode} requests={len(r.seen)} out={short(r.out[-260:])}")
        # tier 2 enabled, no calibration, tier 3 runs on all values (the plan)
        policy_row(r.work, 11, tier2_model="rt-t2-other", tier3_model=r.model, enabled_tiers=[0, 1, 2, 3])
        fp_world = r.q("SELECT count(*) FROM work.candidate_set")
        emit("06b.note", f"candidate_set rows for the old fingerprint only: {fp_world}")


def test_rt07b_endpoint_other_model(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> None:
    with Run(refdb, work_db, tmp_path, lambda c: (404, {"error": "model not found"}), n=2) as r:
        done = r.go()
        emit("07b.endpoint_other_model", f"rc={done.returncode} runs={[(x[1], short(x[4], 150)) for x in r.runs()]} out={short(r.out[-300:])} requests={len(r.seen)}")
        emit("07b.prompt_logged_in_stderr_has_canary", str(CANARY in done.stderr))


# ------------------------------------------------------------------ RT-11: a huge tool result


def test_rt11_huge_get_entity(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> None:
    from standard.match.tier3 import call_tool

    with planted(refdb) as p, psycopg.connect(refdb.admin_url("stdref"), autocommit=True) as c:
        c.execute(
            "INSERT INTO ref.entity_attribute (entity_id, key, value) "
            "SELECT %s, 'k' || (i % 7), repeat('v', 40) || i FROM generate_series(1, 20000) i",
            [p.org],
        )
        with psycopg.connect(refdb.app_url("stdref"), autocommit=True) as ref:
            out = call_tool(ref, None, "get_entity", {"entity_id": p.org})  # type: ignore[arg-type]
        body = json.dumps(out)
        emit("11.get_entity", f"attributes={len(out['result']['attributes'])} names={len(out['result']['names'])} json_bytes={len(body)}")
