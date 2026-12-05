"""P1-S15 contract test T04: the full `scripts/verify.sh` passes with 0 skipped (20-phase-1.md
P1-S15 T04; 03 §11).

Marker full_verify: only verify.sh's last stage runs it, with STD_VERIFY_NESTED=1; the run below
sets that too, so the nested run skips the stage and does not recurse (#139). As in P0-S17 T03,
the nested run's pytest stage runs only the small fixed set of fast tests (owner 2026-11-07): the
whole suite is the outer run's stage 3. The lead runs this test; it is not run by an agent.
"""

from __future__ import annotations

import json
import os
import subprocess
import time

import pytest
from support.cli import REPO


@pytest.mark.full_verify
def test_P1_S15_T04_full_verify_passes_with_zero_skipped() -> None:
    started = time.time()
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTEST_")}
    env["STD_VERIFY_NESTED"] = "1"
    r = subprocess.run(
        ["bash", str(REPO / "scripts" / "verify.sh")],  # no flag: the full mode
        cwd=REPO,
        env=env,
        capture_output=True,
        text=True,
        timeout=6 * 3600,
        check=False,
    )
    assert r.returncode == 0, (r.stdout + r.stderr)[-3000:]
    path = REPO / "evidence" / "full" / "verify.json"
    assert path.stat().st_mtime >= started, "evidence/full/verify.json was not written by this run"
    verify = json.loads(path.read_text(encoding="utf-8"))
    assert verify["status"] == "passed"
    assert verify["mode"] == "full" and verify["no_gpu"] is False and verify["cloud"] is False
    assert verify["totals"]["skipped"] == 0
    assert all(s["skipped"] == 0 for s in verify["suites"].values() if s is not None)
