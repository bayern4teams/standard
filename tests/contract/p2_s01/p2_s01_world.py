"""Helpers of the P2-S01 contract tests (30-phase-2.md P2-S01, AI schema and `std model register`).

`std model register` is owner-only (02 §4): it needs `--actor-type human` and a terminal. The plan
does not name its typed confirmation, so `owner_run` types back whatever the command prints after
`type exactly: `; a command that prints no prompt just ends. Nothing here imports `standard.*`
(03 §2).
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
    """Run `std <args>` under a pseudo-terminal and type the printed confirmation back.
    Returns (exit code, everything it printed)."""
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
    typed = False
    deadline = time.monotonic() + OWNER_TIMEOUT_S
    try:
        while time.monotonic() < deadline:
            ready, _, _ = select.select([master], [], [], 0.5)
            if ready:
                try:
                    chunk = os.read(master, 65536)
                except OSError:  # EIO: the command exited and closed the terminal
                    chunk = b""
                if not chunk:
                    break
                buf += chunk
                shown = TYPE_EXACTLY.findall(buf.decode("utf-8", "replace"))
                if shown and not typed:
                    os.write(master, (shown[0] + "\n").encode())
                    typed = True
            elif proc.poll() is not None:
                break
        else:
            proc.kill()
        code = proc.wait(timeout=60)
    finally:
        os.close(master)
    return code, buf.decode("utf-8", "replace")
