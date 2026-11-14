"""Red-team probes of P1-S14, finishing round 1 and round 2 (re-check of ee9905f). Not a contract
test: copied by hand to the server clone as tests/contract/p1_s14/test_zz_rt2_s14.py (untracked) so
that it finds the fixtures and helpers of the locked tests, run, then removed again. Every probe
prints `RT14b <id> ...` lines; the verdict is read from those lines."""

from __future__ import annotations

import math
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

import psycopg
import pytest
from p1_s06_world import out
from p1_s14_world import (
    DATASET,
    TYPE,
    argilla_stack,
    audit_world,
    dataset_records,
    draw,
    events,
    items,
    policy,
    pull,
    report,
    set_audit_rate,
    submit_verdicts,
)
from support.cli import REPO, child_env, run_std
from support.containers import PgServer, WorkDb

LOCK_CLASS = 0x415544
HOLDER = (
    "import psycopg,sys,time;"
    "c=psycopg.connect(sys.argv[1],autocommit=True);"
    "k=c.execute('SELECT hashtext(%s)',[sys.argv[2]]).fetchone()[0];"
    "print(c.execute('SELECT pg_try_advisory_lock(%s,%s::int)',[0x415544,k]).fetchone()[0],flush=True);"
    "time.sleep(float(sys.argv[3]))"
)


def say(tag: str, text: object) -> None:
    print(f"RT14b {tag} {text}")


def tail(r: Any) -> str:
    return (out(r) if hasattr(r, "stdout") else str(r))[-260:].replace("\n", " | ")


def two(fns: list[Any]) -> list[Any]:
    res: list[Any] = [None] * len(fns)

    def go(i: int) -> None:
        try:
            res[i] = fns[i]()
        except BaseException as e:  # noqa: BLE001
            res[i] = repr(e)

    ts = [threading.Thread(target=go, args=(i,)) for i in range(len(fns))]
    [t.start() for t in ts]
    [t.join() for t in ts]
    return res


def holder(work_db: WorkDb, entity_type: str, seconds: float = 600) -> subprocess.Popen[str]:
    p = subprocess.Popen(
        [sys.executable, "-c", HOLDER, work_db.admin_url(), entity_type, str(seconds)],
        stdout=subprocess.PIPE, text=True, start_new_session=True)
    assert p.stdout is not None
    first = p.stdout.readline().strip()
    assert first == "True", first
    return p


def advisory_locks(w: Any) -> int:
    return w.scalar("SELECT count(*) AS n FROM pg_locks WHERE locktype='advisory' AND classid=%s",
                    [LOCK_CLASS])


def counts(w: Any) -> tuple[int, int, int, int]:
    """(audit_item rows, rows with verdict, audit.result events, orphan result events)."""
    its = items(w)
    used = {r["verdict_event"] for r in its if r["verdict_event"]}
    res = events(w, "audit.result")
    return (len(its), sum(1 for r in its if r["verdict"]), len(res),
            sum(1 for e in res if e["event_id"] not in used))


# ------------------------------------------------------------------ 21 lock bypass attempts


