"""P0-S01 contract tests T09 and T11: the mutation spike and the proof command (03 §6, §11)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import tomllib

import pytest
from support.containers import PgServer
from support.evidence import REPO


def tail(text: str, n: int = 40) -> str:
    return "\n".join(text.splitlines()[-n:])


def test_P0_S01_T09_mutation_probe_kills_every_mutant_without_hang(
    src_pg: PgServer, request: pytest.FixtureRequest
) -> None:
    from hypothesis import settings
    from testcontainers.core.labels import SESSION_ID

    # The reaper of this session (testcontainers names it after the session) publishes its port on
    # loopback only, like every fixture port (03 §3, RT-OWN-21); src_pg started it.
    ryuk = subprocess.run(
        ["docker", "inspect", "--format", "{{json .NetworkSettings.Ports}}"]
        + [f"testcontainers-ryuk-{SESSION_ID}"],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert ryuk.returncode == 0, ryuk.stderr
    ryuk_ips = {b["HostIp"] for bs in json.loads(ryuk.stdout).values() for b in bs or []}
    assert ryuk_ips == {"127.0.0.1"}, f"Ryuk binds {sorted(ryuk_ips)}"

    # Hypothesis profiles of 03 §7; `ci` is loaded unless --hypothesis-profile names another
    # (RT-ALL-02). The red team re-runs the gate with `deep`.
    ci, deep = settings.get_profile("ci"), settings.get_profile("deep")
    assert (ci.max_examples, ci.deadline, ci.print_blob) == (200, None, True)
    assert (deep.max_examples, deep.print_blob) == (5000, True)
    if request.config.getoption("hypothesis_profile") is None:
        assert (settings.default.max_examples, settings.default.print_blob) == (200, True)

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


@pytest.mark.full_verify
def test_P0_S01_T11_verify_no_gpu_writes_evidence() -> None:
    started = time.time()
    # Marker full_verify: only verify.sh's final stage runs this test, with STD_VERIFY_NESTED=1, so
    # the nested run below skips that stage (03 §11, #139).
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTEST_")}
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
