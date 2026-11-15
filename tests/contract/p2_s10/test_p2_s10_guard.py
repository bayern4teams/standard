"""P2-S10 contract test T03: only two modules insert a policy version (30-phase-2.md P2-S10).

"No code path other than this command writes a `match_policy_version` with changed models, k or
band. The audit pause and resume change only `tier0_paused`." The guard greps the Python sources
under `src/` (the migrations' seed rows, version 1 of every type, are SQL files and not code paths
of the app; question to the lead) for `INSERT INTO work.match_policy_version` and expects exactly
`match/policy.py` (the approval) and `audit/pause.py` (pause and resume).
"""

from __future__ import annotations

import re

from support.cli import REPO

INSERT = re.compile(r"INSERT\s+INTO\s+work\.match_policy_version\b", re.IGNORECASE)
ALLOWED = {"match/policy.py", "audit/pause.py"}


def test_P2_S10_T03_only_policy_and_pause_insert_a_policy_version() -> None:
    root = REPO / "src" / "standard"
    found = {
        p.relative_to(root).as_posix()
        for p in root.rglob("*.py")
        if INSERT.search(p.read_text(encoding="utf-8"))
    }
    assert found == ALLOWED, (
        f"INSERT INTO work.match_policy_version is in {sorted(found)}, expected exactly "
        f"{sorted(ALLOWED)} (match/policy.py is the owner approval of P2-S10)"
    )
