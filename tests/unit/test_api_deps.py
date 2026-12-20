"""P3-S13 (1) DEPS — the web stack is an explicit dependency and resolves OFFLINE.

Spec docs/implementation/local/OPS-UX-2026-12-19-spec.md P3-S13 ruling (e): the std-api
service needs fastapi + uvicorn + jinja2 as EXPLICIT pyproject deps, and a teammate on the
isolated server must still be able to build a clean environment from the checked-in lockfile
with NO network. The proof is real: a fresh venv in tmp_path, `uv sync --frozen --offline
--extra review` (frozen = the lockfile is not re-resolved, offline = no network), then the
fresh venv's own interpreter imports the three packages. No mocks.
"""

from __future__ import annotations

import os
import subprocess
import tomllib
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]

WEB_DEPS = ("fastapi", "uvicorn", "jinja2")


def test_pyproject_declares_the_web_stack() -> None:
    """`fastapi`, `uvicorn` and `jinja2` are named in [project] dependencies (exact pins)."""
    data = tomllib.loads((REPO / "pyproject.toml").read_text())
    names = {
        d.split("==")[0].split("[")[0].strip() for d in data["project"]["dependencies"]
    }
    missing = [d for d in WEB_DEPS if d not in names]
    assert not missing, f"pyproject [project] dependencies miss {missing}. Fix: add them pinned"


def test_clean_env_resolves_from_lockfile_offline(tmp_path: Path) -> None:
    """A FRESH venv syncs from the committed lockfile with --offline and imports the stack.

    Real subprocesses: uv itself is the resolver; nothing is faked. If any of the three
    wheels is not in the lockfile (or the local cache), uv's --offline run fails exactly
    like it would on the teammate's isolated server.
    """
    env = {**os.environ, "UV_PROJECT_ENVIRONMENT": str(tmp_path / "venv")}
    env.pop("VIRTUAL_ENV", None)  # the fresh dir is the environment under test
    sync = subprocess.run(
        ["uv", "sync", "--frozen", "--offline", "--extra", "review"],
        cwd=REPO,
        env=env,
        capture_output=True,
        text=True,
        timeout=600,
    )
    assert sync.returncode == 0, f"uv sync --frozen --offline failed:\n{sync.stderr[-3000:]}"
    python = tmp_path / "venv" / "bin" / "python"
    check = subprocess.run(
        [str(python), "-c", "import fastapi, uvicorn, jinja2; print(fastapi.__version__)"],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert check.returncode == 0, f"the fresh env cannot import the web stack:\n{check.stderr}"
