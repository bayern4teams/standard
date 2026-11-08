"""P0-S01 contract tests T09, T11, T14 and T15: the mutation spike, the proof command (03 §6, §11)
and the fixtures' Docker address (#247)."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
import tomllib
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest
from support import gen
from support.containers import PgServer
from support.evidence import REPO


def tail(text: str, n: int = 40) -> str:
    return "\n".join(text.splitlines()[-n:])


def docker_ip() -> str:
    """The address fixtures publish ports on (#247, GUIDE §4): STD_TEST_DOCKER_IP, else 127.0.0.1.
    A secret (#201): messages never print it."""
    return os.environ.get("STD_TEST_DOCKER_IP") or "127.0.0.1"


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
    # loopback only, like every fixture port (03 §3, RT-OWN-21), or on STD_TEST_DOCKER_IP for a
    # remote Docker (#247); src_pg started it.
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
    assert ryuk_ips == {docker_ip()}, f"Ryuk binds {sorted(ryuk_ips - {docker_ip()})}, not only it"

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


# #167: MUTATE.txt files of four scratch steps. P9-S91 lists no module and no M test (like
# P0-S02); P9-S92 a module but no M test; P9-S93 an M test but no module; P9-S94 has none.
NO_MODULE_STEPS = {
    "P9-S91": "# Modules: none. The step creates only docker/ files.\n# Tests: none.\n",
    "P9-S92": "module src/standard/m.py\n",
    "P9-S93": "test P9-S93-T01\n",
    "P9-S94": None,
}


def test_P0_S01_T09_mutation_gate_step_without_modules(tmp_path: Path) -> None:
    isolation = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))["tool"][
        "mutmut"
    ]["process_isolation"]
    repo = tmp_path / "gate"
    files = {
        "src/standard/__init__.py": "",
        "src/standard/m.py": "def add(a, b):\n    return a + b\n",
        # kills every mutant of add(), so P9-S92 would pass on its kill rate alone
        "tests/unit/test_m.py": (
            "from standard.m import add\n\n\ndef test_add():\n    assert add(2, 3) == 5\n"
        ),
        "tests/contract/p9_s93/test_p9_s93.py": (
            "from standard.m import add\n\n\n"
            "def test_P9_S93_T01_add():\n    assert add(2, 3) == 5\n"
        ),
        **{
            f"tests/contract/p{s[1]}_s{s[4:]}/MUTATE.txt": text
            for s, text in NO_MODULE_STEPS.items()
            if text is not None
        },
    }
    for rel, content in files.items():
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_text(content, encoding="utf-8")
    (repo / "scripts").mkdir()
    shutil.copy(REPO / "scripts" / "mutation_gate.py", repo / "scripts" / "mutation_gate.py")
    (repo / "pyproject.toml").write_text(
        "[tool.mutmut]\n"
        'source_paths = ["src/standard"]\n'
        "pytest_add_cli_args_test_selection = [\n"
        '  "tests/contract/p9_s93/test_p9_s93.py::test_P9_S93_T01_add",\n'
        '  "tests/unit",\n'
        "]\n"
        'pytest_add_cli_args = ["-p", "no:cacheprovider"]\n'
        f'process_isolation = "{isolation}"\n',
        encoding="utf-8",
    )
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTEST_", "MUTANT_"))}

    def gate(step: str) -> tuple[subprocess.CompletedProcess[str], dict[str, object] | None]:
        r = subprocess.run(
            [sys.executable, str(repo / "scripts" / "mutation_gate.py"), "--step", step],
            cwd=repo,
            env=env,
            capture_output=True,
            text=True,
            timeout=3600,
            check=False,
        )
        out = repo / "evidence" / step / "mutation.json"
        return r, json.loads(out.read_text("utf-8")) if out.is_file() else None

    # a stale mutants/ from an earlier run: the gate clears it; only `mutmut run` makes a new one
    (repo / "mutants").mkdir()
    (repo / "mutants" / "mutmut-stats.json").write_text("{}\n", encoding="utf-8")
    empty, empty_report = gate("P9-S91")
    mutmut_ran = (repo / "mutants").exists()

    assert empty.returncode == 0, tail(empty.stdout + empty.stderr)
    assert empty_report is not None, tail(empty.stdout + empty.stderr)
    assert empty_report["step"] == "P9-S91", empty_report
    assert empty_report["modules"] == [], empty_report
    assert "no modules" in empty_report.values(), empty_report
    assert empty_report["pass"] is True, empty_report
    assert not mutmut_ran, "mutation_gate.py ran mutmut for a step without modules (#167)"

    # still fail (03 §6, #167): modules without M tests, M tests without modules, no MUTATE.txt
    failing = {step: gate(step) for step in ("P9-S92", "P9-S93", "P9-S94")}
    observed = {
        step: (r.returncode, "MUTATE.txt" in r.stdout, (report or {}).get("pass") is True)
        for step, (r, report) in failing.items()
    }
    assert observed == dict.fromkeys(failing, (1, True, False)), {
        step: tail(r.stdout + r.stderr) for step, (r, _) in failing.items()
    }


