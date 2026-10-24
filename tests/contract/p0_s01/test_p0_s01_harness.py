"""P0-S01 contract tests T09 and T11: the mutation spike and the proof command (03 §6, §11)."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
import tomllib
from pathlib import Path

import pytest
from support.containers import PgServer
from support.evidence import REPO


def tail(text: str, n: int = 40) -> str:
    return "\n".join(text.splitlines()[-n:])


# A scratch repository for `mutation_gate.py --step P9-S99` (#147): one module, an M test that
# reaches it (T01), an M test that does not (T02), a unit test that borrows T02's name and reaches
# the module (RT-OWN-26), and a stale mutants/ from an earlier run holding the copy of a deleted
# unit test (RT-OWN-29).
GATE_REPO_FILES = {
    "src/standard/__init__.py": "",
    "src/standard/m.py": "def add(a, b):\n    return a + b\n",
    "tests/contract/p9_s99/MUTATE.txt": (
        "module src/standard/m.py\ntest P9-S99-T01\ntest P9-S99-T02\n"
    ),
    "tests/contract/p9_s99/test_p9_s99.py": (
        "from standard.m import add\n\n\n"
        "def test_P9_S99_T01_add():\n    assert add(2, 3) == 5\n\n\n"
        "def test_P9_S99_T02_constant():\n    assert sorted([2, 1]) == [1, 2]\n"
    ),
    "tests/unit/test_shadow.py": (
        "from standard.m import add\n\n\ndef test_P9_S99_T02_shadow():\n    assert add(1, 1) == 2\n"
    ),
    "mutants/tests/unit/test_deleted.py": "def test_deleted():\n    assert 1 + 1 == 2\n",
}


def gate_repo(path: Path, process_isolation: str) -> Path:
    for rel, content in GATE_REPO_FILES.items():
        (path / rel).parent.mkdir(parents=True, exist_ok=True)
        (path / rel).write_text(content, encoding="utf-8")
    (path / "scripts").mkdir()
    shutil.copy(REPO / "scripts" / "mutation_gate.py", path / "scripts" / "mutation_gate.py")
    (path / "pyproject.toml").write_text(
        "[tool.mutmut]\n"
        'source_paths = ["src/standard"]\n'
        "pytest_add_cli_args_test_selection = [\n"
        '  "tests/contract/p9_s99/test_p9_s99.py::test_P9_S99_T01_add",\n'
        '  "tests/contract/p9_s99/test_p9_s99.py::test_P9_S99_T02_constant",\n'
        '  "tests/unit",\n'
        "]\n"
        'pytest_add_cli_args = ["-p", "no:cacheprovider"]\n'
        f'process_isolation = "{process_isolation}"\n',
        encoding="utf-8",
    )
    return path


def test_P0_S01_T09_mutation_probe_kills_every_mutant_without_hang(
    src_pg: PgServer, request: pytest.FixtureRequest, tmp_path: Path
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

    # #148: the probe test reports what its own pytest run loaded (tests/support/
    # mutation_probe_check.py); the gate gets no PYTEST_* variable from this run.
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTEST_", "MUTANT_"))}
    plugin_report = tmp_path / "probe_plugins.json"
    r = subprocess.run(
        [sys.executable, str(REPO / "scripts" / "mutation_gate.py"), "--probe"],
        cwd=REPO,
        env={**env, "STD_PROBE_PLUGIN_REPORT": str(plugin_report)},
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

    # #148, 03 §11: no plugin autoload, and the registered pytest11 plugins are exactly the
    # dev-group plugins of 02 §1.1 (distribution names compared in PEP 503 normal form).
    assert plugin_report.is_file(), "the probe test wrote no plugin report"
    loaded = json.loads(plugin_report.read_text(encoding="utf-8"))
    dev_plugins = {"pytest-xdist", "pytest-timeout", "hypothesis"}
    registered = {
        re.sub(r"[-_.]+", "-", e["dist"]).lower() for e in loaded["entry_points"] if e["registered"]
    }
    assert loaded["autoload_disabled"] == "1", loaded
    assert registered - dev_plugins == set(), loaded
    assert registered == dev_plugins, loaded

    # #147: a --step run clears earlier results in mutants/ first (RT-OWN-29), and its reach
    # check counts only the step's own contract tests, not a unit test that borrows a contract
    # test's name (RT-OWN-26).
    repo = gate_repo(tmp_path / "gate", recorded["process_isolation"])
    gate = subprocess.run(
        [sys.executable, str(repo / "scripts" / "mutation_gate.py"), "--step", "P9-S99"],
        cwd=repo,
        env=env,
        capture_output=True,
        text=True,
        timeout=3600,
        check=False,
    )
    report = json.loads((repo / "evidence" / "P9-S99" / "mutation.json").read_text("utf-8"))

    assert (repo / "mutants" / "mutmut-stats.json").is_file(), tail(gate.stdout + gate.stderr)
    assert not (repo / "mutants" / "tests" / "unit" / "test_deleted.py").exists(), (
        "mutation_gate.py --step kept an earlier run's copy of a deleted test in mutants/"
    )
    assert report["unreached_tests"] == ["P9-S99-T02"], tail(gate.stdout)
    assert gate.returncode == 1, tail(gate.stdout + gate.stderr)
    assert "P9-S99-T02: reaches no function of src/standard/m.py" in gate.stdout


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
