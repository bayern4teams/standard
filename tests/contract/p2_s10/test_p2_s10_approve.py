"""P2-S10 contract tests T01 and T02: `std policy approve` (30-phase-2.md P2-S10).

The command is owner-only (02 §4). It shows the recommendation for the type, needs the typed text
`approve policy <type> <report sha8>`, writes a new `match_policy_version` equal to
`recommendation.json` (`error_target` and `audit_rate` carried over unless `--error-target X`)
and records `benchmark.approve` (with the SHA-256 of `metrics.json` and `recommendation.json`)
and `policy.change`. A report whose files no longer match the SHA-256 in `run.json` is refused.
Expected values come from the report the test writes (`p2_s10_world.py`), never from the code.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from pathlib import Path

import pytest
from p2_s10_world import (
    OTHER_TYPE,
    OWNER_ONLY,
    RECOMMENDATION,
    REPORT_FILES,
    SEED_POLICY_CHANGES,
    TYPE,
    TYPE_EXACTLY,
    approve_args,
    event_count,
    event_payloads,
    make_env,
    owner_run,
    policy_rows,
    register_models,
    sha256,
    write_report,
)
from support.cli import run_std
from support.containers import PgServer, WorkDb

SHA8_TEXT = re.compile(rf"^approve policy {TYPE} [0-9a-f]{{8}}$")


def _shown(printed: str) -> str:
    found = TYPE_EXACTLY.findall(printed)
    assert found, f"the command never printed a `type exactly: ...` prompt:\n{printed[-2000:]}"
    return str(found[0])


def _world(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> tuple[Path, Path]:
    env = make_env(tmp_path, refdb, work_db)
    register_models(env)
    return env, write_report(tmp_path / "report")


def test_P2_S10_T01_without_a_tty_exit_3(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> None:
    env, report = _world(refdb, work_db, tmp_path)
    before = policy_rows(work_db)
    r = run_std(approve_args(report), env)  # run_std gives the child no terminal
    printed = (r.stdout or "") + (r.stderr or "")
    assert r.returncode == 3, f"exit {r.returncode}, expected 3:\n{printed[-2000:]}"
    assert OWNER_ONLY in printed, printed[-2000:]
    assert policy_rows(work_db) == before
    assert event_count(work_db, "benchmark.approve") == 0
    assert event_count(work_db, "policy.change") == SEED_POLICY_CHANGES


@pytest.mark.parametrize(
    "wrong",
    [
        pytest.param(lambda s: s.replace("approve", "yes"), id="other_verb"),
        pytest.param(lambda s: s[:-1] + ("0" if s[-1] != "0" else "1"), id="last_digit_changed"),
        pytest.param(lambda s: s + " ", id="trailing_space"),
        pytest.param(lambda s: "", id="empty"),
    ],
)
def test_P2_S10_T01_wrong_confirmation_changes_nothing(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path, wrong: Callable[[str], str]
) -> None:
    env, report = _world(refdb, work_db, tmp_path)
    before = policy_rows(work_db)
    _, printed = owner_run(env, approve_args(report), answer=wrong)
    # The command must get as far as the prompt: a missing command prints no `type exactly:`.
    assert SHA8_TEXT.match(_shown(printed)), f"unexpected confirmation text:\n{printed[-2000:]}"
    assert policy_rows(work_db) == before
    assert event_count(work_db, "benchmark.approve") == 0
    assert event_count(work_db, "policy.change") == SEED_POLICY_CHANGES


def test_P2_S10_T01_right_text_writes_the_recommended_version_and_both_events(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    env, report = _world(refdb, work_db, tmp_path)
    before = policy_rows(work_db)
    old = next(r for r in before if r[0] == TYPE and r[1] == 1)
    code, printed = owner_run(env, approve_args(report))
    assert code == 0, f"`std policy approve` exited {code}:\n{printed[-2000:]}"
    assert SHA8_TEXT.match(_shown(printed)), f"unexpected confirmation text:\n{printed[-2000:]}"
    # It shows the recommendation (here: the models it names).
    for key in (RECOMMENDATION[TYPE]["tier2_model"], RECOMMENDATION[TYPE]["tier3_model"]):
        assert key in printed, f"the recommendation is not shown (no {key!r}):\n{printed[-2000:]}"

    after = policy_rows(work_db)
    # Exactly one new row: the next version of TYPE. Every other row is as it was.
    assert [r for r in after if r not in before] == [r for r in after if r[0] == TYPE and r[1] == 2]
    assert len(after) == len(before) + 1
    new = next(r for r in after if r[0] == TYPE and r[1] == 2)
    rec = RECOMMENDATION[TYPE]
    got = {
        "k": new[4],
        "enabled_tiers": new[5],
        "tier2_model": new[6],
        "tier3_model": new[7],
        "embedder_model": new[8],
        "reranker_model": new[9],
        "tier3_band_low": new[10],
        "tier3_band_high": new[11],
        "calibration": new[12],
    }
    assert got == rec, f"the new version differs from recommendation.json:\n{got}\n{rec}"
    # error_target and audit_rate are unchanged (no --error-target).
    assert (new[2], new[3]) == (old[2], old[3])

    # Both events exist; benchmark.approve carries both SHA-256 values.
    assert event_count(work_db, "policy.change") == SEED_POLICY_CHANGES + 1
    approvals = event_payloads(work_db, "benchmark.approve")
    assert len(approvals) == 1, approvals
    for name in REPORT_FILES:
        assert sha256(report / name) in approvals[0], f"no SHA-256 of {name} in {approvals[0]}"


def test_P2_S10_T01_error_target_option_changes_only_the_error_target(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    env, report = _world(refdb, work_db, tmp_path)
    old = next(r for r in policy_rows(work_db) if r[0] == TYPE and r[1] == 1)
    code, printed = owner_run(env, approve_args(report, TYPE, "--error-target", "0.02"))
    assert code == 0, f"`std policy approve --error-target 0.02` exited {code}:\n{printed[-2000:]}"
    new = next(r for r in policy_rows(work_db) if r[0] == TYPE and r[1] == 2)
    assert float(new[2]) == 0.02
    assert new[3] == old[3], "audit_rate must stay as it was"
    assert new[4] == RECOMMENDATION[TYPE]["k"]
    # The other type keeps its policy: the option is per type (D5, #68).
    assert [r[1] for r in policy_rows(work_db) if r[0] == OTHER_TYPE] == [1]


@pytest.mark.parametrize("name", REPORT_FILES)
def test_P2_S10_T02_changed_report_file_is_refused(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path, name: str
) -> None:
    env, report = _world(refdb, work_db, tmp_path)
    recorded = json.loads((report / "run.json").read_text(encoding="utf-8"))["sha256"][name]
    path = report / name
    original = path.read_bytes()
    path.write_bytes(original + b"\n ")  # changed bytes
    assert sha256(path) != recorded  # the test's own premise: the file no longer matches run.json
    before = policy_rows(work_db)
    # The typed text is given if the command asks for it: even then the report must be refused.
    code, printed = owner_run(env, approve_args(report))
    assert code != 0, f"a report whose {name} changed was approved:\n{printed[-2000:]}"
    assert policy_rows(work_db) == before
    assert event_count(work_db, "benchmark.approve") == 0
    assert event_count(work_db, "policy.change") == SEED_POLICY_CHANGES
    # The refusal is about the mismatch, not about the command or the setup: with the original
    # bytes back, the same command approves.
    path.write_bytes(original)
    assert sha256(path) == recorded
    code, printed = owner_run(env, approve_args(report))
    assert code == 0, f"the intact report was refused (exit {code}):\n{printed[-2000:]}"
    assert [r[1] for r in policy_rows(work_db) if r[0] == TYPE] == [1, 2]
