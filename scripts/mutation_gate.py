#!/usr/bin/env python3
"""Mutation gate (03-test-strategy.md §6, decision #106). LOCKED after P0-S01.

    uv run python scripts/mutation_gate.py --step P0-S04
    uv run python scripts/mutation_gate.py --probe

--step ID: reads tests/contract/p<x>_s<yy>/MUTATE.txt (lines `module src/standard/<path>.py` and
`test P<x>-S<yy>-T<nn>`), checks that pyproject.toml [tool.mutmut] selects every listed M test,
runs `mutmut run` limited to each listed module, and parses `mutmut results`. Per module:

    kill_rate = (killed + timeout) / (killed + timeout + survived + no_tests + suspicious)

It fails when a core module (02 §2) is below 0.90 or another module below 0.75, when a mutant is
still "not checked" (the run did not finish), when a surviving mutant of a core module is not
named in evidence/<step>/SURVIVORS.md, or when a listed M test reaches no function of a listed
module in mutmut's stats (mutants/mutmut-stats.json, `tests_by_mangled_function_name`), so it
never runs against a mutant (03 §6, #143). Only the M test's own node IDs under the step's contract
folder count, not a test elsewhere that borrows its name (RT-OWN-26). It writes
evidence/<step>/mutation.json. A MUTATE.txt that lists no module and no M test passes without
running mutmut, and mutation.json records `"modules": []` with the reason "no modules"; one that
lists modules without M tests, or M tests without modules, fails (#167).

Each --step run starts from an empty mutants/: mutmut keeps its copies of tests/ and its cached
verdicts there, and neither notices a test that was changed or deleted (RT-OWN-29). A lock (a file
in the system temp folder, named after the repository path) serialises gate runs of one clone, so
one run never clears mutants/ under another (RT-OWN-23); a killed run releases it (RT-OWN-24).

--probe: the P0-S01 spike. Mutates tests/support/mutation_probe.py with the probe test
tests/support/mutation_probe_check.py (which uses the src_pg fixture, #136) in a temporary copy of
tests/, with the `process_isolation` value recorded in pyproject.toml [tool.mutmut]. It passes
when every mutant is killed and nothing hangs; it prints a JSON summary as its last line and
writes evidence/P0-S01/mutation_probe.json.

Plugins (both modes, #148, 03 §11): mutmut runs pytest in its own process, with
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 and the dev-group plugins named by their pytest11 entry points in
PYTEST_ADDOPTS (PYTEST_PLUGINS); scripts/verify.sh and .github/workflows/tests.yml use the same
list.

Hang rule (both modes): a mutmut run that shows no progress (no output and no change under
mutants/) for 300 s is killed and the gate fails ("per-mutant timeout of 300 s", P0-S01-T09).
mutmut's own timeout counts CPU time, so it cannot see a mutant blocked on a socket.
"""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import tomllib
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[1]
PYTEST_PLUGINS = "-p xdist -p xdist.looponfail -p timeout -p hypothesispytest"
STALL_S = 300
CORE = [
    "events.py",
    "norm.py",
    "db/ident.py",
    "db/migrate.py",
    "match/tier0.py",
    "match/policy.py",
    "refdata/seed.py",
    "refdata/crosswalk.py",
    "writeback/*",
    "audit/stats.py",
    "audit/pause.py",
    "entities/*",
    "release/impact.py",
    "release/apply.py",
    "review/queue.py",
]
DENOMINATOR = ("killed", "timeout", "survived", "no tests", "suspicious")
RESULT_LINE = re.compile(r"^\s+(\S+): (.+?)\s*$")


class GateError(Exception):
    pass


# --------------------------------------------------------------------------- mutmut runner


def _snapshot(folder: Path) -> tuple[tuple[str, float, int], ...]:
    if not folder.is_dir():
        return ()
    out = []
    for p in folder.rglob("*"):
        try:
            st = p.stat()
        except FileNotFoundError:
            continue
        out.append((str(p), st.st_mtime, st.st_size))
    return tuple(sorted(out))


