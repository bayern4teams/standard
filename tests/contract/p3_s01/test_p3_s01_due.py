"""P3-S01 contract tests T01 (M), X01 and X02: which sources are due, and the schema of the
check history (40-phase-3.md P3-S01 step 1; D23, #52).

T01 generates `work.release_check` histories with a seeded generator (the seed is printed by the
harness header, L6), runs `std release daily --dry-run --now <T>` and compares the sources it
lists as due with the test's own calculation from the plan's cadence table (L2). A source is due
when `now - last_check >= cadence`; `last_check` is the newest `checked_at` of the source,
whatever `changed` says and however many older rows there are. Each test has its own database
(`work_db`, requested in the test body, 03 §2).
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from pathlib import Path
from random import Random

import pytest
from p3_s01_world import (
    CASES,
    NOW,
    cadence_of,
    make_env,
    registry_codes,
    seed,
    work_conn,
)
from support.cli import run_std
from support.containers import PgServer, WorkDb

DUE_LINE = re.compile(r"^DUE: (\S+)\s*$", re.M)
ROUNDS = 5  # CASES has 4 or 5 entries per cadence; 5 rounds with a rotating offset cover all
ACTIONS = {
    "release.manual_needed",
    "ops.orphan_check",
    "ops.backup",
    "ops.backup_prune",
    "ops.restore_test",
}
COLUMNS = {"source", "checked_at", "remote_version", "changed", "event_id"}


def _dry_run(env: Path, now: datetime) -> set[str]:
    r = run_std(["release", "daily", "--dry-run", "--now", now.isoformat()], env)
    assert r.returncode == 0, (
        f"`std release daily --dry-run --now {now.isoformat()}` exited {r.returncode}:\n"
        f"{(r.stdout + r.stderr)[-2000:]}"
    )
    return set(DUE_LINE.findall(r.stdout))


def test_P3_S01_T01_due_sources_are_those_whose_cadence_has_passed(
    request: pytest.FixtureRequest, tmp_path: Path, rng: Random
) -> None:
    refdb: PgServer = request.getfixturevalue("refdb")
    work_db: WorkDb = request.getfixturevalue("work_db")
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    env = make_env(refdb, work_db, tmp_path / "env", data_dir)
    codes = registry_codes()
    offsets = {c: rng.randrange(5) for c in codes}
    with work_conn(work_db) as conn:
        for rnd in range(ROUNDS):
            conn.execute("DELETE FROM work.release_check")
            rows, expected = [], set()
            for code in codes:
                cadence = cadence_of(code)
                if cadence is None:  # not in the plan's table: checked just now, never due
                    rows.append((code, NOW, "-", False))
                    continue
                cases = CASES[cadence]
                age, due = cases[(offsets[code] + rnd) % len(cases)]
                last = NOW - age
                rows.append((code, last, f"v{rng.randrange(100)}", rng.random() < 0.5))
                # older rows, some with changed = true, must not change the answer
                for _ in range(rng.randrange(4)):
                    older = last - timedelta(hours=rng.randrange(1, 9000))
                    rows.append((code, older, f"v{rng.randrange(100)}", rng.random() < 0.5))
                if due:
                    expected.add(code)
            seed(conn, rows)
            before = conn.execute("SELECT count(*) FROM work.release_check").fetchone()[0]
            events_before = conn.execute("SELECT count(*) FROM work.decision_event").fetchone()[0]
            got = _dry_run(env, NOW)
            assert got == expected, (
                f"round {rnd}: due {sorted(got)}, expected {sorted(expected)}; "
                f"wrongly due {sorted(got - expected)}, missed {sorted(expected - got)}"
            )
            after = conn.execute("SELECT count(*) FROM work.release_check").fetchone()[0]
            assert after == before, "--dry-run wrote release_check rows"
            events_after = conn.execute("SELECT count(*) FROM work.decision_event").fetchone()[0]
            assert events_after == events_before, (
                f"--dry-run recorded {events_after - events_before} decision event(s)"
            )


def test_P3_S01_X02_a_source_never_checked_is_due(
    request: pytest.FixtureRequest, tmp_path: Path
) -> None:
    refdb: PgServer = request.getfixturevalue("refdb")
    work_db: WorkDb = request.getfixturevalue("work_db")
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    env = make_env(refdb, work_db, tmp_path / "env", data_dir)
    codes = registry_codes()
    with work_conn(work_db) as conn:
        # every source but ROR was checked a second ago; ROR has no row at all
        seed(conn, [(c, NOW, "-", False) for c in codes if c != "ror"])
        assert _dry_run(env, NOW + timedelta(seconds=1)) == {"ror"}
        conn.execute("DELETE FROM work.release_check")
        assert _dry_run(env, NOW) == set(codes), "with no history every source must be due"


def test_P3_S01_X01_release_check_table_and_phase3_action_types(
    request: pytest.FixtureRequest,
) -> None:
    work_db: WorkDb = request.getfixturevalue("work_db")
    with work_conn(work_db) as conn:
        cols = {
            r[0]: (r[1], r[2])
            for r in conn.execute(
                "SELECT column_name, data_type, is_nullable FROM information_schema.columns "
                "WHERE table_schema = 'work' AND table_name = 'release_check'"
            ).fetchall()
        }
        codes = {r[0] for r in conn.execute("SELECT code FROM work.action_type").fetchall()}
    assert set(cols) == COLUMNS, (
        f"work.release_check has columns {sorted(cols)}, plan: {sorted(COLUMNS)}"
    )
    assert cols["changed"][0] == "boolean", f"changed is {cols['changed'][0]}, plan: bool"
    assert cols["checked_at"][0] == "timestamp with time zone", cols["checked_at"]
    assert cols["event_id"][0] == "bigint", cols["event_id"]
    assert cols["event_id"][1] == "YES", "event_id must be NULL when no event was recorded"
    assert codes >= ACTIONS, f"work.action_type lacks {sorted(ACTIONS - codes)}"
