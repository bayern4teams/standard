"""P3-S07 contract tests for owner decision #285 item 9 (2026-11-18, logged 12-03): every
unbounded advisory-lock wait gets ONE shared helper with a 60 s default.

The decision: a command that waits for a lock another session holds gives up after the shared
wait (`STD_LOCK_WAIT_S`, default 60) with a one-line error that names the holder and says to
retry later, and exits nonzero. `std ops backup` is excluded: it keeps its own
`STD_BACKUP_LOCK_WAIT_S` wait and its exit-6 behavior ("a run is active; backup skipped"),
unchanged by the helper (T-LW03 locks that in).

The holder identity pinned here is the holder's server backend pid: nothing in the code records
a run id for a lock holder, but the pid of the session that holds the advisory lock is directly
observable (`SELECT pg_backend_pid()` on the holder's own connection), so the one-line error
must contain it. Mechanism-loose per the round rule: the test asserts the error is the LAST
stderr line, appears exactly once (the only line mentioning "retry"), and contains the holder
pid, "retry" (case-insensitive) and "lock"; it does not pin the wording or which lock-wait
helper printed it.

Two of the unbounded waits are exercised through the real CLI (the writing commands' shared
global lock `std.global`, taken in `cli.main` for every writing command, and the one-applier
lock `std.events.apply`): both take the same helper under the decision, and a test of each
proves the knob is the single shared one. The timeout is injected as `STD_LOCK_WAIT_S=2`
through the command's own environment, so no test waits 60 s; the production default of 60 is
pinned by the unit test `tests/unit/test_lock_wait.py` (reading the config default, no wait).

The world is the locked `env_file` fixture (the session `refdb` container and a fresh migrated
`work_db` — no reference-release volume, no `refdb_loaded`): the commands fail at the LOCK,
before touching stdref data, so an empty stdwork is enough. The holder is a second real
PostgreSQL session of the test (two-connection pattern of P3-S09/P3-S10), never a mock.
Nothing here imports `standard.*` (03 §2). Expected values come from the decision's text (L2).
"""

from __future__ import annotations

import subprocess
import time
from pathlib import Path

import psycopg
import pytest
from support.cli import run_std
from support.containers import WorkDb

# The test's injected wait (s) and the wall-clock bounds around the CLI call: on the bounded
# behavior the command gives up after ~2 s plus startup; today it never gives up, and the
# subprocess timeout below is what turns that into a failing test (the red proof), not a hang.
WAIT_S = "2"
RUN_TIMEOUT_S = 30
MAX_WAITED_S = 25.0

STUB = "not implemented"  # the stub text (support.cli): never pass an assertion on it
GLOBAL_LOCK = "SELECT pg_advisory_lock(hashtext('std.global'))"
GLOBAL_LOCK_SHARED = "SELECT pg_advisory_lock_shared(hashtext('std.global'))"
APPLIER_LOCK = "SELECT pg_advisory_lock(hashtext('std.events.apply'))"


def hold_lock(work_url: str, lock_sql: str) -> tuple[psycopg.Connection, int]:
    """Open a second session on stdwork, take the advisory lock, return (conn, its backend pid).
    The lock ends when the connection closes. Real session, no mock (03 §4)."""
    conn = psycopg.connect(work_url, autocommit=True)
    pid = conn.execute("SELECT pg_backend_pid()").fetchone()[0]
    conn.execute(lock_sql)
    return conn, int(pid)


def run_capped(args: list[str], env_file: Path, **env: str) -> tuple[int, str, str, float]:
    """`std <args>` with STD_LOCK_WAIT_S=WAIT_S and `env`, bounded by RUN_TIMEOUT_S. Returns
    (exit code, stdout, stderr, waited seconds). Today the lock waits are unbounded: the
    timeout expires and this fails the test naming that as the missing behavior (L3)."""
    start = time.monotonic()
    try:
        r = run_std(
            args, env_file, extra_env={"STD_LOCK_WAIT_S": WAIT_S, **env}, timeout=RUN_TIMEOUT_S
        )
    except subprocess.TimeoutExpired:
        pytest.fail(
            f"`std {' '.join(args)}` was still waiting for the lock after {RUN_TIMEOUT_S} s "
            f"with STD_LOCK_WAIT_S={WAIT_S}: the wait is unbounded. Owner decision #285 item 9 "
            "requires ONE shared 60 s helper (a configurable wait, one-line error naming the "
            "holder, 'retry later', nonzero exit).",
            pytrace=False,
        )
    return r.returncode, r.stdout or "", r.stderr or "", time.monotonic() - start


