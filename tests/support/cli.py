"""Run the `std` CLI the way a user does (03-test-strategy.md §1.1).

`run_std(args, env_file)` runs `uv run std ...` in a subprocess with a timeout of 3600 s and
captures stdout and stderr. The app reads `.env` from its working directory (02 §3.1), so
`env_file` must be a file named `.env`; the command runs in that file's folder, never in the
repository root, so the owner's own `.env` is never read by a test.

`STD_*` and `SRC_*` variables of the calling process are removed from the child environment:
settings come only from the test's `.env`. A test seam (`STD_TEST_CRASH_*`, `STD_MIGRATIONS_DIR`,
...) is passed explicitly through `extra_env`.

Under mutmut (MUTANT_UNDER_TEST is set), the mutated source tree is put first on PYTHONPATH, so
the CLI subprocess runs the mutant and not the installed package. In mutmut's stats pass
(MUTANT_UNDER_TEST=stats) the variable is not passed on; see `child_env`.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

REPO = Path(os.environ.get("STD_REPO_ROOT") or Path(__file__).resolve().parents[2])
_TREE = Path(__file__).resolve().parents[2]
TIMEOUT_S = 3600


def child_env(extra_env: dict[str, str] | None = None) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("STD_", "SRC_"))}
    if os.environ.get("MUTANT_UNDER_TEST") == "stats":
        # ponytail: mutmut's stats pass records trampoline hits via config(), which reads
        # pyproject.toml from the cwd; the child runs in the .env folder and would crash. So the
        # child runs unmutated here and its coverage is not recorded: mutant-to-test selection
        # relies on in-process tests. Mutant runs still execute the child on the mutant (below).
        # Upgrade path: point mutmut at the repo config from the child, if mutmut ever allows it.
        del env["MUTANT_UNDER_TEST"]
    elif "MUTANT_UNDER_TEST" in os.environ:
        env["PYTHONPATH"] = os.pathsep.join(
            p for p in (str(_TREE / "src"), os.environ.get("PYTHONPATH", "")) if p
        )
    env.update(extra_env or {})
    return env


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