def run_watched(args: list[str], cwd: Path, env: dict[str, str]) -> tuple[int, str, bool]:
    """Run mutmut; kill it after STALL_S s without progress. Returns (rc, output, hung)."""
    proc = subprocess.Popen(
        args,
        cwd=cwd,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    chunks: list[bytes] = []
    last = [time.monotonic()]

    assert proc.stdout is not None
    fd = proc.stdout.fileno()

    def reader() -> None:
        for chunk in iter(lambda: os.read(fd, 4096), b""):
            chunks.append(chunk)
            sys.stdout.buffer.write(chunk)
            sys.stdout.flush()
            last[0] = time.monotonic()

    t = threading.Thread(target=reader, daemon=True)
    t.start()
    snap = _snapshot(cwd / "mutants")
    hung = False
    while proc.poll() is None:
        time.sleep(2)
        now_snap = _snapshot(cwd / "mutants")
        if now_snap != snap:
            snap, last[0] = now_snap, time.monotonic()
        if time.monotonic() - last[0] > STALL_S:
            hung = True
            os.killpg(proc.pid, signal.SIGKILL)
            proc.wait()
            break
    t.join(timeout=10)
    return proc.returncode, b"".join(chunks).decode(errors="replace"), hung


def mutmut_results(cwd: Path, env: dict[str, str]) -> dict[str, str]:
    r = subprocess.run(
        [sys.executable, "-m", "mutmut", "results", "--all", "true"],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        timeout=600,
        check=False,
    )
    if r.returncode != 0:
        raise GateError(f"`mutmut results` exited {r.returncode}: {r.stderr[-1000:]}")
    out = {}
    for line in r.stdout.splitlines():
        m = RESULT_LINE.match(line)
        if m:
            out[m.group(1)] = m.group(2)
    return out


def mutmut_config(pyproject: Path) -> dict[str, Any]:
    if not pyproject.is_file():
        raise GateError(
            f"{pyproject} missing: the mutmut configuration lives in pyproject.toml "
            "[tool.mutmut] (03 §6; created by IMPL P0-S01)"
        )
    cfg = tomllib.loads(pyproject.read_text(encoding="utf-8")).get("tool", {}).get("mutmut")
    if not isinstance(cfg, dict):
        raise GateError(f"{pyproject} has no [tool.mutmut] table (03 §6)")
    return cfg


def gate_env() -> dict[str, str]:
    env = dict(os.environ)
    env["STD_REPO_ROOT"] = str(REPO)
    env.setdefault("PYTHONDONTWRITEBYTECODE", "1")
    env["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
    env["PYTEST_ADDOPTS"] = PYTEST_PLUGINS
    return env


# --------------------------------------------------------------------------- --probe


def probe() -> int:
    cfg = mutmut_config(REPO / "pyproject.toml")
    isolation = cfg.get("process_isolation")
    if isolation not in ("fork", "forkserver"):
        raise GateError(
            "record the process_isolation value that works in pyproject.toml "
            "[tool.mutmut] (fork or forkserver; 03 §6, P0-S01-T09)"
        )
    work = Path(tempfile.mkdtemp(prefix="std-mutation-probe-"))
    shutil.copytree(
        REPO / "tests",
        work / "tests",
        ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache"),
    )
    (work / "pyproject.toml").write_text(
        "[tool.mutmut]\n"
        'source_paths = ["tests/support/mutation_probe.py"]\n'
        'pytest_add_cli_args_test_selection = ["tests/support/mutation_probe_check.py"]\n'
        'pytest_add_cli_args = ["--strict", "-p", "no:cacheprovider"]\n'
        f'process_isolation = "{isolation}"\n',
        encoding="utf-8",
    )
    env = gate_env()
    rc, _, hung = run_watched(
        [sys.executable, "-m", "mutmut", "run", "--max-children", "1"], work, env
    )
    results = {} if hung else mutmut_results(work, env)
    statuses: dict[str, int] = {}
    for status in results.values():
        statuses[status] = statuses.get(status, 0) + 1
    total, killed = len(results), statuses.get("killed", 0)
    ok = rc == 0 and not hung and total > 0 and killed == total
    summary = {
        "probe": True,
        "process_isolation": isolation,
        "total": total,
        "killed": killed,
        "statuses": statuses,
        "hang": hung,
        "stall_timeout_s": STALL_S,
        "mutmut_exit": rc,
        "pass": ok,
    }
    out = REPO / "evidence" / "P0-S01" / "mutation_probe.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    if ok:
        shutil.rmtree(work, ignore_errors=True)
    else:
        print(f"mutation_gate --probe: FAIL; the work folder is kept for inspection: {work}")
    print(json.dumps(summary, sort_keys=True))
    return 0 if ok else 1


# --------------------------------------------------------------------------- --step


def contract_folder(step: str) -> str:
    """tests/contract/p<x>_s<yy>/ of a step ID, relative to the repository."""
    m = re.fullmatch(r"P(\d+)-S(\d{2})", step)
    if not m:
        raise GateError(f"{step!r} is not a step ID like P0-S04")
    return f"tests/contract/p{m.group(1)}_s{m.group(2)}/"


def read_mutate(step: str) -> tuple[list[str], list[str]]:
    path = REPO / contract_folder(step) / "MUTATE.txt"
    if not path.is_file():
        raise GateError(f"{path} missing: the test writer adds it with the step's contract tests")
    modules, tests = [], []
    for n, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        kind, _, value = line.partition(" ")
        if kind == "module" and value.startswith("src/standard/") and value.endswith(".py"):
            modules.append(value.strip())
        elif kind == "test" and re.fullmatch(r"P\d+-S\d{2}-T\d{2}", value.strip()):
            tests.append(value.strip())
        else:
            raise GateError(f"{path}:{n}: expected `module src/standard/<path>.py` or `test <ID>`")
    return modules, tests


def module_name(path: str) -> str:
    dotted = path.removeprefix("src/").removesuffix(".py").replace("/", ".")
    return dotted.removesuffix(".__init__")


def unreached_tests(tests: list[str], modules: list[str], folder: str) -> list[str]:
    """The M tests whose own node IDs (under the contract `folder`) reach no function of the
    listed modules in mutmut's stats (#143, RT-OWN-26)."""
    stats_file = REPO / "mutants" / "mutmut-stats.json"
    try:
        stats = json.loads(stats_file.read_text(encoding="utf-8"))
        hits = stats["tests_by_mangled_function_name"]
    except (OSError, ValueError, KeyError) as e:
        raise GateError(f"cannot read mutmut's stats {stats_file}: {e}") from e
    names = [module_name(m) for m in modules]
    reached: set[str] = set()
    for function, node_ids in hits.items():
        if any(function.startswith(n + ".") and "." not in function[len(n) + 1 :] for n in names):
            reached |= set(node_ids)
    return [
        t
        for t in tests
        if not any(
            re.match(rf"{re.escape(folder)}[^:]+\.py::test_{t.replace('-', '_')}(?:_|\[|$)", n)
            for n in reached
        )
    ]


def is_core(path: str) -> bool:
    rel = path.removeprefix("src/standard/")
    return any(rel == c or (c.endswith("/*") and rel.startswith(c[:-1])) for c in CORE)


def step_gate(step: str) -> int:
    lock_name = hashlib.sha256(str(REPO).encode()).hexdigest()[:16]
    with open(Path(tempfile.gettempdir()) / f"std-mutation-gate-{lock_name}.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            shutil.rmtree(REPO / "mutants")
        except FileNotFoundError:
            pass
        except OSError as e:
            raise GateError(f"cannot clear {REPO / 'mutants'}: {e}; remove it by hand") from e
        return _step_gate(step)


def write_report(step: str, report: dict[str, object]) -> Path:
    out = REPO / "evidence" / step / "mutation.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return out


def _step_gate(step: str) -> int:
    modules, tests = read_mutate(step)
    mutate = f"{contract_folder(step)}MUTATE.txt"
    if not modules and not tests:
        # #167: nothing to mutate (a step without code under src/standard/, e.g. P0-S02)
        empty = {"step": step, "modules": [], "reason": "no modules", "unreached_tests": []}
        out = write_report(step, {**empty, "pass": True})
        print(f"mutation_gate: OK, no modules in {mutate} ({out.relative_to(REPO)})")
        return 0
    if not modules or not tests:
        raise GateError(
            f"{mutate} lists {'M tests but no module' if tests else 'modules but no M test'}: "
            "list the modules the step creates or changes and its M tests, or neither when the "
            "step has no module under src/standard/ (03 §6, #167)"
        )
    cfg = mutmut_config(REPO / "pyproject.toml")
    if "src/standard" not in [str(p).rstrip("/") for p in cfg.get("source_paths", [])]:
        raise GateError(
            'pyproject.toml [tool.mutmut] source_paths must be ["src/standard"] (03 §6)'
        )
    selection = " ".join(str(a) for a in cfg.get("pytest_add_cli_args_test_selection", []))
    missing = [t for t in tests if t.replace("-", "_") not in selection]
    if missing:
        raise GateError(
            f"pyproject.toml [tool.mutmut] pytest_add_cli_args_test_selection does not "
            f"select the M tests {', '.join(missing)} (03 §6)"
        )
    env = gate_env()
    for mod in modules:
        rc, output, hung = run_watched(
            [sys.executable, "-m", "mutmut", "run", f"{module_name(mod)}.x*"], REPO, env
        )
        if hung:
            raise GateError(f"mutmut run for {mod} made no progress for {STALL_S} s (hang)")
        if rc != 0 and "nothing matches" not in output:
            raise GateError(f"mutmut run for {mod} exited {rc}")
    unreached = unreached_tests(tests, modules, contract_folder(step))
    results = mutmut_results(REPO, env)
    survivors_md = REPO / "evidence" / step / "SURVIVORS.md"
    justified = survivors_md.read_text(encoding="utf-8") if survivors_md.is_file() else ""
    modules_report: dict[str, object] = {}
    report: dict[str, object] = {
        "step": step,
        "modules": modules_report,
        "unreached_tests": unreached,
    }
    ok = not unreached
    for test in unreached:
        print(
            f"{test}: reaches no function of {', '.join(modules)} in mutants/mutmut-stats.json, "
            "so no mutant runs against it. Fix: make the test call that code in the pytest "
            "process (tests/support/cli.py::run_std does so under mutmut, #143)"
        )
    for mod in modules:
        name = module_name(mod)
        keys = {
            k: v
            for k, v in results.items()
            if k.startswith(name + ".") and "." not in k[len(name) + 1 :]
        }
        totals: dict[str, int] = {}
        for status in keys.values():
            totals[status] = totals.get(status, 0) + 1
        denom = sum(totals.get(s, 0) for s in DENOMINATOR)
        rate = (totals.get("killed", 0) + totals.get("timeout", 0)) / denom if denom else None
        core = is_core(mod)
        threshold = 0.90 if core else 0.75
        survivors = sorted(k for k, v in keys.items() if v == "survived")
        problems = []
        if rate is not None and rate < threshold:
            problems.append(f"kill rate {rate:.3f} below {threshold}")
        if totals.get("not checked"):
            problems.append(f"{totals['not checked']} mutants not checked (the run did not finish)")
        unjustified = [s for s in survivors if core and s not in justified]
        if unjustified:
            problems.append(
                f"core survivors missing from {survivors_md.relative_to(REPO)}: "
                + ", ".join(unjustified)
            )
        ok = ok and not problems
        modules_report[mod] = {
            "totals": totals,
            "kill_rate": rate,
            "threshold": threshold,
            "core": core,
            "survivors": survivors,
            "problems": problems,
            "pass": not problems,
        }
        print(
            f"{mod}: kill_rate={rate if rate is None else round(rate, 3)} threshold={threshold} "
            f"{'PASS' if not problems else 'FAIL: ' + '; '.join(problems)}"
        )
    report["pass"] = ok
    out = write_report(step, report)
    print(f"mutation_gate: {'OK' if ok else 'FAIL'} ({out.relative_to(REPO)})")
    return 0 if ok else 1


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--step")
    g.add_argument("--probe", action="store_true")
    args = ap.parse_args()
    try:
        return probe() if args.probe else step_gate(args.step)
    except GateError as e:
        print(f"mutation_gate: FAIL: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