@pytest.mark.review
def test_rt14b_21_lock_bypass_and_crashed_holder(
    request: pytest.FixtureRequest, refdb: PgServer, src_pg: PgServer, work_db: WorkDb,
    tmp_path: Path,
) -> None:
    svc, rest = argilla_stack(request)
    with audit_world(refdb, src_pg, work_db, tmp_path, svc, resolved=30, audit_rate=1.0,
                     offset_ids=True) as w:
        w.run_ok()
        h = holder(work_db, TYPE)
        say("21a-lock-held-by-probe", advisory_locks(w))
        for args in (["draw", "--type", TYPE], ["pull"], ["draw", "--type", "SKILL"],
                     ["draw", "--type", "skill "], ["draw", "--type", " skill"],
                     ["draw", "--type", "skİll"], ["draw", "--type", "skill\n"],
                     ["report", "--type", TYPE]):
            r = run_std(["audit", *args], w.env)
            say("21b-while-held", (args, r.returncode, tail(r)[-170:]))
        say("21c-items-events-while-held", (len(items(w)), len(events(w, "audit.sample"))))
        # a second type's lock is independent: not tested here (no second type with a policy)
        os.killpg(h.pid, signal.SIGKILL)  # the holder crashes
        h.wait()
        time.sleep(1.0)
        say("21d-lock-after-kill", advisory_locks(w))
        r = run_std(["audit", "draw", "--type", TYPE], w.env)
        say("21e-draw-after-crash", (r.returncode, tail(r)[-120:], len(items(w))))
        # the holder is a backend that is terminated from outside (pg_terminate_backend)
        h = holder(work_db, TYPE)
        w.scalar("SELECT count(pg_terminate_backend(pid)) AS n FROM pg_locks WHERE "
                 "locktype='advisory' AND classid=%s", [LOCK_CLASS])
        time.sleep(1.0)
        say("21f-lock-after-terminate", advisory_locks(w))
        h.kill()
        # a draw and a pull at once on a world with new approvals and answered items
        ids = [r["value_id"] for r in items(w)]
        submit_verdicts(rest, {v: "correct" for v in ids})
        extra = [f"{w.prefix} extra {i}" for i in range(10)]
        for n in extra:
            w.plant_entity([n])
        w.add_source_values(extra)
        w.run_ok()
        res = two([lambda: run_std(["audit", "draw", "--type", TYPE], w.env),
                   lambda: run_std(["audit", "pull"], w.env)])
        for i, r in enumerate(res):
            say(f"21g-draw-vs-pull-{i}", (getattr(r, "returncode", r), tail(r)[-150:]))
        say("21h-counts-after-draw-vs-pull", counts(w))
        r = run_std(["audit", "pull"], w.env)
        say("21i-pull-after", (r.returncode, tail(r)[-100:], counts(w)))
        say("21j-locks-left", advisory_locks(w))


# ------------------------------------------------------------------ 22 crash in the middle of pull


@pytest.mark.review
def test_rt14b_22_kill_pull_midway(
    request: pytest.FixtureRequest, refdb: PgServer, src_pg: PgServer, work_db: WorkDb,
    tmp_path: Path,
) -> None:
    svc, rest = argilla_stack(request)
    with audit_world(refdb, src_pg, work_db, tmp_path, svc, resolved=300, audit_rate=1.0,
                     offset_ids=True) as w:
        w.run_ok()
        draw(w)
        ids = [r["value_id"] for r in items(w)]
        submit_verdicts(rest, {v: ("wrong_entity" if i < 30 else "correct")
                               for i, v in enumerate(ids)})
        cmd = ["uv", "run", "--frozen", "--project", str(REPO), "std", "audit", "pull"]
        p = subprocess.Popen(cmd, cwd=w.env.parent, env=child_env(), stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, text=True, start_new_session=True)
        t0 = time.time()
        while advisory_locks(w) == 0 and p.poll() is None and time.time() - t0 < 120:
            time.sleep(0.05)
        held = advisory_locks(w)
        time.sleep(0.4)
        finished = p.poll() is not None
        if not finished:
            os.killpg(p.pid, signal.SIGKILL)
        p.wait()
        time.sleep(1.0)
        say("22a-killed", {"lock_seen": held, "finished_before_kill": finished,
                           "returncode": p.returncode})
        say("22b-after-kill-counts", counts(w))
        say("22c-locks-after-kill", advisory_locks(w))
        say("22d-pause-state", ([p_["tier0_paused"] for p_ in policy(w)],
                                len(events(w, "audit.pause"))))
        r = run_std(["audit", "pull"], w.env)
        say("22e-second-pull", (r.returncode, tail(r)[-160:]))
        say("22f-counts-after-second-pull", counts(w))
        say("22g-pause-state", ([p_["tier0_paused"] for p_ in policy(w)],
                                len(events(w, "audit.pause"))))
        r = run_std(["audit", "pull"], w.env)
        say("22h-third-pull", (r.returncode, tail(r)[-100:], counts(w)))


# ------------------------------------------------------------------ 23 re-drawn value variants


def replace_mapping(w: Any, victim: int) -> dict[str, Any]:
    with w.work() as work:
        old = work.execute("SELECT * FROM work.value_mapping WHERE value_id = %s AND "
                           "valid_to IS NULL", [victim]).fetchone()
        work.execute("UPDATE work.value_mapping SET valid_to = now() WHERE mapping_id = %s",
                     [old["mapping_id"]])
        work.execute(
            "INSERT INTO work.value_mapping (value_id, state, entity_id, match_type, method, "
            "tier, ref_fingerprint, event_id) VALUES (%s, 'resolved', %s, %s, 'tier0.alias', "
            "0, %s, %s)",
            [victim, old["entity_id"], old["match_type"], old["ref_fingerprint"], old["event_id"]])
    return old