NESTED_LOGS = ["guards.log", "lint.log", "pytest.log", "junit.xml"]
NESTED_TESTS = ["test_P0_S01_T01", "test_P0_S01_T02", "test_P0_S01_T03", "test_P0_S01_T10"]


@pytest.mark.full_verify
def test_P0_S01_T11_verify_no_gpu_writes_evidence() -> None:
    started = time.time()
    # Marker full_verify: only verify.sh's final stage runs this test, with STD_VERIFY_NESTED=1, so
    # the nested run below skips that stage (03 §11, #139). Set here too: the nested run's pytest
    # stage runs only a small fixed set of fast tests (owner 2026-11-07, supersedes #139).
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTEST_")}
    env["STD_VERIFY_NESTED"] = "1"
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

    # the evidence logs come from this run, and its pytest stage ran exactly the small set:
    # tests/contract/p0_s01/test_p0_s01_config.py, which holds T01, T02, T03 and T10 (10-phase-0.md)
    logs = REPO / "evidence" / "full" / "logs"
    stale = [
        n for n in NESTED_LOGS if not (logs / n).is_file() or (logs / n).stat().st_mtime < started
    ]
    assert stale == [], f"evidence/full/logs not written by this run: {stale}"
    ran = sorted(c.get("name", "") for c in ET.parse(logs / "junit.xml").getroot().iter("testcase"))
    assert [n[: len("test_P0_S01_T01")] for n in ran] == NESTED_TESTS, ran


# T14 (#201): a scratch repository in which the real verify.sh, its guards and its helpers run. Its
# one contract test writes the secret (passed in STD_T14_SECRET, so no file of the repository holds
# it) into the run's secrets.txt, as the fixtures do, and fails with the secret in its message, so
# the run's pytest.log and junit.xml contain it.
REDACT_REPO_TEST = (
    "import os\n"
    "from pathlib import Path\n\n\n"
    "def test_P9_S99_T01_secret_in_logs() -> None:\n"
    '    secret = os.environ["STD_T14_SECRET"]\n'
    '    path = Path(os.environ["STD_TEST_RUN_DIR"]) / "secrets.txt"\n'
    '    with path.open("a", encoding="utf-8") as f:\n'
    '        f.write(secret + "\\n")\n'
    '    assert secret == "", f"leaked {secret}"\n'
)


def git_quiet(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.name=std-test", "-c", "user.email=std-test@example.invalid"]
        + ["-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null", *args],
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
    )


