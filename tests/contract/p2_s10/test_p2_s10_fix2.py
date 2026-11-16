"""P2-S10 fix round 2 (evidence/P2-S10/REDTEAM.md, round 2): tests X06 and X07.

Extra tests (not in the plan's table), continuing the numbering of test_p2_s10_fix1.py.

- X06 (F7): `audit/pause.py` says "a column added later is carried over (the table is the single
  list of columns)" (its own comment) and 30-phase-2.md P2-S10 "The audit pause and resume change
  only `tier0_paused`". A column added by `ALTER TABLE work.match_policy_version ADD COLUMN` alone
  is not in the frozen view `work.match_policy` (stdwork/0012 header), so its value must still be
  carried over by the pause and by the resume.
- X07 (F10): the family rule (D26, #62, 30-phase-2.md P2-S06 "Family rule") is about families, not
  spellings: `Gemma` and `gemma ` are the family `gemma`, refused with the message of X02.

Real `audit/pause.py`, the real commands and the work DB of the fixture; nothing is mocked. Only
`refdb` and `work_db` are used (the small ones).
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import psycopg
import pytest
from p2_s10_world import (
    ACTOR,
    MODELS,
    TYPE,
    approve_args,
    make_env,
    owner_run,
    policy_rows,
    register_args,
    register_models,
    write_report,
)
from support.containers import PgServer, WorkDb
from test_p2_s10_fix1 import _report  # the report helper of round 1


def _ex(conn: psycopg.Connection[Any], version: int) -> Any:
    row = conn.execute(
        "SELECT ex FROM work.match_policy_version WHERE entity_type = %s AND version = %s",
        [TYPE, version],
    ).fetchone()
    assert row is not None, f"{TYPE} has no version {version}"
    return row[0]


def test_P2_S10_X06_a_column_added_by_alter_table_alone_is_carried_over_by_pause_and_resume(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    from standard.audit import pause as audit_pause  # the real code of P1-S14

    env = make_env(tmp_path, refdb, work_db)
    register_models(env)
    code, printed = owner_run(env, approve_args(write_report(tmp_path / "report")))
    assert code == 0, f"`std policy approve` exited {code}:\n{printed[-2000:]}"
    with psycopg.connect(work_db.admin_url(), autocommit=True) as conn:
        # A later migration that only adds a column to the table (the view is not recreated); the
        # column has a DEFAULT, so a NULL in a copy is a loss and not the default.
        conn.execute("ALTER TABLE work.match_policy_version ADD COLUMN ex text DEFAULT 'dflt'")
        # The current version gets its own value for it: the approved version 2, as version 3.
        conn.execute(
            "INSERT INTO work.match_policy_version SELECT (jsonb_populate_record("
            "NULL::work.match_policy_version, "
            "to_jsonb(t) || jsonb_build_object('version', 3, 'ex', 'custom'))).* "
            "FROM work.match_policy_version t WHERE entity_type = %s AND version = 2",
            [TYPE],
        )
        assert _ex(conn, 3) == "custom", "the test's own start state lacks the value"

    here = os.getcwd()
    os.chdir(tmp_path)  # `pause` writes audit-reports/ into the working directory
    try:
        with psycopg.connect(work_db.admin_url()) as conn:
            audit_pause.pause(conn, TYPE, {"n": 100, "x": 9, "lower": 0.05, "upper": 0.2,
                                           "target": 0.01})  # fmt: skip
    finally:
        os.chdir(here)
    with psycopg.connect(work_db.admin_url(), autocommit=True) as conn:
        assert _ex(conn, 4) == "custom", (
            f"std audit pause lost `ex`: {_ex(conn, 4)!r}, not 'custom'"
        )

    code, printed = owner_run(
        env, ["audit", "resume", "--type", TYPE, "--actor", ACTOR, "--actor-type", "human"]
    )
    assert code == 0, f"`std audit resume` exited {code}:\n{printed[-2000:]}"
    with psycopg.connect(work_db.admin_url(), autocommit=True) as conn:
        assert _ex(conn, 5) == "custom", f"std audit resume lost `ex`: {_ex(conn, 5)!r}"


@pytest.mark.parametrize(
    "family",
    [
        pytest.param("Gemma", id="other_case"),
        pytest.param("GEMMA", id="upper_case"),
        pytest.param("gemma ", id="trailing_space"),
        pytest.param(" gemma", id="leading_space"),
    ],
)
def test_P2_S10_X07_the_family_rule_ignores_case_and_surrounding_whitespace(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path, family: str
) -> None:
    env = make_env(tmp_path, refdb, work_db)
    register_models(env)
    assert MODELS["tier2"][2] == "gemma"  # the family of tier 2 in the test's own setup
    code, printed = owner_run(env, register_args("g-other", "llm", family))
    assert code == 0, f"`std model register` exited {code}:\n{printed[-2000:]}"
    report = _report(tmp_path / "report", lambda r: r.update({"tier3_model": "g-other"}))
    before = policy_rows(work_db)
    code, printed = owner_run(env, approve_args(report))
    tail = printed[-2000:]
    assert code not in (0, 3), f"family {family!r} was taken for another family than gemma:\n{tail}"
    assert "tier 3 must use a different model family than tier 2 (D26)" in printed, tail
    assert policy_rows(work_db) == before, "a refused approval changed match_policy_version"
