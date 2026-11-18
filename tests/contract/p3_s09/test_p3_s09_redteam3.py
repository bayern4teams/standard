"""P3-S09 red team round 3: the finding F15 of evidence/P3-S09/REDTEAM.md as locked tests
(40-phase-3.md P3-S09; #122, D20a).

F15 (plan, "Retention", step 3, and "Record the event `ops.backup`"; D20a audit trail): the fix of
F12 records a prune failure as an event only when the failure is an `OSError`. An old backup folder
of the tool whose `SHA256SUMS` is damaged (a byte 0xff: bit rot, not UTF-8) must have the same
outcome as the F12 case: the new backup is on disk and recorded, the prune failure is reported
through the `error` key of an `ops.backup` or `ops.backup_prune` event (the plan names no payload
key; `error` is the key of the F12 fix), the command fails loudly with exit 1 and a one-line error
and no traceback, and retention does not stop: the ordinary old dailies that sort after the damaged
folder are still deleted (else the disk fills while every night fails).

Same world as `test_p3_s09_redteam2.py`. One night is run once and the tests read its outcome.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import dataclass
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
    start_stack,
)
from test_p3_s09_redteam1 import plant

EXIT_ACTIONS = ("ops.backup", "ops.backup_prune")  # the events the plan names for backup and prune


@pytest.fixture(scope="module")
def world(tmp_path_factory: pytest.TempPathFactory) -> Iterator[BWorld]:
    """The compose stack, a fresh stdref with a seeded CIP release and the test's stdwork."""
    root = tmp_path_factory.mktemp("p3s09rt3")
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


@dataclass
class Night:
    rc: int
    text: str
    new_folders: list[Path]
    new_events: list[tuple[str, object]]  # (action, payload) of the events this night wrote
    stale: list[Path]  # ordinary old dailies after the damaged folder
    damaged: Path


@pytest.fixture(scope="module")
def night(world: BWorld, tmp_path_factory: pytest.TempPathFactory) -> Night:
    backups = tmp_path_factory.mktemp("rt3backups") / "backups"
    plant(backups, "20200201-000000", made_by_tool=True)  # first of its month: kept
    damaged = plant(backups, "20200210-000000", made_by_tool=True)
    (damaged / "SHA256SUMS").write_bytes(b"\xff\xfe\x00bad")  # not UTF-8
    stale = [
        plant(backups, "20200220-000000", made_by_tool=True),  # old dailies: prune takes them
        plant(backups, "20200225-000000", made_by_tool=True),
    ]
    before_folders = folders(backups)
    before = {(a, i) for a in EXIT_ACTIONS for i, _ in events(world.work_url, a)}
    rc, text = ops_command(world, "backup", backups)
    new_events = [
        (a, p) for a in EXIT_ACTIONS for i, p in events(world.work_url, a) if (a, i) not in before
    ]
    new_folders = [f for f in folders(backups) if f not in before_folders]
    return Night(rc, text, new_folders, new_events, stale, damaged)


def test_P3_S09_RT3_F15_damaged_sums_still_leave_a_complete_new_backup(night: Night) -> None:
    assert len(night.new_folders) == 1, (
        f"`std ops backup` exit {night.rc} next to an old folder with a damaged SHA256SUMS made "
        f"{len(night.new_folders)} new folders; output:\n{night.text[-800:]}"
    )
    new = night.new_folders[0]
    assert (new / "MANIFEST.json").is_file() and (new / "SHA256SUMS").is_file(), (
        f"the new backup {new.name} is not complete: {sorted(p.name for p in new.iterdir())}"
    )
    recorded = [p for a, p in night.new_events if a == "ops.backup" and new.name in json.dumps(p)]
    assert recorded, (
        f"the new backup {new.name} is complete on disk but no ops.backup event names it: "
        f"new events {night.new_events}; output:\n{night.text[-800:]}"
    )


def test_P3_S09_RT3_F15_the_prune_failure_is_reported_in_an_event_error_key(night: Night) -> None:
    errors = [
        p["error"]
        for _, p in night.new_events
        if isinstance(p, dict) and isinstance(p.get("error"), str) and p["error"]
    ]
    assert errors, (
        f"`std ops backup` exit {night.rc} with a damaged SHA256SUMS in an old folder wrote no "
        f"event with an `error` key: new events {night.new_events}; output:\n{night.text[-800:]}"
    )


def test_P3_S09_RT3_F15_the_command_fails_loudly_without_a_traceback(night: Night) -> None:
    assert "Traceback" not in night.text, (
        "a damaged SHA256SUMS ends in a traceback instead of a one-line error:\n"
        f"{night.text[-800:]}"
    )
    assert night.rc == 1, (
        f"a prune failure after a complete backup must exit 1 (the F12 case): exit {night.rc}; "
        f"output:\n{night.text[-800:]}"
    )


def test_P3_S09_RT3_F15_retention_still_deletes_the_dailies_after_the_damaged_folder(
    night: Night,
) -> None:
    left = [p.name for p in night.stale if p.exists()]
    assert not left, (
        f"old ordinary dailies {left} that sort after the damaged folder {night.damaged.name} "
        f"are still on disk: one damaged SHA256SUMS stops retention for good (exit {night.rc})"
    )
