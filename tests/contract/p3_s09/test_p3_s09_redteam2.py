"""P3-S09 red team round 2: the findings F10, F11 and F12 of evidence/P3-S09/REDTEAM.md as locked
tests (40-phase-3.md P3-S09; #122, D20a).

Same world as `test_p3_s09_redteam1.py` (a compose stack, a fresh stdref and stdwork, few-row test
databases only). Failures are injected with real signals and real file permissions on subprocesses
and folders that a test starts or makes; the code under test has no seam for it.

- F10 (plan, "Global lock": backup takes the exclusive lock with a wait timeout; D20a): a `std ops
  backup` that waits for the exclusive lock and is killed (SIGTERM or SIGKILL, for example by a cron
  `timeout`) must not leave its request queued in Postgres. A queued exclusive request keeps every
  new shared request (every writing command) behind it until the lock timeout (default 3600 s). The
  test holds a shared lock like a running `std run`, kills the waiting backup and asserts that no
  advisory request waits any more and that a new writing command runs.
- F11 (plan, "Retention", step 3, #122): the plan gives no rule for a folder that a killed backup
  left (no `MANIFEST.json`). The test asserts only what cannot be argued: such a folder is never
  the backup that restore-test tests, and `prune` removes it once it is older than the oldest
  complete backup that is kept. The folder is the one a real SIGKILL leaves, not a planted one: a
  folder of someone else (redteam1 F4) must stay, so only the tool can say what its own partial
  folder looks like. The rule itself (age, marker) is an OWNER item.
- F12 (plan, "Record the event `ops.backup`"; D20a audit trail): a prune error must be recorded as
  an event (`ops.backup`, or `ops.backup_prune` that the plan names for the prune), not only end
  in a traceback and exit 1. The plan names no payload key of either event, so the test reads the
  payload as text.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from contract.p3_s05.p3_s05_world import merge_world
from p3_s09_world import (
    BWorld,
    container_ids,
    events,
    folders,
    make_work_db,
    ops_command,
    remove_containers,
    start_holder,
    start_stack,
    stop_holder,
)
from test_p3_s09_redteam1 import backup_ok, plant, popen_std, work_scalar

WAITING_SQL = (
    "SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND NOT granted "
    "AND database = (SELECT oid FROM pg_database WHERE datname = current_database())"
)
EXIT_ACTIONS = ("ops.backup", "ops.backup_prune")  # the events the plan names for backup and prune


@pytest.fixture(scope="module")
def world(tmp_path_factory: pytest.TempPathFactory) -> Iterator[BWorld]:
    """The compose stack, a fresh stdref with a seeded CIP release and the test's stdwork."""
    root = tmp_path_factory.mktemp("p3s09rt2")
    stack, srv = start_stack(root / "env")
    try:
        work_db = make_work_db(srv, root / "work-env")
        with merge_world(srv, work_db, root) as w:
            yield BWorld(w.env, stack.project, w.ref_url, w.work_url)
    finally:
        stack.down()


@pytest.fixture(autouse=True)
def _remove_throwaway_containers() -> Iterator[None]:
    """A test that fails must not leave a throwaway container (label-scoped, B4)."""
    before = container_ids()
    yield
    remove_containers(container_ids() - before)


def close_streams(proc: subprocess.Popen[str]) -> None:
    for stream in (proc.stdout, proc.stderr):
        if stream:
            stream.close()


def kill_group(proc: subprocess.Popen[str], sig: int) -> None:
    """Send `sig` to the process group of `proc` (what a cron `timeout` or an owner's kill does) and
    wait for it."""
    if proc.poll() is None:
        os.killpg(proc.pid, sig)
    proc.wait(timeout=60)
    close_streams(proc)


# --------------------------------------------------------------------------- F10


@pytest.mark.parametrize("sig", [signal.SIGTERM, signal.SIGKILL], ids=["SIGTERM", "SIGKILL"])
def test_P3_S09_RT2_F10_a_killed_waiting_backup_leaves_no_queued_exclusive_request(
    world: BWorld, tmp_path: Path, sig: signal.Signals
) -> None:
    holder = start_holder(world.work_url, tmp_path)  # what a running `std run` holds (shared)
    backup = popen_std(world, ["ops", "backup"], BACKUP_DIR=str(tmp_path / "backups"))
    writer: subprocess.Popen[str] | None = None
    try:
        started = time.monotonic()
        while time.monotonic() - started < 120 and backup.poll() is None:
            if work_scalar(world, WAITING_SQL) >= 1:
                break
            time.sleep(0.25)
        waiting = work_scalar(world, WAITING_SQL)
        assert backup.poll() is None and waiting >= 1, (
            f"the backup did not wait for the exclusive lock (exit {backup.poll()}, waiting "
            f"requests {waiting}): the test needs a waiting backup to kill"
        )
        kill_group(backup, sig)

        started = time.monotonic()
        while time.monotonic() - started < 15 and work_scalar(world, WAITING_SQL) > 0:
            time.sleep(0.25)
        ghost = work_scalar(world, WAITING_SQL)
        assert ghost == 0, (
            f"{ghost} advisory lock request(s) still wait on stdwork 15 s after the waiting "
            f"`std ops backup` was killed with {sig.name}: the dead backup's exclusive request "
            "stays queued and every new writing command waits behind it until lock_timeout "
            "(STD_BACKUP_LOCK_WAIT_S, default 3600 s)"
        )

        writer = popen_std(world, ["events", "apply"])  # a new writing command (shared lock)
        started = time.monotonic()
        while time.monotonic() - started < 60 and writer.poll() is None:
            time.sleep(0.25)
        finished = writer.poll()
        assert finished == 0, (
            f"`std events apply` after the killed backup: exit {finished} (None = still waiting "
            "after 60 s) while only a shared lock is held: a new writer must start at once"
        )
    finally:
        if writer is not None:
            kill_group(writer, signal.SIGKILL)
        kill_group(backup, signal.SIGKILL)
        stop_holder(holder)
        deadline = time.monotonic() + 30  # a ghost gets the lock now and then ends: next test clean
        while time.monotonic() < deadline and work_scalar(world, WAITING_SQL) > 0:
            time.sleep(0.5)


# --------------------------------------------------------------------------- F11


def test_P3_S09_RT2_F11_the_folder_of_a_backup_killed_mid_dump_is_never_tested_and_is_pruned(
    world: BWorld, tmp_path: Path
) -> None:
    backups = tmp_path / "backups"
    complete = backup_ok(world, backups)
    time.sleep(1.1)  # the folder name has a resolution of 1 s
    killed = popen_std(world, ["ops", "backup"], BACKUP_DIR=str(backups))
    started = time.monotonic()
    while time.monotonic() - started < 60 and len(folders(backups)) < 2 and killed.poll() is None:
        time.sleep(0.005)
    kill_group(killed, signal.SIGKILL)
    time.sleep(2)  # the server notices the dead connection

    partial = [f for f in folders(backups) if f != complete]
    assert len(partial) == 1, f"expected the folder of the killed backup, found {partial}"
    assert not (partial[0] / "MANIFEST.json").exists(), (
        "the killed backup finished before the kill: the test needs a backup that was killed "
        "before MANIFEST.json"
    )

    before = events(world.work_url, "ops.restore_test")
    rc, text = ops_command(world, "restore-test", backups)
    after = events(world.work_url, "ops.restore_test")
    assert rc == 0 and len(after) == len(before) + 1, (
        f"restore-test with a partial folder next to a complete backup: exit {rc}, events "
        f"{len(before)} -> {len(after)}:\n{text[-1000:]}"
    )
    blob = json.dumps(after[-1][1])
    assert complete.name in blob and partial[0].name not in blob, (
        f"restore-test must test the newest complete backup {complete.name}, not the partial "
        f"folder {partial[0].name}: {blob[:500]}"
    )

    old = backups / "20200315-000000"  # older than every kept complete backup, not a month's first
    partial[0].rename(old)
    backup_ok(world, backups)
    assert complete.is_dir(), "the complete backup of today was deleted"
    assert not old.exists(), (
        "the folder of a backup killed mid-dump (no MANIFEST.json) is still there after a later "
        f"backup, though it is older than the oldest kept complete backup: prune ignores it, "
        "so every kill leaves a dump on disk for good; folders now "
        f"{[f.name for f in folders(backups)]}"
    )


# --------------------------------------------------------------------------- F12


def test_P3_S09_RT2_F12_a_prune_error_is_recorded_as_an_event(
    world: BWorld, tmp_path: Path
) -> None:
    assert os.geteuid() != 0, "the test needs a user for whom a mode 0500 folder cannot be emptied"
    backups = tmp_path / "backups"
    plant(backups, "20200201-000000", made_by_tool=True)  # first of its month: kept
    stuck = plant(backups, "20200215-000000", made_by_tool=True)  # old daily: prune takes it
    sub = stuck / "sub"
    sub.mkdir()
    (sub / "file").write_text("x", encoding="utf-8")
    sub.chmod(0o500)  # its file cannot be removed
    try:
        before = [e for a in EXIT_ACTIONS for e in events(world.work_url, a)]
        rc, text = ops_command(world, "backup", backups)
        after = [e for a in EXIT_ACTIONS for e in events(world.work_url, a)]
    finally:
        sub.chmod(0o700)
    seen = {i for i, _ in before}
    new = [(i, json.dumps(p)) for i, p in after if i not in seen]
    failed = [p for _, p in new if stuck.name in p or "fail" in p.lower() or "error" in p.lower()]
    assert stuck.exists(), "the test did not make a folder that prune cannot remove"
    assert failed, (
        f"`std ops backup` exit {rc} with a prune error (a folder that cannot be removed) wrote no "
        f"failure event: new ops.backup / ops.backup_prune events {new}; output:\n{text[-800:]}"
    )
