"""Helpers of the P2-S01 contract tests (30-phase-2.md P2-S01, AI schema and `std model register`).

`std model register` is owner-only (02 §4): it needs `--actor-type human` and a terminal.
#294 owner 2026-12-03: registry gate disabled, see decision-log — the typed confirmation inside
`std model register` is commented out, so `owner_run` types NO confirmation back: while the
command lives its terminal gets EOT (Ctrl-D), so a command that still asked would fail visibly at
`input()` instead of hanging. Nothing here imports `standard.*` (03 §2).
"""

from __future__ import annotations

import os
import pty
import re
import select
import subprocess
import time
from pathlib import Path

from support.cli import REPO, child_env
from support.containers import PgServer, WorkDb, write_env

ACTOR = "test-owner"
OWNER_TIMEOUT_S = 600
# #294 owner 2026-12-03: registry gate disabled, see decision-log — the tests never answer a
# typed confirmation; EOT (Ctrl-D) closes stdin at the terminal so a command that still asks
# fails at input() instead of hanging. TYPE_EXACTLY stays as the wire text of the disabled gate.
EOT = b"\x04"
TYPE_EXACTLY = re.compile(r"type exactly: (.*?)\r?\n")
# 02 §4: an owner-only command without a terminal.
OWNER_ONLY = "owner-only command: run it yourself in a terminal"
# 30-phase-2.md P2-S01: the pgvector limit for halfvec HNSW indexes ("with that message").
DIMS_LIMIT = re.compile(r"4,?000", re.IGNORECASE)


def make_env(folder: Path, refdb: PgServer, work: WorkDb) -> Path:
    return write_env(folder / "env", refdb=refdb, work_db=work.name)


def register_args(
    key: str,
    *,
    role: str = "embedder",
    family: str = "bge",
    served_name: str | None = None,
    dims: int | None = None,
    licence: str = "MIT",
) -> list[str]:
    args = [
        "model", "register", "--key", key, "--role", role, "--family", family,
        "--served-name", served_name or key, "--licence", licence,
    ]  # fmt: skip
    if dims is not None:
        args += ["--dims", str(dims)]
    return [*args, "--actor", ACTOR, "--actor-type", "human"]


def owner_run(env: Path, args: list[str]) -> tuple[int, str]:
    """Run `std <args>` under a pseudo-terminal and type nothing: while the command lives, its
    terminal gets EOT (#294 owner 2026-12-03: registry gate disabled, see decision-log — the
    command must NOT ask; if it still does, it fails visibly on EOF). Returns (code, output)."""
    master, slave = pty.openpty()
    proc = subprocess.Popen(
        ["uv", "run", "--frozen", "--project", str(REPO), "std", *args],
        cwd=env.parent,
        env=child_env(),
        stdin=slave,
        stdout=slave,
        stderr=slave,
        start_new_session=True,
        close_fds=True,
    )
    os.close(slave)
    buf = b""
    deadline = time.monotonic() + OWNER_TIMEOUT_S
    try:
        while time.monotonic() < deadline:
            ready, _, _ = select.select([master], [], [], 0.1)
            if ready:
                try:
                    chunk = os.read(master, 65536)
                except OSError:  # EIO: the command exited and closed the terminal
                    chunk = b""
                if not chunk:
                    break
                buf += chunk
            if proc.poll() is None:
                try:
                    os.write(master, EOT)  # never type a confirmation back (#294)
                except OSError:  # the command closed the terminal: it is exiting
                    break
        else:
            proc.kill()
        code = proc.wait(timeout=60)
    finally:
        os.close(master)
    return code, buf.decode("utf-8", "replace")