@pytest.mark.review
def test_rt14b_23_redrawn_value_variants(
    request: pytest.FixtureRequest, refdb: PgServer, src_pg: PgServer, work_db: WorkDb,
    tmp_path: Path,
) -> None:
    svc, rest = argilla_stack(request)
    with audit_world(refdb, src_pg, work_db, tmp_path, svc, resolved=6, audit_rate=1.0,
                     offset_ids=True) as w:
        w.run_ok()
        draw(w)
        ids = [r["value_id"] for r in items(w)]
        a, b, c = ids[0], ids[1], ids[2]
        # a: old record answered 'wrong_entity' + new record answered 'correct' (both pulled at once)
        # b: old record UNANSWERED, mapping replaced, redrawn; only the NEW record is answered
        # c: old record answered, mapping replaced, redrawn, the new record unanswered
        for v in (a, b, c):
            replace_mapping(w, v)
        # old records of a and c are answered before the redraw
        submit_verdicts(rest, {a: "wrong_entity", c: "correct"})
        draw(w)
        recs = dataset_records(rest)
        say("23a-records-per-value", {v: sum(1 for r in recs if int(r["metadata"]["value_id"]) == v)
                                      for v in (a, b, c)})
        # answer the NEW records of a and b: those with the highest batch
        newest = {}
        for r in recs:
            v = int(r["metadata"]["value_id"])
            if v in (a, b, c) and (v not in newest
                                   or int(r["metadata"]["batch"]) > int(newest[v]["metadata"]["batch"])):
                newest[v] = r
        rev = rest.new_user()
        rest.submit(rev, newest[a]["id"], {"verdict": "invalid_value"}, "submitted")
        rest.submit(rev, newest[b]["id"], {"verdict": "wrong_match_type"}, "submitted")
        say("23b-pull", pull(w))
        rows = {(r["value_id"], r["draw_event"]): (r["verdict"], r["mapping_id"]) for r in items(w)}
        for v in (a, b, c):
            say("23c-items-of-value", (v, sorted(((k[1], x[0]) for k, x in rows.items() if k[0] == v))))
        say("23d-counts", counts(w))
        say("23e-pull-again", (pull(w), counts(w)))


# ------------------------------------------------------------------ 24 foreign records vs own


@pytest.mark.review
def test_rt14b_24_foreign_skip_never_drops_own(
    request: pytest.FixtureRequest, refdb: PgServer, src_pg: PgServer, work_db: WorkDb,
    tmp_path: Path,
) -> None:
    svc, rest = argilla_stack(request)
    with audit_world(refdb, src_pg, work_db, tmp_path, svc, resolved=10, audit_rate=1.0,
                     offset_ids=True) as w:
        w.run_ok()
        draw(w)
        ds = rest.must_dataset(DATASET)
        own = dataset_records(rest)
        vid0 = int(own[0]["metadata"]["value_id"])
        batch0 = own[0]["metadata"]["batch"]
        f = {"value": "stray", "context": "{}", "approved_entity": "0: x"}
        strays = [{"fields": f}] * 120 + [{"fields": f, "metadata": {"value_id": "abc", "batch": "1"}}] * 60
        strays += [{"fields": f, "metadata": {"value_id": str(vid0)}},  # no batch
                   {"fields": f, "metadata": {"batch": batch0}},  # no value_id
                   {"fields": f, "metadata": {"value_id": "", "batch": ""}},
                   {"fields": f, "metadata": {"value_id": None, "batch": None}}]
        st, body = rest.call("POST", f"/api/v1/datasets/{ds['id']}/records/bulk",
                             {"items": strays[:100]})
        st2, _ = rest.call("POST", f"/api/v1/datasets/{ds['id']}/records/bulk",
                           {"items": strays[100:]})
        say("24a-post-strays", (st, st2, str(body)[:80]))
        rev = rest.new_user()
        allrecs = rest.records(ds["id"])
        say("24b-records-total", len(allrecs))
        n_own = 0
        # answer ALL strays first (older inserted_at), then the own records
        for r in allrecs:
            md = r.get("metadata") or {}
            if "value_id" not in md or "batch" not in md or md.get("value_id") in ("abc", "", None) \
                    or md.get("batch") in ("", None):
                rest.submit(rev, r["id"], {"verdict": "wrong_entity"}, "submitted")
        for r in allrecs:
            md = r.get("metadata") or {}
            if md.get("value_id") not in (None, "abc", "") and md.get("batch") not in (None, ""):
                rest.submit(rev, r["id"], {"verdict": "correct"}, "submitted")
                n_own += 1
        r = run_std(["audit", "pull"], w.env)
        say("24c-pull", (r.returncode, tail(r)[-200:]))
        say("24d-own-answered-vs-verdicts", (n_own, counts(w)))
        say("24e-verdict-set", sorted({x["verdict"] for x in items(w) if x["verdict"]}))
        say("24f-wrong-entity-from-strays", sum(1 for x in items(w) if x["verdict"] == "wrong_entity"))


