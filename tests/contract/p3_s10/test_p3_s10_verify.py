"""P3-S10 contract test T04: a full `scripts/verify.sh --acceptance` run passes with 0 skipped
(40-phase-3.md P3-S10; 03 §10, §11).

Marker full_verify: only verify.sh's last stage runs it, with STD_VERIFY_NESTED=1; the run below
sets that too, so the nested run skips the stage and does not recurse (#139). The lead runs this
test; an agent does not, and never against the owner's databases (owner rule, SERVER MODE).

Owner gate G-SRC, as P0-S17 T04: acceptance needs at least one `SRC_<NAME>_*` block in the
repository's `.env` (03 §10, 90-owner-actions.md §3). Until the owner adds it, the test fails with
the gate message (this test is deselected in the cloud by its marker). The run also cannot pass
while the embedder, the reranker and the decision model are not available (owner 2026-11-15:
embedding/reranker/decision model not available for now; review date 2026-11-30), because the
pytest stage runs every gpu test and a gpu test fails, never skips.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import time

import pytest
from support.cli import REPO
from support.containers import repo_env

SRC_KEY = re.compile(r"^SRC_[A-Za-z0-9_]+_(KIND|HOST|PORT|DATABASE|USER|PASSWORD|SECURE)$", re.I)


@pytest.mark.full_verify
def test_P3_S10_T04_full_verify_acceptance_passes_with_zero_skipped() -> None:
    if not any(SRC_KEY.match(key) for key in repo_env()):
        pytest.fail(
            "G-SRC: no SRC_<NAME>_* block in the repository's .env. Fix: the owner adds one "
            "block per input database, with a read-only user (90-owner-actions.md §3), then "
            "reruns verify.sh",
            pytrace=False,
        )
    started = time.time()
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTEST_")}
    env["STD_VERIFY_NESTED"] = "1"
    r = subprocess.run(
        ["bash", str(REPO / "scripts" / "verify.sh"), "--acceptance"],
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
    assert verify["stages"]["accept"] == "pass"
    acceptance = verify["suites"]["acceptance"]
    assert acceptance is not None and acceptance["tests"] >= 1, "the acceptance suite ran no test"
    assert verify["totals"]["skipped"] == 0
    assert all(s["skipped"] == 0 for s in verify["suites"].values() if s is not None)
