"""Round 2 follow-up of probe 22 (the pull finished before the kill) and of probe 21 (a `pull` with
no items takes no lock). Deterministic stalls instead of timing:
- pull: another session holds `FOR UPDATE` on one audit_item row, so the pull blocks on its UPDATE
  after it has written events for earlier items; the pull is killed (SIGKILL), then run again.
- draw: another session holds ACCESS EXCLUSIVE on ref.entity_name, so the draw blocks after it has
  inserted its event and items (before the push); the draw is killed, then run again.
- pull while the lock is held and items exist.
Copied by hand to tests/contract/p1_s14/test_zz_rt3_s14.py on the server, run, removed again."""

from __future__ import annotations

import os
import signal
import subprocess
import time
from pathlib import Path
from typing import Any

import psycopg
import pytest
from p1_s06_world import out
from p1_s14_world import TYPE, argilla_stack, audit_world, dataset_records, draw, events, items, submit_verdicts
from support.cli import REPO, child_env, run_std
from support.containers import PgServer, WorkDb
from test_zz_rt2_s14 import advisory_locks, counts, holder, say, tail


def popen_std(w: Any, *args: str) -> subprocess.Popen[str]:
    cmd = ["uv", "run", "--frozen", "--project", str(REPO), "std", *args]
    return subprocess.Popen(cmd, cwd=w.env.parent, env=child_env(), stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True, start_new_session=True)


def wait_blocked(w: Any, timeout: float = 120) -> int:
    t0 = time.time()
    while time.time() - t0 < timeout:
        n = w.scalar("SELECT count(*) AS n FROM pg_locks WHERE NOT granted")
        if n:
            return n
        time.sleep(0.1)
    return 0


@pytest.mark.review
def test_rt14c_30_pull_killed_while_blocked_mid_type(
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
        target = items(w)[150]["audit_id"]
        blocker = psycopg.connect(work_db.admin_url())  # a transaction that holds row 150
        blocker.execute("SELECT audit_id FROM work.audit_item WHERE audit_id = %s FOR UPDATE", [target])
        p = popen_std(w, "audit", "pull")
        blocked = wait_blocked(w)
        time.sleep(1.5)
        say("30a-pull-blocked-on-row", {"ungranted_locks": blocked, "still_running": p.poll() is None})
        # a second pull and a draw while the first holds the lock
        r2 = run_std(["audit", "pull"], w.env)
        say("30b-second-pull-while-first-runs", (r2.returncode, tail(r2)[-140:]))
        r3 = run_std(["audit", "draw", "--type", TYPE], w.env)
        say("30c-draw-while-pull-runs", (r3.returncode, tail(r3)[-140:]))
        os.killpg(p.pid, signal.SIGKILL)
        p.wait()
        blocker.rollback()
        blocker.close()
        time.sleep(1.5)
        say("30d-after-kill", {"counts(items,verdicts,events,orphans)": counts(w), "locks": advisory_locks(w),
                              "pause_events": len(events(w, "audit.pause"))})
        r = run_std(["audit", "pull"], w.env)
        say("30e-pull-after-crash", (r.returncode, tail(r)[-160:]))
        say("30f-counts", counts(w))
        r = run_std(["audit", "pull"], w.env)
        say("30g-again", (r.returncode, tail(r)[-80:], counts(w), len(events(w, "audit.pause"))))


@pytest.mark.review
def test_rt14c_31_draw_killed_before_push(
    request: pytest.FixtureRequest, refdb: PgServer, src_pg: PgServer, work_db: WorkDb,
    tmp_path: Path,
) -> None:
    svc, rest = argilla_stack(request)
    with audit_world(refdb, src_pg, work_db, tmp_path, svc, resolved=30, audit_rate=1.0,
                     offset_ids=True) as w:
        w.run_ok()
        blocker = psycopg.connect(refdb.admin_url("stdref"))
        blocker.execute("LOCK TABLE ref.entity_name IN ACCESS EXCLUSIVE MODE")
        p = popen_std(w, "audit", "draw", "--type", TYPE)
        blocked = wait_blocked(w)
        time.sleep(1.0)
        say("31a-draw-blocked-on-ref", {"ungranted": blocked, "running": p.poll() is None,
                                        "locks": advisory_locks(w)})
        os.killpg(p.pid, signal.SIGKILL)
        p.wait()
        blocker.rollback()
        blocker.close()
        time.sleep(1.5)
        say("31b-after-kill", {"items": len(items(w)), "sample_events": len(events(w, "audit.sample")),
                              "argilla_records": len(dataset_records(rest)), "locks": advisory_locks(w)})
        r = run_std(["audit", "draw", "--type", TYPE], w.env)
        say("31c-draw-after-crash", (r.returncode, len(items(w)), len(events(w, "audit.sample")),
                                     len(dataset_records(rest))))


@pytest.mark.review
def test_rt14c_32_pull_refused_while_lock_held(
    request: pytest.FixtureRequest, refdb: PgServer, src_pg: PgServer, work_db: WorkDb,
    tmp_path: Path,
) -> None:
    svc, rest = argilla_stack(request)
    with audit_world(refdb, src_pg, work_db, tmp_path, svc, resolved=10, audit_rate=1.0,
                     offset_ids=True) as w:
        w.run_ok()
        draw(w)
        submit_verdicts(rest, {r["value_id"]: "correct" for r in items(w)})
        h = holder(work_db, TYPE)
        r = run_std(["audit", "pull"], w.env)
        say("32a-pull-while-held", (r.returncode, tail(r)[-170:], counts(w)))
        os.killpg(h.pid, signal.SIGKILL)
        h.wait()
        time.sleep(1.0)
        r = run_std(["audit", "pull"], w.env)
        say("32b-pull-after-holder-died", (r.returncode, tail(r)[-80:], counts(w)))
