"""P2-S10 fix round 1 (evidence/P2-S10/REDTEAM.md, commit 362f9cd): tests X01 to X05.

Extra tests (not in the plan's table, as P2-S03 X01 to X08): rules of 30-phase-2.md P2-S10 and of
the documents it cites that the red team showed to be broken. Each test names its source. Findings
whose rule is written in no plan, design or decision-log text have no test here; they are listed
in evidence/P2-S10/TESTS_FAIL.md under "Needs owner decision".

- X01 (F1): "The audit pause and resume (P1-S14) change only `tier0_paused`" (30-phase-2.md P2-S10).
- X02 (F2): the family rule, D26 (design.md), #62 (decision-log.md), 30-phase-2.md P2-S06 "Family
  rule" with its message, and RT-RULE-03 (50-red-team-playbook.md §5: refused).
- X03 (F3): the new version must be "equal to `recommendation.json`" (P2-S10 T01), so a value the
  table column cannot hold as it is (`k int`, `enabled_tiers smallint[]`, 30-phase-2.md P2-S01 and
  20-phase-1.md P1-S01) is refused, and so is a tier number that is no tier of D25 (tiers 0 to 4).
  Every refusal says how to fix it (02-stack-and-layout.md §4, J11) and changes nothing.
- X04 (F4): a bad `--error-target` is a usage error: exit 2 as the neighbouring commands give for
  bad options (`cli.py::policy_command`, `model register`, argparse), one message, no traceback.
- X05 (F5): two approvals racing for the same next version: the loser says so and how to go on.

The tests use the real command under a pseudo-terminal, the real `audit/pause.py` and the work DB
of the fixture; nothing is mocked. Only `refdb` and `work_db` are used (the small ones).
"""

from __future__ import annotations

import copy
import json
import os
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import psycopg
import pytest
from p2_s10_world import (
    ACTOR,
    MODELS,
    RECOMMENDATION,
    SEED_POLICY_CHANGES,
    TYPE,
    approve_args,
    event_count,
    make_env,
    owner_run,
    policy_rows,
    register_args,
    register_models,
    sha256,
    write_report,
)
from support.containers import PgServer, WorkDb

TABLE = "match_policy_version"
# What a pause or a resume is meant to change: the version number, the flag, and its own event.
MEANT_TO_CHANGE = {"version", "tier0_paused", "event_id"}


