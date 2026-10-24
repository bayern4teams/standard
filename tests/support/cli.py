"""Run the `std` CLI the way a user does (03-test-strategy.md §1.1).

`run_std(args, env_file)` runs `uv run std ...` in a subprocess with a timeout of 3600 s and
captures stdout and stderr. The app reads `.env` from its working directory (02 §3.1), so
`env_file` must be a file named `.env`; the command runs in that file's folder, never in the
repository root, so the owner's own `.env` is never read by a test.

`STD_*` and `SRC_*` variables of the calling process, in any case, and the unprefixed settings
keys of 02 §3.2 (`BACKUP_DIR`) are removed from the child environment: settings come only from
the test's `.env`. A test seam (`STD_TEST_CRASH_*`, `STD_MIGRATIONS_DIR`,
...) is passed explicitly through `extra_env`.

Under mutmut (MUTANT_UNDER_TEST is set, its stats pass included) `run_std` calls
`standard.cli.main(args)` in the test process instead (03 §6, #143): mutmut records which test
reaches which function only in-process, and the in-process call runs the mutated module mutmut
imported. Same arguments, `.env` folder as working directory and environment as the subprocess;
the working directory and `os.environ` are restored afterwards, `SystemExit` becomes the return
code, an uncaught exception becomes return code 1 with its traceback on stderr (as in the
subprocess), and stdout and stderr are captured. `timeout` does not apply there: mutmut's own
timeout and the gate's stall rule (scripts/mutation_gate.py) stop a hanging mutant.
"""

from __future__ import annotations

import contextlib
import io
import os
import subprocess
import sys
import traceback
from pathlib import Path

REPO = Path(os.environ.get("STD_REPO_ROOT") or Path(__file__).resolve().parents[2])
TIMEOUT_S = 3600


# Settings keys of 02 §3.2 without the STD_/SRC_ prefix.
UNPREFIXED_KEYS = {"BACKUP_DIR"}


def child_env(extra_env: dict[str, str] | None = None) -> dict[str, str]:
    """os.environ without settings keys, in any case (pydantic-settings reads names
    case-insensitively; RT-OWN-28b), plus `extra_env`."""
    env = {
        k: v
        for k, v in os.environ.items()
        if not (k.upper().startswith(("STD_", "SRC_")) or k.upper() in UNPREFIXED_KEYS)
    }
    env.update(extra_env or {})
    return env


def _exit_code(code: object, stderr: io.StringIO) -> int:
    """The process exit status `sys.exit(code)` gives (None -> 0, int -> int, else 1)."""
    if code is None:
        return 0
    if isinstance(code, int):
        return code
    print(code, file=stderr)
    return 1


def _run_in_process(
    args: list[str], cwd: Path, env: dict[str, str]
) -> subprocess.CompletedProcess[str]:
    from standard.cli import main

    out, err = io.StringIO(), io.StringIO()
    old_cwd, old_env = Path.cwd(), dict(os.environ)
    os.chdir(cwd)
    os.environ.clear()
    os.environ.update(env)
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                rc = _exit_code(main(args), err)
            except SystemExit as exc:
                rc = _exit_code(exc.code, err)
            except Exception:
                traceback.print_exc(file=sys.stderr)
                rc = 1
    finally:
        os.environ.clear()
        os.environ.update(old_env)
        os.chdir(old_cwd)
    return subprocess.CompletedProcess(["std", *args], rc, out.getvalue(), err.getvalue())


def run_std(
    args: list[str],
    env_file: Path | str,
    *,
    extra_env: dict[str, str] | None = None,
    timeout: int = TIMEOUT_S,
) -> subprocess.CompletedProcess[str]:
    env_file = Path(env_file)
    if env_file.name != ".env":
        raise ValueError(
            f"env_file must be named .env (the app reads .env from its cwd): {env_file}"
        )
    if "MUTANT_UNDER_TEST" in os.environ:
        return _run_in_process(args, env_file.parent, child_env(extra_env))
    cmd = ["uv", "run", "--frozen", "--project", str(REPO), "std", *args]
    return subprocess.run(
        cmd,
        cwd=env_file.parent,
        env=child_env(extra_env),
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )
