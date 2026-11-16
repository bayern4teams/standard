"""Red-team probes of P2-S08 (round 1). Not a contract test. Run by path on the server:
`pytest -q -p no:randomly -n 0 -s evidence/P2-S08/redteam/test_rt_p2s08.py`. Each probe prints
`RT <id> ...` lines; the verdict is read from those lines (probes assert nothing, so every probe
runs). Real Postgres, real `std` command; models are the fake HTTP servers of
tests/unit/model_server.py (no real LLM call).
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import psycopg

os.environ["TESTCONTAINERS_RYUK_DISABLED"] = "true"
TESTS = Path(__file__).resolve().parents[3] / "tests"
sys.path[:0] = [
    str(TESTS), str(TESTS / "contract" / "p2_s08"), str(TESTS / "contract" / "p2_s06"),
    str(TESTS / "contract" / "p1_s06"), str(TESTS / "unit"),
]  # fmt: skip

from p1_s06_world import world  # noqa: E402
from p2_s06_world import model_server, set_env  # noqa: E402
from p2_s08_world import (  # noqa: E402
    FINAL, CANDIDATE, FakeLlm, add_policy, phase, phase_events, plant_db, plant_mapping,
    planted_orgs, printed, rows, snapshot, tag, tier1_world, tier3_world,
)  # fmt: skip
from support.cli import REPO, child_env, run_std  # noqa: E402
from support.containers import PgServer, WorkDb, refdb, work_db, src_pg, write_env  # noqa: E402, F401


def emit(rt: str, text: Any) -> None:
    print(f"RT {rt} {text}", flush=True)


def res(r: subprocess.CompletedProcess[str]) -> str:
    return f"rc={r.returncode} out={printed(r)[-300:]!r}"


def cnt(work: WorkDb, table: str) -> int:
    return rows(work, f"SELECT count(*) FROM work.{table}")[0][0]


def popen(env: Path, *args: str) -> subprocess.Popen[str]:
    return subprocess.Popen(
        ["uv", "run", "std", *args], cwd=env.parent, env=child_env(),
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True,
    )  # fmt: skip


# ----------------------------------------------------------------------------- RT-01 arguments
def test_rt01_arguments(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> None:
    llm = FakeLlm()
    try:
        with tier1_world(refdb, work_db, tmp_path, 3, llm=llm) as w:
            b = str(w.binding_id)
            before = snapshot(work_db)
            ev0 = cnt(work_db, "decision_event")
            cases = {
                "unknown": ["--binding", b, "--phase", "bogus"],
                "rerank": ["--binding", b, "--phase", "rerank"],
                "tier2": ["--binding", b, "--phase", "tier2"],
                "empty": ["--binding", b, "--phase", ""],
                "case": ["--binding", b, "--phase", "TIER1"],
                "tier-1": ["--binding", b, "--phase", "tier-1"],
                "tier0+tiers5": ["--binding", b, "--phase", "tier1", "--tiers", "5"],
                "repeat": ["--binding", b, "--phase", "tier1", "--phase", "rerank"],
                "db_alone": ["--db", "p2s08"],
                "db_unknown": ["--db", "nope", "--phase", "tier1"],
                "db_sqli": ["--db", "x' OR '1'='1", "--phase", "tier1"],
                "binding_missing": ["--binding", "999999", "--phase", "tier1"],
                "binding_neg": ["--binding", "-1", "--phase", "tier1"],
                "binding_text": ["--binding", "abc", "--phase", "tier1"],
                "none": ["--phase", "tier1"],
                "db_and_binding": ["--db", "nope", "--binding", b, "--phase", "tier1"],
                "no_phase_db": ["--db", "p2s08"],
            }
            for name, args in cases.items():
                emit(f"01.{name}", res(run_std(["run", *args], w.env)))
            emit("01.unchanged", f"state_same={snapshot(work_db) == before} "
                 f"events_same={cnt(work_db, 'decision_event') == ev0}")
    finally:
        llm.server.close()


# ----------------------------------------------------------------------------- RT-02 bindings
def test_rt02_unconfirmed_binding(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> None:
    t = tag()
    n = [f"zz rt02 {t} a", f"zz rt02 {t} b"]
    with planted_orgs(refdb, n) as ents:
        ((bs, vs), (bc, vc)) = plant_db(
            work_db, "rt02", [("suggested", "organization", n), ("confirmed", "organization", n)]
        )
        add_policy(work_db, 2, "organization", tiers=[0, 1])
        from p2_s08_world import current_fingerprint
        fp = current_fingerprint(refdb, work_db, 2)
        for v in vs + vc:
            plant_mapping(work_db, v, fp, "needs_review")
        env = write_env(tmp_path / "env", refdb=refdb, work_db=work_db.name)
        emit("02.suggested_binding", res(phase(env, "tier1", "--binding", str(bs))))
        emit("02.suggested_events", rows(work_db, "SELECT action FROM work.decision_event WHERE action LIKE 'phase.%%'"))
        emit("02.db_mixed", res(phase(env, "tier1", "--db", "rt02")))
        emit("02.db_mixed_sets", {"suggested": rows(work_db, "SELECT count(*) FROM work.candidate_set WHERE value_id = ANY(%s)", vs)[0][0],
                                  "confirmed": rows(work_db, "SELECT count(*) FROM work.candidate_set WHERE value_id = ANY(%s)", vc)[0][0]})
        # binding revoked/rejected after being confirmed
        with psycopg.connect(work_db.admin_url(), autocommit=True) as c:
            try:
                c.execute("UPDATE work.source_binding SET status = 'rejected' WHERE binding_id = %s", [bc])
                emit("02.reject_update", "ok")
            except Exception as exc:  # noqa: BLE001
                emit("02.reject_update", f"refused {type(exc).__name__}: {str(exc)[:100]}")
        emit("02.after_status", res(phase(env, "tier1", "--db", "rt02")))


# ----------------------------------------------------------------------------- RT-03 failure events
def test_rt03_failure_counts(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> None:
    llm = FakeLlm()
    orig = llm.answer
    state = {"n": 0}

    def answer(method: str, path: str, body: Any) -> tuple[int, Any]:
        if method == "POST" and body.get("tool_choice") == "none":
            state["n"] += 1
            if state["n"] >= 3:
                return 400, {"error": "bad"}
        return orig(method, path, body)

    llm.server.close()
    llm.server = model_server(answer)
    try:
        with tier1_world(refdb, work_db, tmp_path, 5, llm=llm) as w:
            b = str(w.binding_id)
            emit("03.tier1", res(phase(w.env, "tier1", "--binding", b)))
            emit("03.tier3_fail", res(phase(w.env, "tier3", "--binding", b)))
            emit("03.suggestions", cnt(work_db, "suggestion"))
            emit("03.events", phase_events(work_db, w.binding_id))
            emit("03.run", rows(work_db, "SELECT status, counts, error FROM work.run ORDER BY run_id DESC LIMIT 1"))
            state["n"] = -100
            emit("03.rerun", res(phase(w.env, "tier3", "--binding", b)))
            emit("03.suggestions_after", cnt(work_db, "suggestion"))
            emit("03.calls", len(llm.calls()))
            emit("03.events2", phase_events(work_db, w.binding_id))
    finally:
        llm.server.close()


# ----------------------------------------------------------------------------- RT-04 kill -9
def test_rt04_kill9(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> None:
    llm = FakeLlm()
    orig = llm.answer
    slow = {"on": True}

    def answer(method: str, path: str, body: Any) -> tuple[int, Any]:
        if method == "POST":
            slow["n"] = slow.get("n", 0) + 1
            if slow["on"] and slow["n"] == 5:
                time.sleep(40)
        return orig(method, path, body)

    llm.server.close()
    llm.server = model_server(answer)
    try:
        with tier1_world(refdb, work_db, tmp_path, 5, llm=llm) as w:
            b = str(w.binding_id)
            emit("04.tier1", res(phase(w.env, "tier1", "--binding", b)))
            p = popen(w.env, "run", "--binding", b, "--phase", "tier3")
            for _ in range(60):
                time.sleep(0.5)
                if cnt(work_db, "suggestion") >= 2:
                    break
            os.killpg(p.pid, signal.SIGKILL)
            p.wait()
            emit("04.after_kill", {"suggestions": cnt(work_db, "suggestion"), "run": rows(work_db, "SELECT status FROM work.run ORDER BY run_id"),
                                   "events": phase_events(work_db, w.binding_id)})
            time.sleep(1)
            slow["on"] = False
            llm.server.requests.clear()
            emit("04.rerun", res(phase(w.env, "tier3", "--binding", b)))
            emit("04.after_rerun", {"suggestions": cnt(work_db, "suggestion"), "calls": len(llm.calls()),
                                    "run": rows(work_db, "SELECT status FROM work.run ORDER BY run_id"),
                                    "events": phase_events(work_db, w.binding_id)})
            # a plain `uv run std` child may survive the kill (uv wrapper): check dupes
            emit("04.dupes", rows(work_db, "SELECT value_id, count(*) FROM work.suggestion GROUP BY 1 HAVING count(*) > 1"))
    finally:
        llm.server.close()


# ----------------------------------------------------------------------------- RT-05 policy change
def test_rt05_policy_change(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> None:
    llm = FakeLlm()
    try:
        with tier1_world(refdb, work_db, tmp_path, 3, llm=llm) as w:
            b = str(w.binding_id)
            phase(w.env, "tier1", "--binding", b)
            phase(w.env, "tier3", "--binding", b)
            c0, s0 = len(llm.calls()), cnt(work_db, "suggestion")
            add_policy(work_db, 3, "organization", tiers=[0, 1, 3], tier3=llm.model)
            emit("05.tier3_before_tier1", res(phase(w.env, "tier3", "--binding", b)))
            emit("05.calls_delta_a", len(llm.calls()) - c0)
            emit("05.tier1_again", res(phase(w.env, "tier1", "--binding", b)))
            emit("05.sets", cnt(work_db, "candidate_set"))
            emit("05.tier3_again", res(phase(w.env, "tier3", "--binding", b)))
            emit("05.calls_delta_b", len(llm.calls()) - c0)
            emit("05.suggestions", (s0, cnt(work_db, "suggestion"), rows(work_db, "SELECT ref_fingerprint, count(*) FROM work.suggestion GROUP BY 1")))
            emit("05.events", [p.get("processed") for a, p in phase_events(work_db, w.binding_id) if a == "phase.end"])
    finally:
        llm.server.close()


# ----------------------------------------------------------------------------- RT-06 concurrency
def test_rt06_concurrent(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> None:
    llm = FakeLlm()
    orig = llm.answer

    def answer(method: str, path: str, body: Any) -> tuple[int, Any]:
        if method == "POST":
            time.sleep(1.0)
        return orig(method, path, body)

    llm.server.close()
    llm.server = model_server(answer)
    try:
        with tier1_world(refdb, work_db, tmp_path, 3, llm=llm) as w:
            b = str(w.binding_id)
            phase(w.env, "tier1", "--binding", b)
            ps = [popen(w.env, "run", "--binding", b, "--phase", "tier3") for _ in range(3)]
            outs = [(p.wait(), (p.stdout.read() + p.stderr.read())[-200:]) for p in ps]  # type: ignore[union-attr]
            emit("06.tier3", outs)
            emit("06.counts", {"suggestions": cnt(work_db, "suggestion"), "calls": len([c for c in llm.calls() if c["body"].get("tool_choice") == "none"]),
                               "dupes": rows(work_db, "SELECT value_id, count(*) FROM work.suggestion GROUP BY 1 HAVING count(*) > 1"),
                               "runs": rows(work_db, "SELECT status, error FROM work.run")})
            emit("06.events", phase_events(work_db, w.binding_id))
    finally:
        llm.server.close()


# ----------------------------------------------------------------------------- RT-07 queue
def test_rt07_queue(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> None:
    llm = FakeLlm()
    orig = llm.answer
    down = {"on": True}

    def answer(method: str, path: str, body: Any) -> tuple[int, Any]:
        if method == "POST" and down["on"]:
            return 503, {"error": "busy"}
        return orig(method, path, body)

    llm.server.close()
    llm.server = model_server(answer)
    try:
        with tier1_world(refdb, work_db, tmp_path, 5, llm=llm) as w:
            b = str(w.binding_id)
            phase(w.env, "tier1", "--binding", b)
            for i in range(3):
                emit(f"07.run{i}_chat_503", res(phase(w.env, "tier3", "--binding", b)))
                emit(f"07.queue{i}", rows(work_db, "SELECT count(*), max(attempts) FROM work.work_queue"))
            emit("07.events", phase_events(work_db, w.binding_id))
            down["on"] = False
            emit("07.up", res(phase(w.env, "tier3", "--binding", b)))
            emit("07.queue_after_up", rows(work_db, "SELECT count(*) FROM work.work_queue"))
            emit("07.suggestions", cnt(work_db, "suggestion"))
            emit("07.rerun", res(phase(w.env, "tier3", "--binding", b)))
            emit("07.queue_after_rerun", rows(work_db, "SELECT count(*) FROM work.work_queue"))
    finally:
        llm.server.close()


def test_rt07b_order(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> None:
    with tier3_world(refdb, work_db, tmp_path, 6, tiers=[0, 1, 3]) as w:
        vids = list(w.values)
        with psycopg.connect(work_db.admin_url(), autocommit=True) as c:
            for v in (vids[4], vids[1]):
                c.execute("INSERT INTO work.work_queue (value_id, phase, reason, attempts) VALUES (%s, 'tier3', 'gpu_unavailable', 1)", [v])
            # a queue row of ANOTHER phase must not count
            c.execute("INSERT INTO work.work_queue (value_id, phase, reason, attempts) VALUES (%s, 'tier1', 'gpu_unavailable', 1)", [vids[5]])
        emit("07b.run", res(phase(w.env, "tier3", "--binding", str(w.binding_id))))
        emit("07b.jobs", w.llm.jobs())


# ----------------------------------------------------------------------------- RT-08 endpoint
def test_rt08_endpoint(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> None:
    llm = FakeLlm()
    orig = llm.answer
    mode: dict[str, Any] = {"m": "ok"}

    def answer(method: str, path: str, body: Any) -> tuple[int, Any]:
        if method == "GET" and path.endswith("/models"):
            m = mode["m"]
            if m == "hang":
                time.sleep(8)
            if m == "503":
                return 503, {"e": 1}
            if m == "404":
                return 404, {"e": 1}
            if m == "html":
                return 200, b"<html>not json</html>"
            if m == "list":
                return 200, [1, 2]
            if m == "wrongmodel":
                return 200, {"data": [{"id": "other"}]}
            if m == "huge":
                return 200, b'{"data": [{"id": "' + b"A" * (60 * 1024 * 1024) + b'"}]}'
            if m == "redirect":
                return 302, b""
        return orig(method, path, body)

    llm.server.close()
    llm.server = model_server(answer)
    try:
        with tier1_world(refdb, work_db, tmp_path, 3, llm=llm) as w:
            b = str(w.binding_id)
            phase(w.env, "tier1", "--binding", b)
            set_env(w.env, STD_GPU_READ_TIMEOUT_S="2")
            before, ev = snapshot(work_db), cnt(work_db, "decision_event")
            for m in ("503", "404", "html", "list", "wrongmodel", "redirect", "hang", "huge"):
                mode["m"] = m
                t0 = time.monotonic()
                r = phase(w.env, "tier3", "--binding", b)
                emit(f"08.{m}", f"{time.monotonic() - t0:.1f}s {res(r)}")
            emit("08.unchanged", f"state_same={snapshot(work_db) == before} events_same={cnt(work_db, 'decision_event') == ev} calls={len(llm.calls())}")
            mode["m"] = "ok"
            # key not in .env URL: closed port for LLM
            set_env(w.env, STD_LLM_URL="http://127.0.0.1:9")
            emit("08.closed_port", res(phase(w.env, "tier3", "--binding", b)))
    finally:
        llm.server.close()


# ----------------------------------------------------------------------------- RT-09 events
def test_rt09_events(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> None:
    with tier1_world(refdb, work_db, tmp_path, 3) as w:  # tiers [0,1]: tier 3 not enabled
        b = str(w.binding_id)
        emit("09.skipped_tier3", res(phase(w.env, "tier3", "--binding", b)))
        emit("09.events_after_skip", phase_events(work_db, w.binding_id))
        emit("09.tier1", res(phase(w.env, "tier1", "--binding", b)))
        with psycopg.connect(work_db.app_url(), autocommit=True) as app:
            for q in ("UPDATE work.decision_event SET payload = '{}' WHERE action = 'phase.end'",
                      "DELETE FROM work.decision_event WHERE action = 'phase.start'",
                      "DELETE FROM work.work_queue"):
                try:
                    app.execute(q)
                    emit("09.append_only", f"ALLOWED: {q}")
                except Exception as exc:  # noqa: BLE001
                    emit("09.append_only", f"refused: {q[:40]} -> {type(exc).__name__}")
        emit("09.event_rows", rows(work_db, "SELECT actor, actor_type, subject_kind, subject_id, payload FROM work.decision_event WHERE action LIKE 'phase.%%'"))
        emit("09.outbox", rows(work_db, "SELECT count(*) FROM information_schema.tables WHERE table_name = 'outbox'"))


# ----------------------------------------------------------------------------- RT-10 pause + AI tiers only suggest
def test_rt10_pause_tier0(refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path) -> None:
    with world(refdb, src_pg, work_db, tmp_path) as w:
        et = w.scalar("SELECT entity_type AS e FROM work.source_binding WHERE binding_id = %s", [w.binding_id])
        with w.work() as c:
            ev = c.execute("INSERT INTO work.decision_event (actor, actor_type, action, subject_kind, subject_id) VALUES ('rt','human','audit.pause','type','x') RETURNING event_id").fetchone()
            from standard.audit.pause import NEW_VERSION_SQL
            c.execute(NEW_VERSION_SQL, [True, ev["event_id"], et])
        emit("10.paused", w.scalar("SELECT tier0_paused AS p FROM work.match_policy WHERE entity_type = %s", [et]))
        r = w.std_run("--phase", "tier0")
        emit("10.tier0_paused", res(r))
        emit("10.states", w.rows("SELECT state, count(*) AS n FROM work.value_mapping WHERE valid_to IS NULL GROUP BY 1 ORDER BY 1"))
        emit("10.events", [(a, p) for a, p in phase_events(work_db, w.binding_id)])
        # the AI phases after a paused tier 0: tier1 then states unchanged
        r = w.std_run("--phase", "tier1")
        emit("10.tier1_after", res(r))
        emit("10.states_after_tier1", w.rows("SELECT state, count(*) AS n FROM work.value_mapping WHERE valid_to IS NULL GROUP BY 1 ORDER BY 1"))
        emit("10.resolved_by_any_ai", w.rows("SELECT count(*) AS n FROM work.value_mapping WHERE state = 'resolved' AND tier > 0"))
        emit("10.rerun_tier0_runs", w.rows("SELECT status, count(*) AS n FROM work.run GROUP BY 1"))


# ----------------------------------------------------------------------------- RT-11 hostile values
def test_rt11_hostile_values(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> None:
    t = tag()
    hostile = ["", "%", "_", "'; DROP TABLE work.candidate_set;--", "a" * 100_000, "İstanbul Ünï", "שלום", "‮evil", "zz rt11 " + t, "   ", "\\", "\U0001f600"]
    with planted_orgs(refdb, [f"zz rt11 {t}"]):
        try:
            ((b, vs),) = plant_db(work_db, "rt11", [("confirmed", "organization", hostile)])
        except Exception as exc:  # noqa: BLE001
            emit("11.plant", f"refused {type(exc).__name__}: {str(exc)[:150]}")
            return
        add_policy(work_db, 2, "organization", tiers=[0, 1])
        from p2_s08_world import current_fingerprint
        fp = current_fingerprint(refdb, work_db, 2)
        for v in vs:
            plant_mapping(work_db, v, fp, "needs_review")
        env = write_env(tmp_path / "env", refdb=refdb, work_db=work_db.name)
        r = phase(env, "tier1", "--binding", str(b))
        emit("11.tier1", res(r))
        emit("11.sets", cnt(work_db, "candidate_set"))
        emit("11.events", phase_events(work_db, b))
        emit("11.table_alive", cnt(work_db, "candidate_set") >= 0)


def test_rt06b_concurrent_tier1(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> None:
    with tier1_world(refdb, work_db, tmp_path, 3) as w:
        b = str(w.binding_id)
        ps = [popen(w.env, "run", "--binding", b, "--phase", "tier1") for _ in range(3)]
        outs = [(p.wait(), (p.stdout.read() + p.stderr.read())[-160:]) for p in ps]  # type: ignore[union-attr]
        emit("06b.tier1", outs)
        emit("06b.sets", cnt(work_db, "candidate_set"))
        emit("06b.events", phase_events(work_db, w.binding_id))
        emit("06b.dupes", rows(work_db, "SELECT value_id, count(*) FROM work.candidate_set GROUP BY 1 HAVING count(*) > 1"))