def assert_one_line_error_naming_the_holder(rc: int, stderr: str, pid: int, waited: float) -> None:
    """The decision's observable: nonzero exit, and exactly one line of the error, last on
    stderr, naming the holder's server pid, the lock, and a retry."""
    assert rc != 0, (
        f"the command gave up but exited {rc}; expected a nonzero exit:\n{stderr[-800:]}"
    )
    lines = [line.strip() for line in stderr.splitlines() if line.strip()]
    errors = [line for line in lines if "retry" in line.lower()]
    assert len(errors) == 1, (
        f"expected exactly one error line mentioning a retry, stderr was:\n"
        f"{''.join(f'| {line}\n' for line in lines)}"
    )
    line = errors[0]
    assert line == lines[-1], f"the error must be the last stderr line, got:\n{stderr[-800:]}"
    assert len(line.splitlines()) == 1
    assert str(pid) in line, (
        f"the one-line error must name the holder (its server backend pid {pid}):\n{line}"
    )
    assert "lock" in line.lower(), f"the error must name the lock it waited for:\n{line}"
    assert "retry" in line.lower()
    assert float(WAIT_S) <= waited < MAX_WAITED_S, (
        f"gave up after {waited:.1f} s; expected it to wait ~{WAIT_S} s (the injected "
        f"STD_LOCK_WAIT_S) and never near the 60 s default"
    )


# ------------------------------------------------------------------ the unbounded waits, bounded


def test_P3_S07_LW01_a_writing_command_gives_up_naming_the_global_lock_holder(
    env_file: Path, work_db: WorkDb
) -> None:
    """`std events apply` (a writing command, so it takes the shared global lock in `cli.main`)
    waits behind the exclusive `std.global` lock — what `std ops backup` holds — and must give
    up with the one-line error naming the holder's pid (decision #285-9; today unbounded, see
    `writer_lock`'s own comment "the wait has no timeout")."""
    holder, pid = hold_lock(work_db.admin_url(), GLOBAL_LOCK)
    try:
        rc, _, err, waited = run_capped(["events", "apply"], env_file)
    finally:
        holder.close()
    assert rc != 0, (
        f"`std events apply` waits behind the global lock and must exit nonzero:\n{err[-800:]}"
    )
    assert_one_line_error_naming_the_holder(rc, err, pid, waited)


def test_P3_S07_LW02_events_apply_gives_up_naming_the_holder_while_another_applier_holds_its_lock(
    env_file: Path, work_db: WorkDb
) -> None:
    """A second `std events apply` waits behind the one-applier lock `std.events.apply` (#185)
    and must give up the same way. The holder took no global lock, so this exercises a second
    wait site through the same helper."""
    holder, pid = hold_lock(work_db.admin_url(), APPLIER_LOCK)
    try:
        rc, _, err, waited = run_capped(["events", "apply"], env_file)
    finally:
        holder.close()
    assert rc != 0, (
        f"a second applier waits behind the one-applier lock and must exit nonzero:\n{err[-800:]}"
    )
    assert_one_line_error_naming_the_holder(rc, err, pid, waited)


# ------------------------------------------------------------------ backup: excluded, unchanged


def test_P3_S07_LW03_backup_keeps_its_own_wait_and_exit_6_with_the_helper_present(
    env_file: Path, work_db: WorkDb, tmp_path: Path
) -> None:
    """`std ops backup` is excluded from the shared helper: with a run holding the shared
    `std.global` lock and BOTH knobs set (STD_BACKUP_LOCK_WAIT_S=5, STD_LOCK_WAIT_S=2), backup
    still waits its own wait and exits 6 with its message — the locked behavior copied from
    `test_P3_S09_T01_...` in tests/contract/p3_s09 (its world is a compose stack; the exit-6
    path returns before any dump, so the plain migrated stdwork is enough here)."""
    backups = tmp_path / "backups"
    holder, _ = hold_lock(work_db.admin_url(), GLOBAL_LOCK_SHARED)
    try:
        start = time.monotonic()
        r = run_std(
            ["ops", "backup"],
            env_file,
            extra_env={
                "BACKUP_DIR": str(backups),
                "STD_BACKUP_LOCK_WAIT_S": "5",
                "STD_LOCK_WAIT_S": "2",
            },
            timeout=90,
        )
        waited = time.monotonic() - start
    finally:
        holder.close()
    text = (r.stdout or "") + (r.stderr or "")
    assert STUB not in text, f"`std ops backup` is not built yet:\n{text[-1000:]}"
    assert r.returncode == 6, (
        f"`std ops backup` with a run active exited {r.returncode}: {text[-800:]}"
    )
    assert "a run is active; backup skipped" in text, f"message missing:\n{text[-800:]}"
    assert waited >= 4, (
        f"the backup gave up after {waited:.1f} s; STD_BACKUP_LOCK_WAIT_S is 5 — the shared "
        "helper must NOT shorten backup's wait (decision #285-9: backup excluded)"
    )
    left = sorted(p.name for p in backups.rglob("*")) if backups.exists() else []
    assert left == [], f"files written while a run was active: {left}"


# ------------------------------------------------------------------ uncontended: still fine


def test_P3_S07_LW04_an_uncontended_writing_command_succeeds_with_the_knob_set(
    env_file: Path,
) -> None:
    """Regression: with nobody holding a lock, `std events apply` with the knob set takes the
    global lock and the applier lock and exits 0 (an empty outbox applies nothing)."""
    rc, out, err, _ = run_capped(["events", "apply"], env_file)
    assert STUB not in out + err, f"`std events apply` is not built yet:\n{(out + err)[-800:]}"
    assert rc == 0, f"`std events apply` exited {rc} with no lock held:\n{(out + err)[-800:]}"
    assert "applied" in out.lower(), f"unexpected output:\n{out[:400]}"
