"""P3-S09 red team round 1: the findings F1 to F6 of evidence/P3-S09/REDTEAM.md as locked tests
(40-phase-3.md P3-S09; #122, D20a).

Same world as `test_p3_s09_backup.py`: a compose stack of a copy of `docker/refdb/`, a fresh stdref
and the test's own stdwork, small test databases only. Failures are injected with real signals and
real locks on subprocesses that a test starts; the code under test has no seam for it.

- F1 (plan, "Global lock": every writing command holds `pg_advisory_lock_shared(hashtext(
  'std.global'))` on stdwork for its duration; backup takes the exclusive lock): a writing command
  waits while the exclusive lock is held. The plan's list has more writing commands than a test can
  run cheaply (`run`, `review pull`, `writeback`, `release`, `entity`); the two that run on the
  world without a source database are tested: `events apply`, `refdata seed`.
- F2: a backup killed mid-way leaves a folder; `restore-test` must still test the newest COMPLETE
  backup, or report the failure with an event; it must not crash with a traceback and no event.
- F3: a `restore-test` killed with SIGKILL leaves its labelled container; the next run removes it
  (plan restore-test step 5, "Remove the container (label-scoped)").
- F4: `prune` deletes only folders that the tool made (they hold `MANIFEST.json`), and a symlink
  named like a backup folder neither stops the command nor is followed.
- F5: the dumps hold personal data: no permission bit for "other" under umask 022.
- F6: the orphan-check of the restored pair (plan T02, restore-test step 4): a real orphan in the
  source makes `restore-test` exit non-zero and say so.

The plan names no payload key of `ops.restore_test`; the tests read the event as text (owner item 5
of evidence/P3-S09/progress.md).
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path

import psycopg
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
    start_stack,
)
from support.cli import REPO, child_env, run_std

EXCLUSIVE_HOLDER = """\
import sys

import psycopg

conn = psycopg.connect(sys.argv[1], autocommit=True)
conn.execute("SELECT pg_advisory_lock(hashtext('std.global'))")
print("locked", flush=True)
sys.stdin.read()
"""  # what `std ops backup` holds while it dumps (plan, "Global lock"), without the dump
ORPHAN_ID = 9200001


@pytest.fixture(scope="module")
def world(tmp_path_factory: pytest.TempPathFactory) -> Iterator[BWorld]:
    """The compose stack, a fresh stdref with a seeded CIP release and the test's stdwork."""
    root = tmp_path_factory.mktemp("p3s09rt1")
    stack, srv = start_stack(root / "env")
    try:
        work_db = make_work_db(srv, root / "work-env")
        with merge_world(srv, work_db, root) as w:
            yield BWorld(w.env, stack.project, w.ref_url, w.work_url)
    finally:
        stack.down()


@pytest.fixture(autouse=True)
def _remove_throwaway_containers() -> Iterator[None]:
    """A test that fails must not leave a throwaway container: remove the labelled containers that
    the test made (label-scoped, B4)."""
    before = container_ids()
    yield
    remove_containers(container_ids() - before)


def popen_std(w: BWorld, args: list[str], **env: str) -> subprocess.Popen[str]:
    """`std <args>` in the world's folder as its own process group (a test kills the group)."""
    return subprocess.Popen(
        ["uv", "run", "--frozen", "--project", str(REPO), "std", *args],
        cwd=w.env.parent,
        env=child_env({"COMPOSE_PROJECT_NAME": w.project, **env}),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )


def backup_ok(w: BWorld, backups: Path) -> Path:
    """`std ops backup` that must exit 0 and make one new folder; returns that folder."""
    before = folders(backups)
    rc, text = ops_command(w, "backup", backups)
    assert rc == 0, f"`std ops backup` exited {rc}:\n{text[-2000:]}"
    new = [f for f in folders(backups) if f not in before]
    assert len(new) == 1, f"folders before {before}, after {folders(backups)}: expected one new"
    return new[0]


def work_scalar(w: BWorld, query: str) -> int:
    with psycopg.connect(w.work_url, autocommit=True) as conn:
        row = conn.execute(query).fetchone()
    assert row is not None
    return int(row[0])


# --------------------------------------------------------------------------- F1


