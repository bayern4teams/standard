"""P0-S01 contract tests T09 and T11: the mutation spike and the proof command (03 §6, §11)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import tomllib

from support.evidence import REPO


def tail(text: str, n: int = 40) -> str:
    return "\n".join(text.splitlines()[-n:])


def test_P0_S01_T09_mutation_probe_kills_every_mutant_without_hang() -> None:
    r = subprocess.run(
        [sys.executable, str(REPO / "scripts" / "mutation_gate.py"), "--probe"],
        cwd=REPO,
        capture_output=True,
        text=True,
        timeout=3 * 3600,
        check=False,
    )

    assert r.returncode == 0, tail(r.stdout + r.stderr)
    summary = json.loads(r.stdout.strip().splitlines()[-1])
    assert summary["hang"] is False
    assert summary["total"] > 0, "mutmut produced no mutants of add(a, b)"
    assert summary["killed"] == summary["total"], summary["statuses"]
    recorded = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))["tool"][
        "mutmut"
    ]
    assert recorded["process_isolation"] == summary["process_isolation"]


def test_P0_S01_T11_verify_no_gpu_writes_evidence() -> None:
    started = time.time()
    # STD_VERIFY_INNER makes the nested verify.sh deselect this test (no endless recursion).
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTEST_")}
    env["STD_VERIFY_INNER"] = "1"
    r = subprocess.run(
        ["bash", str(REPO / "scripts" / "verify.sh"), "--no-gpu"],
        cwd=REPO,
        env=env,
        capture_output=True,
        text=True,
        timeout=6 * 3600,
        check=False,
    )

    assert r.returncode == 0, tail(r.stdout + r.stderr)
    path = REPO / "evidence" / "full" / "verify.json"
    assert path.stat().st_mtime >= started, "evidence/full/verify.json was not written by this run"
    verify = json.loads(path.read_text(encoding="utf-8"))
    assert verify["status"] == "passed"
    assert verify["no_gpu"] is True
    assert verify["totals"]["skipped"] == 0
    assert all(s["skipped"] == 0 for s in verify["suites"].values() if s is not None)
