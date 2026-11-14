"""S14-RT1, S14-RT3 and S13-RT2 regressions (evidence/P1-S14/REDTEAM.md and
evidence/P1-S13/REDTEAM.md):
two `std audit pull` at once wrote two `audit.result` events per item (300 orphans), two `std audit
draw` at once drew more than the audit rate allows, and two first draws raced to create the Argilla
dataset (one got an HTTP 500). Runs of one type are serialised: the second either runs after the
first or refuses with "another ... is running"; the tables stay consistent either way."""

from __future__ import annotations

import math
import re
import threading
from pathlib import Path
from subprocess import CompletedProcess

import pytest
from p1_s06_world import out
from p1_s14_world import (
    TYPE,
    argilla_stack,
    audit_world,
    draw,
    events,
    items,
    set_audit_rate,
    submit_verdicts,
)
from support.cli import run_std
from support.containers import PgServer, WorkDb


def two_at_once(args: list[str], env: dict[str, str]) -> list[CompletedProcess[str]]:
    results: list[CompletedProcess[str]] = []
    lock = threading.Lock()

    def go() -> None:
        r = run_std(args, env)
        with lock:
            results.append(r)

    threads = [threading.Thread(target=go) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return results


def check_serialised(results: list[CompletedProcess[str]]) -> None:
    for r in results:
        text = out(r)
        assert "Traceback" not in text and not re.search(r"\b500\b", text), text[-600:]
        assert r.returncode == 0 or "another" in text, f"exit {r.returncode}: {text[-600:]}"


@pytest.mark.review
def test_RT1_two_pulls_at_once_write_one_result_per_item(
    request: pytest.FixtureRequest, refdb: PgServer, src_pg: PgServer, work_db: WorkDb,
    tmp_path: Path,
) -> None:  # fmt: skip
    svc, rest = argilla_stack(request)
    with audit_world(refdb, src_pg, work_db, tmp_path, svc, resolved=300, audit_rate=1.0,
                     offset_ids=True) as w:  # fmt: skip
        w.run_ok()
        draw(w)
        ids = [r["value_id"] for r in items(w)]
        assert len(ids) == 300
        submit_verdicts(rest, {v: "correct" for v in ids})

        check_serialised(two_at_once(["audit", "pull"], w.env))

        rows = items(w)
        results = events(w, "audit.result")
        assert all(r["verdict"] == "correct" for r in rows)
        assert len(results) == 300, f"{len(results)} audit.result events for 300 items"
        assert sorted(r["verdict_event"] for r in rows) == [e["event_id"] for e in results]


@pytest.mark.review
def test_RT3_two_draws_at_once_stay_within_the_audit_rate(
    request: pytest.FixtureRequest, refdb: PgServer, src_pg: PgServer, work_db: WorkDb,
    tmp_path: Path,
) -> None:  # fmt: skip
    svc, _ = argilla_stack(request)
    with audit_world(refdb, src_pg, work_db, tmp_path, svc, resolved=1000, audit_rate=0.001,
                     offset_ids=True) as w:  # fmt: skip
        w.run_ok()
        draw(w)
        assert len(items(w)) == 1
        set_audit_rate(w, 0.003)  # 3 items in all: each of two draws alone would add 2

        check_serialised(two_at_once(["audit", "draw", "--type", TYPE], w.env))

        assert len(items(w)) == math.ceil(0.003 * 1000), f"{len(items(w))} items"
        assert len(events(w, "audit.sample")) == 2


@pytest.mark.review
def test_RT2_two_first_draws_create_the_dataset_once(
    request: pytest.FixtureRequest, refdb: PgServer, src_pg: PgServer, work_db: WorkDb,
    tmp_path: Path,
) -> None:  # fmt: skip
    """S13-RT2: no dataset yet. (The race is timing dependent: before the fix one of the draws
    often ended with the HTTP 500 of Argilla.)"""
    svc, _ = argilla_stack(request)
    with audit_world(refdb, src_pg, work_db, tmp_path, svc, resolved=2000, audit_rate=0.001,
                     offset_ids=True) as w:  # fmt: skip
        w.run_ok()

        check_serialised(two_at_once(["audit", "draw", "--type", TYPE], w.env))

        assert len(items(w)) == 2