@pytest.mark.review
def test_rt14b_25_spoofed_and_lenient_keys(
    request: pytest.FixtureRequest, refdb: PgServer, src_pg: PgServer, work_db: WorkDb,
    tmp_path: Path,
) -> None:
    svc, rest = argilla_stack(request)
    with audit_world(refdb, src_pg, work_db, tmp_path, svc, resolved=6, audit_rate=1.0,
                     offset_ids=True) as w:
        w.run_ok()
        draw(w)
        ds = rest.must_dataset(DATASET)
        own = dataset_records(rest)
        o = {i: (int(r["metadata"]["value_id"]), int(r["metadata"]["batch"]))
             for i, r in enumerate(own)}
        f = {"value": "stray", "context": "{}", "approved_entity": "0: x"}
        lenient = [
            f"{str(o[0][0])[0]}_{str(o[0][0])[1:]}",  # 5_001
            f" {o[1][0]} ",
            "".join(chr(0x660 + int(d)) for d in str(o[2][0])),  # Arabic-Indic digits
            f"{o[3][0]}.0",
            f"+{o[4][0]}",
        ]
        items_ = [{"fields": f, "metadata": {"value_id": s, "batch": str(o[i][1])}}
                  for i, s in enumerate(lenient)]
        st, body = rest.call("POST", f"/api/v1/datasets/{ds['id']}/records/bulk", {"items": items_})
        say("25a-post-lenient", (st, str(body)[:100]))
        # a duplicate of an own key (spoof) answered BEFORE the real record
        st, body = rest.call("POST", f"/api/v1/datasets/{ds['id']}/records/bulk",
                             {"items": [{"fields": f, "metadata": {"value_id": str(o[5][0]),
                                                                   "batch": str(o[5][1])}}]})
        say("25b-post-duplicate-key", (st, str(body)[:100]))
        # float inf in metadata
        st, body = rest.call("POST", f"/api/v1/datasets/{ds['id']}/records/bulk",
                             {"items": [{"fields": f, "metadata": {"value_id": float("inf"),
                                                                   "batch": 1}}]})
        say("25c-post-inf", (st, str(body)[:140]))
        rev = rest.new_user()
        recs = rest.records(ds["id"])
        say("25d-stray-metadata", [r["metadata"] for r in recs
                                   if r["fields"]["value"] == "stray"][:7])
        spoof = [r for r in recs if r["fields"]["value"] == "stray"]
        for r in spoof:
            rest.submit(rev, r["id"], {"verdict": "wrong_entity"}, "submitted")
        rev2 = rest.new_user()
        for r in recs:
            if r["fields"]["value"] != "stray":
                rest.submit(rev2, r["id"], {"verdict": "correct"}, "submitted")
        r = run_std(["audit", "pull"], w.env)
        say("25e-pull", (r.returncode, tail(r)[-240:]))
        say("25f-counts", counts(w))
        say("25g-verdicts-reviewers",
            sorted((x["value_id"], x["verdict"], x["reviewer"][:5]) for x in items(w)))


# ------------------------------------------------------------------ 26 a type with a missing dataset


@pytest.mark.review
def test_rt14b_26_missing_dataset_of_another_type_blocks_pull(
    request: pytest.FixtureRequest, refdb: PgServer, src_pg: PgServer, work_db: WorkDb,
    tmp_path: Path,
) -> None:
    svc, rest = argilla_stack(request)
    with audit_world(refdb, src_pg, work_db, tmp_path, svc, resolved=6, audit_rate=1.0,
                     offset_ids=True) as w:
        w.run_ok()
        draw(w)
        ids = [r["value_id"] for r in items(w)]
        submit_verdicts(rest, {v: "correct" for v in ids})
        with w.work() as work:  # an item of another type whose dataset does not exist (deleted)
            work.execute("UPDATE work.audit_item SET entity_type = 'aaa_ghost' WHERE audit_id = "
                         "(SELECT min(audit_id) FROM work.audit_item)")
        r = run_std(["audit", "pull"], w.env)
        say("26a-pull-ghost-sorts-first", (r.returncode, tail(r)[-300:]))
        say("26b-verdicts-of-skill", counts(w))
        with w.work() as work:
            work.execute("UPDATE work.audit_item SET entity_type = 'skill' WHERE entity_type = "
                         "'aaa_ghost'")
            work.execute("UPDATE work.audit_item SET entity_type = 'zzz_ghost' WHERE audit_id = "
                         "(SELECT min(audit_id) FROM work.audit_item)")
        r = run_std(["audit", "pull"], w.env)
        say("26c-pull-ghost-sorts-last", (r.returncode, tail(r)[-300:]))
        say("26d-verdicts-of-skill", counts(w))
        say("26e-locks-left", advisory_locks(w))