def redact_repo(path: Path) -> Path:
    (path / "scripts" / "guards").mkdir(parents=True)
    for rel in ("verify.sh", "check_new_todos.sh", "source_globs.sh", "mutation_gate.py"):
        shutil.copy(REPO / "scripts" / rel, path / "scripts" / rel)
    for guard in (REPO / "scripts" / "guards").iterdir():
        if guard.is_file():
            shutil.copy(guard, path / "scripts" / "guards" / guard.name)
    test = path / "tests" / "contract" / "p9_s99" / "test_p9_s99.py"
    test.parent.mkdir(parents=True)
    test.write_text(REDACT_REPO_TEST, encoding="utf-8")
    (path / "tests" / "pending.txt").write_text("", encoding="utf-8")
    git_quiet(path, "init", "-q", "-b", "main")
    git_quiet(path, "add", "-A")
    git_quiet(path, "commit", "-q", "-m", "base", "-m", "Docs: none, T14 scratch repository")
    # origin/main for the branch-mode guards: the repository is its own origin
    git_quiet(path, "remote", "add", "origin", str(path))
    git_quiet(path, "fetch", "-q", "origin")
    return path


def test_P0_S01_T14_verify_redacts_secrets_in_evidence_logs(tmp_path: Path) -> None:
    # gen.secret() also registers the value with an outer verify.sh run, so this test must never
    # print it: every message below is built from booleans and names, or redacted first.
    secret = gen.secret()
    repo = redact_repo(tmp_path / "repo")
    run_tmp = tmp_path / "tmp"
    run_tmp.mkdir()
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("PYTEST_", "GITHUB_", "STD_TEST_RUN_DIR", "STD_VERIFY_NESTED"))
    }
    # verify.sh's `uv run` finds no project in the scratch repository, so it runs this
    # interpreter's environment (pytest and the dev-group plugins).
    env.update(
        STD_T14_SECRET=secret,
        TMPDIR=str(run_tmp),
        VIRTUAL_ENV=sys.prefix,
        PATH=f"{Path(sys.prefix) / 'bin'}{os.pathsep}{os.environ.get('PATH', '')}",
    )
    r = subprocess.run(
        ["bash", str(repo / "scripts" / "verify.sh"), "--step", "P9-S99", "--no-gpu"],
        cwd=repo,
        env=env,
        capture_output=True,
        text=True,
        timeout=1800,
        check=False,
    )
    output = tail(r.stdout + r.stderr).replace(secret, "***")

    # Given: the run's own pytest.log and junit.xml hold the secret
    run_dirs = sorted(run_tmp.glob("std-verify.*"))
    assert len(run_dirs) == 1, f"run directories {run_dirs}\n{output}"
    raw = {
        name: (run_dirs[0] / name).read_text(encoding="utf-8")
        for name in ("pytest.log", "junit.xml")
        if (run_dirs[0] / name).is_file()
    }
    given = {name: secret in text for name, text in raw.items()}
    assert given == {"pytest.log": True, "junit.xml": True}, f"{given}\n{output}"

    # Then: the evidence copies hold *** in the secret's place, and no evidence log holds it
    logs = repo / "evidence" / "P9-S99" / "logs"
    leaked = sorted(
        p.name for p in logs.iterdir() if p.is_file() and secret in p.read_text(encoding="utf-8")
    )
    assert leaked == [], f"evidence logs that hold the secret: {leaked}\n{output}"
    copies = {
        name: (logs / name).read_text(encoding="utf-8") if (logs / name).is_file() else None
        for name in raw
    }
    redacted = {name: copies[name] == text.replace(secret, "***") for name, text in raw.items()}
    assert redacted == {"pytest.log": True, "junit.xml": True}, f"{redacted}\n{output}"
    assert all("***" in (copies[name] or "") for name in raw), output

    # Then: the secret scan of the run's own logs still fails the run
    assert r.returncode != 0, output
    assert "verify.sh: a test secret appears in a log or in evidence/" in r.stdout, output
    verify = json.loads((repo / "evidence" / "P9-S99" / "verify.json").read_text("utf-8"))
    assert verify["stages"]["secrets"] == "fail", verify["stages"]


# T15 (#247, docs/implementation/local/GUIDE.md §4): the fixtures publish container ports on, and
# connect to, STD_TEST_DOCKER_IP when it is set (a remote Docker's LAN address), else 127.0.0.1.
# The address is a secret (#201): no message below prints this run's value.
TEST_NET_IP = "192.0.2.7"  # TEST-NET-1 (RFC 5737): documentation only, no host has it