@pytest.mark.parametrize("command", [["events", "apply"], ["refdata", "seed"]])
def test_P3_S09_RT1_F1_a_writing_command_waits_while_the_exclusive_global_lock_is_held(
    world: BWorld, tmp_path: Path, command: list[str]
) -> None:
    name = " ".join(command)
    free = run_std(command, world.env, timeout=900)
    assert free.returncode == 0, f"`std {name}` on a free world exited {free.returncode}:\n" + (
        free.stdout[-800:] + free.stderr[-800:]
    )

    script = tmp_path / "hold_exclusive.py"
    script.write_text(EXCLUSIVE_HOLDER, encoding="utf-8")
    holder = subprocess.Popen(
        [sys.executable, str(script), world.work_url],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    assert holder.stdout is not None and holder.stdin is not None
    assert holder.stdout.readline().strip() == "locked", "the lock holder did not start"
    writer = popen_std(world, command)
    try:
        started = time.monotonic()
        while time.monotonic() - started < 10 and writer.poll() is None:
            time.sleep(0.25)
        waiting = work_scalar(
            world,
            "SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND NOT granted "
            "AND database = (SELECT oid FROM pg_database WHERE datname = current_database())",
        )
        finished = writer.poll()
        assert finished is None, (
            f"`std {name}` finished (exit {finished}) within 10 s while the exclusive global lock "
            "was held: a writing command must hold pg_advisory_lock_shared(hashtext('std.global'))"
        )
        assert waiting >= 1, "the writing command is running but waits on no advisory lock"
    finally:
        holder.stdin.close()
        holder.wait(timeout=60)
        try:
            writer.wait(timeout=120)
        except subprocess.TimeoutExpired:
            os.killpg(writer.pid, signal.SIGKILL)
            writer.wait()
        for stream in (holder.stdout, holder.stderr, writer.stdout, writer.stderr):
            if stream:
                stream.close()
    assert writer.returncode == 0, f"`std {name}` exited {writer.returncode} after the lock ended"


# --------------------------------------------------------------------------- F2


def test_P3_S09_RT1_F2_a_backup_killed_mid_way_does_not_become_the_backup_that_is_tested(
    world: BWorld, tmp_path: Path
) -> None:
    backups = tmp_path / "backups"
    backup_ok(world, backups)
    time.sleep(1.1)  # the folder name has a resolution of 1 s
    killed = popen_std(world, ["ops", "backup"], BACKUP_DIR=str(backups))
    started = time.monotonic()
    while time.monotonic() - started < 60 and len(folders(backups)) < 2 and killed.poll() is None:
        time.sleep(0.01)
    if killed.poll() is None:
        os.killpg(killed.pid, signal.SIGTERM)
    killed.wait(timeout=60)
    for stream in (killed.stdout, killed.stderr):
        if stream:
            stream.close()
    time.sleep(2)  # the server notices the dead connection

    complete = [f for f in folders(backups) if (f / "SHA256SUMS").is_file()]
    assert complete, f"no complete backup left: {[f.name for f in folders(backups)]}"
    before = events(world.work_url, "ops.restore_test")
    rc, text = ops_command(world, "restore-test", backups)
    after = events(world.work_url, "ops.restore_test")
    assert "Traceback" not in text, f"`std ops restore-test` crashed:\n{text[-1500:]}"
    assert after[: len(before)] == before and len(after) == len(before) + 1, (
        f"events ops.restore_test before {[e for e, _ in before]}, after {[e for e, _ in after]}; "
        f"expected one event (folders {[f.name for f in folders(backups)]}); output:\n{text[-800:]}"
    )
    blob = json.dumps(after[-1][1])
    if rc == 0:
        assert complete[-1].name in blob, (
            f"restore-test passed but the event does not name the newest complete backup "
            f"{complete[-1].name}: {blob[:500]}"
        )


# --------------------------------------------------------------------------- F3


def test_P3_S09_RT1_F3_a_restore_test_killed_with_sigkill_leaves_no_container_for_good(
    world: BWorld, tmp_path: Path
) -> None:
    backups = tmp_path / "backups"
    backup_ok(world, backups)
    killed = popen_std(world, ["ops", "restore-test"], BACKUP_DIR=str(backups))
    started = time.monotonic()
    while time.monotonic() - started < 120 and not container_ids() and killed.poll() is None:
        time.sleep(0.05)
    time.sleep(1)
    if killed.poll() is None:
        os.killpg(killed.pid, signal.SIGKILL)
    killed.wait(timeout=60)
    for stream in (killed.stdout, killed.stderr):
        if stream:
            stream.close()
    leaked = container_ids()
    assert leaked, "the killed restore-test left no labelled container: the kill came too late"

    rc, text = ops_command(world, "restore-test", backups)
    assert rc == 0, f"`std ops restore-test` after the kill exited {rc}:\n{text[-1500:]}"
    left = container_ids() & leaked
    assert left == set(), (
        f"the labelled container(s) of the killed run are still there after a later run: "
        f"{sorted(left)}"
    )


# --------------------------------------------------------------------------- F4


def plant(backups: Path, name: str, *, made_by_tool: bool) -> Path:
    """A folder named like a backup. The tool's own folders hold SHA256SUMS and MANIFEST.json."""
    folder = backups / name
    folder.mkdir(parents=True)
    (folder / "holiday.jpg").write_bytes(b"not a backup")
    if made_by_tool:
        (folder / "MANIFEST.json").write_text("{}", encoding="utf-8")
        (folder / "SHA256SUMS").write_text("", encoding="utf-8")
    return folder


def test_P3_S09_RT1_F4_prune_deletes_only_folders_that_the_tool_made(
    world: BWorld, tmp_path: Path
) -> None:
    backups = tmp_path / "backups"
    first = plant(backups, "20200101-030000", made_by_tool=True)  # first of the month: kept
    foreign = plant(backups, "20200102-120000", made_by_tool=False)  # a folder of someone else
    old = plant(backups, "20200103-030000", made_by_tool=True)  # an old daily of the tool
    backup_ok(world, backups)
    assert first.is_dir(), "the first backup of its month was deleted"
    assert (foreign / "holiday.jpg").read_bytes() == b"not a backup", (
        "prune deleted a folder named like a backup that holds no MANIFEST.json "
        "(not made by `std ops backup`)"
    )
    assert not old.exists(), "prune no longer deletes the old daily backups of the tool"


def test_P3_S09_RT1_F4_a_symlink_named_like_a_backup_is_neither_followed_nor_fatal(
    world: BWorld, tmp_path: Path
) -> None:
    backups = tmp_path / "backups"
    plant(backups, "20200101-030000", made_by_tool=True)  # first of its month, so it is kept
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "precious").write_text("keep", encoding="utf-8")
    (backups / "20200102-000000").symlink_to(outside, target_is_directory=True)
    before = events(world.work_url, "ops.backup")
    rc, text = ops_command(world, "backup", backups)
    assert rc == 0, (
        f"`std ops backup` with a symlink named like a backup exited {rc}:\n{text[-1200:]}"
    )
    after = events(world.work_url, "ops.backup")
    assert after[: len(before)] == before and len(after) == len(before) + 1, (
        f"events ops.backup before {[e for e, _ in before]}, after {[e for e, _ in after]}: the "
        "backup is on disk, so its event must be recorded"
    )
    assert (outside / "precious").read_text(encoding="utf-8") == "keep", "the symlink was followed"