def _world(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> Path:
    env = make_env(tmp_path, refdb, work_db)
    register_models(env)
    return env


def _register(env: Path, key: str, role: str, family: str) -> None:
    code, printed = owner_run(env, register_args(key, role, family))
    assert code == 0, f"`std model register {key}` exited {code}:\n{printed[-2000:]}"


def _report(folder: Path, change: Callable[[dict[str, Any]], None]) -> Path:
    """A report whose recommendation for TYPE is changed by `change`, with a run.json that matches
    its files: the report is intact, only the recommended values are unusual."""
    write_report(folder)
    rec = copy.deepcopy(RECOMMENDATION)
    change(rec[TYPE])
    (folder / "recommendation.json").write_text(json.dumps(rec, indent=2), encoding="utf-8")
    run = json.loads((folder / "run.json").read_text(encoding="utf-8"))
    run["sha256"] = {n: sha256(folder / n) for n in ("metrics.json", "recommendation.json")}
    (folder / "run.json").write_text(json.dumps(run), encoding="utf-8")
    return folder


def _nothing_changed(work_db: WorkDb, before: list[tuple[Any, ...]]) -> None:
    assert policy_rows(work_db) == before, "a refused approval changed match_policy_version"
    assert event_count(work_db, "benchmark.approve") == 0, "a refused approval wrote an event"
    assert event_count(work_db, "policy.change") == SEED_POLICY_CHANGES


# ------------------------------------------------------------------------------------------ X01


def _columns(conn: psycopg.Connection[Any]) -> list[str]:
    rows = conn.execute(
        "SELECT column_name FROM information_schema.columns "
        "WHERE table_schema = 'work' AND table_name = %s ORDER BY ordinal_position",
        [TABLE],
    ).fetchall()
    return [r[0] for r in rows]


def _row(conn: psycopg.Connection[Any], version: int) -> dict[str, Any]:
    found = conn.execute(
        "SELECT to_jsonb(t) FROM work.match_policy_version t "
        "WHERE entity_type = %s AND version = %s",
        [TYPE, version],
    ).fetchone()
    assert found is not None, f"{TYPE} has no version {version}"
    return dict(found[0])


def _same_but_meant_to_change(conn: psycopg.Connection[Any], old: int, new: int, what: str) -> None:
    columns = _columns(conn)
    assert {"embedder_model", "reranker_model", "tier3_band_low", "tier3_band_high",
            "calibration", "trgm_threshold"} <= set(columns), columns  # fmt: skip
    before, after = _row(conn, old), _row(conn, new)
    lost = {
        c: (before[c], after[c])
        for c in columns
        if c not in MEANT_TO_CHANGE and before[c] != after[c]
    }
    assert not lost, f"{what} changed columns other than tier0_paused (old, new): {lost}"


def test_P2_S10_X01_pause_and_resume_after_an_approval_change_only_tier0_paused(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    from standard.audit import pause as audit_pause  # the real code of P1-S14

    env = _world(refdb, work_db, tmp_path)
    code, printed = owner_run(env, approve_args(write_report(tmp_path / "report")))
    assert code == 0, f"`std policy approve` exited {code}:\n{printed[-2000:]}"
    with psycopg.connect(work_db.admin_url(), autocommit=True) as conn:
        # No command sets `trgm_threshold` yet; the test gives the approved version one, so that
        # a copy of it can be told from a NULL.
        conn.execute(
            "INSERT INTO work.match_policy_version SELECT "
            "(jsonb_populate_record(NULL::work.match_policy_version, "
            "to_jsonb(t) || jsonb_build_object('version', t.version + 1, "
            "'trgm_threshold', 0.42::float8))).* "
            "FROM work.match_policy_version t WHERE entity_type = %s AND version = 2",
            [TYPE],
        )
        start = _row(conn, 3)
    assert start["tier0_paused"] is False
    for column in ("embedder_model", "reranker_model", "tier3_band_low", "tier3_band_high",
                   "calibration", "trgm_threshold"):  # fmt: skip
        assert start[column] is not None, f"the test's own start state lacks {column}"

    here = os.getcwd()
    os.chdir(tmp_path)  # `pause` writes audit-reports/ into the working directory
    try:
        with psycopg.connect(work_db.admin_url()) as conn:
            audit_pause.pause(conn, TYPE, {"n": 100, "x": 9, "lower": 0.05, "upper": 0.2,
                                           "target": 0.01})  # fmt: skip
    finally:
        os.chdir(here)
    with psycopg.connect(work_db.admin_url(), autocommit=True) as conn:
        assert _row(conn, 4)["tier0_paused"] is True
        _same_but_meant_to_change(conn, 3, 4, "std audit pause")

    code, printed = owner_run(
        env, ["audit", "resume", "--type", TYPE, "--actor", ACTOR, "--actor-type", "human"]
    )
    assert code == 0, f"`std audit resume` exited {code}:\n{printed[-2000:]}"
    with psycopg.connect(work_db.admin_url(), autocommit=True) as conn:
        assert _row(conn, 5)["tier0_paused"] is False
        _same_but_meant_to_change(conn, 4, 5, "std audit resume")


# ------------------------------------------------------------------------------------------ X02


@pytest.mark.parametrize(
    "tier3",
    [
        pytest.param("gemma-3-12b", id="other_model_same_family"),
        pytest.param(MODELS["tier2"][0], id="same_model_for_both_tiers"),
    ],
)
def test_P2_S10_X02_tier_2_and_tier_3_of_one_family_are_refused(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path, tier3: str
) -> None:
    env = _world(refdb, work_db, tmp_path)
    assert MODELS["tier2"][2] == "gemma"  # the family of tier 2 in the test's own setup
    _register(env, "gemma-3-12b", "llm", "gemma")
    report = _report(tmp_path / "report", lambda r: r.update({"tier3_model": tier3}))
    before = policy_rows(work_db)
    code, printed = owner_run(env, approve_args(report))
    tail = printed[-2000:]
    assert code not in (0, 3), f"tier 2 and tier 3 of one family were approved:\n{tail}"
    assert "tier 3 must use a different model family than tier 2 (D26)" in printed, printed[-2000:]
    _nothing_changed(work_db, before)


# ------------------------------------------------------------------------------------------ X03


@pytest.mark.parametrize(
    ("change", "field"),
    [
        pytest.param({"k": 20.5}, "k", id="k_not_an_integer"),
        pytest.param({"k": "20"}, "k", id="k_a_string"),
        pytest.param({"enabled_tiers": [0, 1, 2, 9]}, "enabled_tiers", id="tier_9_is_no_tier"),
        pytest.param({"enabled_tiers": ["x"]}, "enabled_tiers", id="tier_not_a_number"),
    ],
)
def test_P2_S10_X03_a_recommendation_the_table_cannot_hold_as_written_is_refused(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path, change: dict[str, Any], field: str
) -> None:
    env = _world(refdb, work_db, tmp_path)
    report = _report(tmp_path / "report", lambda r: r.update(change))
    before = policy_rows(work_db)
    code, printed = owner_run(env, approve_args(report))
    assert code not in (0, 3), f"{change} was approved:\n{printed[-2000:]}"
    assert "Traceback" not in printed, printed[-2000:]
    assert field in printed, f"the message does not name `{field}`:\n{printed[-2000:]}"
    assert "Fix:" in printed, f"the message does not say how to fix it:\n{printed[-2000:]}"
    # `std db migrate` is the fix for a missing table, not for a bad value in the report.
    assert "std db migrate" not in printed, printed[-2000:]
    _nothing_changed(work_db, before)


# ------------------------------------------------------------------------------------------ X04


@pytest.mark.parametrize(
    "bad",
    [
        pytest.param("NaN", id="nan"),
        pytest.param("sNaN", id="snan"),
        pytest.param("abc", id="abc"),
        pytest.param("", id="empty"),
        pytest.param("0x1", id="hex"),
    ],
)
def test_P2_S10_X04_a_bad_error_target_is_a_usage_error_without_a_traceback(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path, bad: str
) -> None:
    env = _world(refdb, work_db, tmp_path)
    report = write_report(tmp_path / "report")
    before = policy_rows(work_db)
    code, printed = owner_run(env, approve_args(report, TYPE, "--error-target", bad))
    assert "Traceback" not in printed, f"a traceback instead of a message:\n{printed[-2000:]}"
    assert code == 2, f"exit {code}, expected 2 (a usage error):\n{printed[-2000:]}"
    assert "--error-target" in printed, printed[-2000:]
    assert "Fix:" in printed, f"the message does not say how to fix it:\n{printed[-2000:]}"
    _nothing_changed(work_db, before)


# ------------------------------------------------------------------------------------------ X05


def test_P2_S10_X05_the_loser_of_two_racing_approvals_is_told_to_read_the_version_and_retry(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    env = _world(refdb, work_db, tmp_path)
    reports = {
        name: _report(tmp_path / name, lambda r, k=k: r.update({"k": k}))
        for name, k in (("a", 21), ("b", 33))
    }
    before = policy_rows(work_db)
    results: dict[str, tuple[int, str]] = {}

    def run(name: str) -> None:
        results[name] = owner_run(env, approve_args(reports[name]))

    threads = [threading.Thread(target=run, args=(name,)) for name in reports]
    # An uncommitted version 2 held by the test: both commands read version 1, compute version 2,
    # and wait at the unique index for the holder. Rolled back, the first one gets version 2 and
    # the second finds it taken. (The row copies version 1 of TYPE, with the number 2.)
    with psycopg.connect(work_db.admin_url()) as holder:
        holder.execute(
            "INSERT INTO work.match_policy_version SELECT "
            "(jsonb_populate_record(NULL::work.match_policy_version, "
            "to_jsonb(t) || jsonb_build_object('version', 2))).* "
            "FROM work.match_policy_version t WHERE entity_type = %s AND version = 1",
            [TYPE],
        )
        for t in threads:
            t.start()
        deadline = time.monotonic() + 180
        while time.monotonic() < deadline:
            waiting = holder.execute(
                "SELECT count(*) FROM pg_locks WHERE NOT granted AND locktype = 'transactionid'"
            ).fetchone()
            if waiting and waiting[0] >= 2:
                break
            time.sleep(0.2)
        holder.rollback()
    for t in threads:
        t.join()

    assert sorted(results) == ["a", "b"], results
    succeeded = [n for n, (code, _) in results.items() if code == 0]
    after = policy_rows(work_db)
    assert [r[1] for r in after if r[0] == TYPE] == list(range(1, 2 + len(succeeded))), (
        "versions must follow each other without a gap or a duplicate"
    )
    assert event_count(work_db, "benchmark.approve") == len(succeeded)
    assert event_count(work_db, "policy.change") == SEED_POLICY_CHANGES + len(succeeded)
    assert len(after) == len(before) + len(succeeded)
    for name, (code, printed) in results.items():
        if code == 0:
            continue
        low = printed.lower()
        tail = printed[-2000:]
        assert "duplicate key" not in low, f"raw database text for the loser {name}:\n{tail}"
        assert "std db migrate" not in printed, f"the wrong fix for the loser {name}:\n{tail}"
        assert "another approval" in low, f"the loser {name} is not told why:\n{tail}"
        assert "retry" in low, f"the loser {name} is not told what to do:\n{tail}"