def child_docker_ip(run_dir: Path, value: str | None) -> tuple[str, list[str]]:
    """support.containers.DOCKER_IP in a fresh interpreter with STD_TEST_DOCKER_IP unset or set to
    value, and the secrets that import registered in run_dir/secrets.txt."""
    run_dir.mkdir()
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("PYTEST_", "STD_TEST_DOCKER_IP", "STD_TEST_RUN_DIR"))
    }
    env["STD_TEST_RUN_DIR"] = str(run_dir)
    if value is not None:
        env["STD_TEST_DOCKER_IP"] = value
    r = subprocess.run(
        [sys.executable, "-c", "from support.containers import DOCKER_IP; print(DOCKER_IP)"],
        cwd=REPO / "tests",
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert r.returncode == 0, tail(r.stderr)
    secrets = run_dir / "secrets.txt"
    lines = secrets.read_text(encoding="utf-8").splitlines() if secrets.is_file() else []
    return r.stdout.strip(), lines


def test_P0_S01_T15_fixtures_use_std_test_docker_ip(src_pg: PgServer, tmp_path: Path) -> None:
    import psycopg
    from testcontainers.core.labels import SESSION_ID

    # unset: 127.0.0.1, and nothing is registered; set: that address, registered as a secret
    assert child_docker_ip(tmp_path / "unset", None) == ("127.0.0.1", [])
    assert child_docker_ip(tmp_path / "set", TEST_NET_IP) == (TEST_NET_IP, [TEST_NET_IP])

    # this run: src_pg and its Ryuk publish their ports on this run's address only, and the
    # fixture connects to it
    expected = docker_ip()
    assert src_pg.host == expected, "src_pg.host is not this run's Docker address"
    ryuk = f"testcontainers-ryuk-{SESSION_ID}"
    for name in (src_pg.container.get_wrapped_container().name, ryuk):
        r = subprocess.run(
            ["docker", "inspect", "--format", "{{json .NetworkSettings.Ports}}", name],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        assert r.returncode == 0, r.stderr
        ips = {b["HostIp"] for bs in json.loads(r.stdout).values() for b in bs or []}
        assert ips == {expected}, f"{name}: binds {sorted(ips - {expected})}, not only the address"
    with psycopg.connect(src_pg.admin_url("src"), connect_timeout=10) as conn:
        assert conn.execute("SELECT 1").fetchone() == (1,)


def test_P0_S01_refdb_cache_key_includes_migrations(tmp_path: Path) -> None:
    """REFDB-CACHE: the refdb_loaded volume name changes when a migration file changes its bytes
    or its name, and stays equal for equal inputs (a reused volume must not hold an old schema)."""
    from support import containers

    key = getattr(containers, "refdb_cache_key", None)
    assert key is not None, "support.containers has no refdb_cache_key(data_dir, migrations_dir)"

    data_dir = tmp_path / "data"
    manifest = data_dir / "releases" / "src" / "v1" / "MANIFEST.json"
    manifest.parent.mkdir(parents=True)
    manifest.write_text('{"retrieved_at": "2026-01-01"}')
    mig = tmp_path / "migrations"
    (mig / "stdref").mkdir(parents=True)
    (mig / "stdref" / "0001_core.sql").write_text("create table a (x int);\n")

    base = key(data_dir, mig)
    assert re.fullmatch(r"[0-9a-f]{8}", base)
    assert key(data_dir, mig) == base

    (mig / "stdref" / "0001_core.sql").write_text("create table a (x bigint);\n")
    changed_bytes = key(data_dir, mig)
    assert changed_bytes != base, "a changed migration must give a new volume name"

    (mig / "stdref" / "0001_core.sql").rename(mig / "stdref" / "0001_core_v2.sql")
    assert key(data_dir, mig) not in {base, changed_bytes}, "a renamed migration must too"