# ------------------------------------------------------------------ 27 grants as std_app


@pytest.mark.review
def test_rt14b_27_app_role_grants(
    request: pytest.FixtureRequest, refdb: PgServer, src_pg: PgServer, work_db: WorkDb,
    tmp_path: Path,
) -> None:
    svc, rest = argilla_stack(request)
    with audit_world(refdb, src_pg, work_db, tmp_path, svc, resolved=6, audit_rate=1.0,
                     offset_ids=True) as w:
        w.run_ok()
        draw(w)
        with psycopg.connect(work_db.app_url(), autocommit=True) as app:
            for tag, sql in (
                ("27a-update-verdict", "UPDATE work.audit_item SET verdict='correct', "
                 "reviewer='forged' WHERE audit_id = (SELECT min(audit_id) FROM work.audit_item)"),
                ("27b-delete-item", "DELETE FROM work.audit_item"),
                ("27c-update-decision-event", "UPDATE work.decision_event SET actor='x' "
                 "WHERE action='audit.sample'"),
                ("27d-delete-event", "DELETE FROM work.decision_event WHERE action='audit.sample'"),
            ):
                try:
                    n = app.execute(sql).rowcount
                    say(tag, f"allowed, {n} row(s)")
                except psycopg.Error as e:
                    say(tag, f"refused: {str(e).splitlines()[0][:100]}")
        say("27e-item-after", [(x["verdict"], x["reviewer"], x["verdict_event"]) for x in items(w)][:2])
        say("27f-report", report(w).replace("\n", " | ")[:200])


# ------------------------------------------------------------------ 28 round-2 repeats of round 1


@pytest.mark.review
def test_rt14b_28_three_pulls_at_once(
    request: pytest.FixtureRequest, refdb: PgServer, src_pg: PgServer, work_db: WorkDb,
    tmp_path: Path,
) -> None:
    svc, rest = argilla_stack(request)
    with audit_world(refdb, src_pg, work_db, tmp_path, svc, resolved=300, audit_rate=1.0,
                     offset_ids=True) as w:
        w.run_ok()
        draw(w)
        ids = [r["value_id"] for r in items(w)]
        submit_verdicts(rest, {v: ("wrong_entity" if i < 30 else "correct") for i, v in enumerate(ids)})
        before = len(policy(w))
        res = two([lambda: run_std(["audit", "pull"], w.env)] * 3)
        for i, r in enumerate(res):
            say(f"28a-pull-{i}", (getattr(r, "returncode", r), tail(r)[-140:]))
        say("28b-counts", counts(w))
        say("28c-pause-events-versions", (len(events(w, "audit.pause")), len(policy(w)) - before))
        r = run_std(["audit", "pull"], w.env)
        say("28d-pull-again", (r.returncode, tail(r)[-100:], counts(w)))


@pytest.mark.review
def test_rt14b_29_three_draws_at_once(
    request: pytest.FixtureRequest, refdb: PgServer, src_pg: PgServer, work_db: WorkDb,
    tmp_path: Path,
) -> None:
    svc, rest = argilla_stack(request)
    with audit_world(refdb, src_pg, work_db, tmp_path, svc, resolved=1000, audit_rate=0.001,
                     offset_ids=True) as w:
        w.run_ok()
        draw(w)
        set_audit_rate(w, 0.003)
        res = two([lambda: run_std(["audit", "draw", "--type", TYPE], w.env)] * 3)
        for i, r in enumerate(res):
            say(f"29a-draw-{i}", (getattr(r, "returncode", r), tail(r)[-140:]))
        say("29b-items-vs-allowed", (len(items(w)), math.ceil(0.003 * 1000),
                                     len(events(w, "audit.sample")), len(dataset_records(rest))))