# --------------------------------------------------------------------------- F5


def test_P3_S09_RT1_F5_dumps_are_not_readable_by_other_users_under_umask_022(
    world: BWorld, tmp_path: Path
) -> None:
    backups = tmp_path / "backups"
    old_umask = os.umask(0o022)
    try:
        folder = backup_ok(world, backups)
    finally:
        os.umask(old_umask)
    modes = {p.name: p.stat().st_mode & 0o777 for p in [folder, *sorted(folder.iterdir())]}
    open_to_other = {n: oct(m) for n, m in modes.items() if m & 0o007}
    assert len(modes) >= 5, f"expected the folder and 4 files, found {sorted(modes)}"
    assert open_to_other == {}, (
        f"permission bits for 'other' (dumps hold personal data): {open_to_other}"
    )


# --------------------------------------------------------------------------- F6


def test_P3_S09_RT1_F6_an_orphan_in_the_source_fails_the_restore_test_through_the_orphan_check(
    world: BWorld, tmp_path: Path
) -> None:
    with psycopg.connect(world.ref_url, autocommit=True) as conn:
        conn.execute("INSERT INTO ref.applied_event (event_id) VALUES (%s)", [ORPHAN_ID])
    try:
        backups = tmp_path / "backups"
        backup_ok(world, backups)
        before = events(world.work_url, "ops.restore_test")
        rc, text = ops_command(world, "restore-test", backups)
        after = events(world.work_url, "ops.restore_test")
    finally:
        with psycopg.connect(world.ref_url, autocommit=True) as conn:
            conn.execute("DELETE FROM ref.applied_event WHERE event_id = %s", [ORPHAN_ID])
    assert rc != 0, (
        f"`std ops restore-test` exited 0 on a restored pair with an orphan (ref.applied_event "
        f"{ORPHAN_ID} has no decision_event): the orphan-check is not run:\n{text[-1500:]}"
    )
    assert "orphan" in text.lower(), f"the failure does not name the orphan-check:\n{text[-1500:]}"
    assert "row count differs" not in text and "sha-256" not in text.lower(), (
        f"failed for another reason than the orphan:\n{text[-1500:]}"
    )
    assert after[: len(before)] == before and len(after) == len(before) + 1, (
        f"events ops.restore_test before {[e for e, _ in before]}, after {[e for e, _ in after]}; "
        "expected the failed test to be recorded as one event"
    )
    assert container_ids() == set(), f"containers with the label remain: {sorted(container_ids())}"
