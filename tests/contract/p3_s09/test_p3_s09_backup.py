"""P3-S09 contract tests T01 to T04 (40-phase-3.md P3-S09, backups and restore test; #122), and
the checks that the plan lists one by one (the pruning of old backups, a count mismatch).

The world is a real compose stack of `docker/refdb/` (`p3_s09_world`), a fresh stdref (a CIP release
of a few rows, `p3_s05_world.merge_world`) and the test's own stdwork in it. Each test has its own
`BACKUP_DIR` in its temporary folder. The commands run as real processes. Their result is read from
the exit code, the files of the backup folder, the events, and `docker` (D1). Expected values come
from the plan and from the test's own calculation from its input (L2): SHA-256 of the dump files,
the counts of every table, the kept set of the retention.

Only small test databases are dumped; the reference database of the owner is never touched.
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Iterator
from datetime import date, timedelta
from pathlib import Path

import pytest
from contract.p3_s05.p3_s05_world import merge_world
from contract.p3_s08.p3_s08_world import numbers
from p3_s09_world import (
    BWorld,
    bare_unique,
    bump,
    container_ids,
    events,
    folders,
    label_actions,
    live_counts,
    make_work_db,
    manifest_misses,
    ops_command,
    remove_containers,
    rewrite_sums,
    sha256_of,
    start_holder,
    start_stack,
    stop_holder,
    sums,
)
from support import gen
from support.cli import run_std


@pytest.fixture(scope="module")
def world(tmp_path_factory: pytest.TempPathFactory) -> Iterator[BWorld]:
    """The compose stack, a fresh stdref with a seeded CIP release and the test's stdwork."""
    root = tmp_path_factory.mktemp("p3s09")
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


def backup_ok(w: BWorld, backups: Path) -> Path:
    """`std ops backup` that must exit 0 and make one new folder; returns that folder."""
    before = folders(backups)
    rc, text = ops_command(w, "backup", backups)
    assert rc == 0, f"`std ops backup` exited {rc}:\n{text[-2000:]}"
    new = [f for f in folders(backups) if f not in before]
    assert len(new) == 1, f"folders before {before}, after {folders(backups)}: expected one new"
    return new[0]


def normalized(text: str) -> str:
    return re.sub(r"[-_ ]", "", text.lower())


# --------------------------------------------------------------------------- T01


def test_P3_S09_T01_a_backup_waits_and_exits_6_while_a_run_holds_the_lock_then_succeeds(
    world: BWorld, tmp_path: Path
) -> None:
    backups = tmp_path / "backups"
    holder = start_holder(world.work_url, tmp_path)
    try:
        start = time.monotonic()
        rc, text = ops_command(world, "backup", backups, STD_BACKUP_LOCK_WAIT_S="5")
        waited = time.monotonic() - start
    finally:
        stop_holder(holder)
    assert rc == 6, f"`std ops backup` with a run active exited {rc}, expected 6:\n{text[-1500:]}"
    assert "a run is active; backup skipped" in text, f"message missing:\n{text[-1500:]}"
    assert waited >= 4, f"the backup gave up after {waited:.1f} s; STD_BACKUP_LOCK_WAIT_S is 5"
    left = sorted(p.name for p in backups.rglob("*")) if backups.exists() else []
    assert left == [], f"files written while a run was active: {left}"

    # The run has ended: the backup succeeds.
    names = (world.ref_name, world.work_name)
    counts = {
        world.ref_name: live_counts(world.ref_url),
        world.work_name: live_counts(world.work_url),
    }
    before = events(world.work_url, "ops.backup")
    folder = backup_ok(world, backups)

    assert re.fullmatch(r"\d{8}-\d{6}", folder.name), f"folder name {folder.name!r}"
    present = {p.name for p in folder.iterdir()}
    wanted = {f"{n}.dump" for n in names} | {"SHA256SUMS", "MANIFEST.json"}
    assert wanted <= present, f"{folder.name} has {sorted(present)}, expected {sorted(wanted)}"
    listed = sums(folder)
    for name in names:
        dump = folder / f"{name}.dump"
        assert dump.read_bytes()[:5] == b"PGDMP", f"{dump.name} is not a pg_dump -Fc file"
        assert listed.get(dump.name) == sha256_of(dump), f"SHA256SUMS line of {dump.name}: {listed}"
    manifest = json.loads((folder / "MANIFEST.json").read_text(encoding="utf-8"))
    missing = manifest_misses(manifest, counts)
    assert missing == [], f"MANIFEST.json does not hold the count of every table: {missing[:8]}"
    after = events(world.work_url, "ops.backup")
    assert after[: len(before)] == before and len(after) == len(before) + 1, (
        f"events ops.backup before {[e for e, _ in before]}, after {[e for e, _ in after]}; "
        "expected exactly one new event"
    )


# --------------------------------------------------------------------------- T02


def test_P3_S09_T02_restore_test_matches_the_counts_and_removes_its_container(
    world: BWorld, tmp_path: Path
) -> None:
    precondition = run_std(["ops", "orphan-check"], world.env)
    assert precondition.returncode == 0, (
        f"the world is not clean before the backup:\n{precondition.stdout[-1000:]}"
    )
    backups = tmp_path / "backups"
    backup_ok(world, backups)
    before = events(world.work_url, "ops.restore_test")
    since = int(time.time())
    rc, text = ops_command(world, "restore-test", backups)
    actions = label_actions(since)
    assert rc == 0, f"`std ops restore-test` exited {rc}:\n{text[-2000:]}"
    after = events(world.work_url, "ops.restore_test")
    assert after[: len(before)] == before and len(after) == len(before) + 1, (
        f"events ops.restore_test before {[e for e, _ in before]}, after {[e for e, _ in after]}; "
        "expected exactly one new event"
    )
    assert {"create", "destroy"} <= actions, (
        f"docker events of containers labelled std.restore-test=1: {sorted(actions)}; "
        "expected a throwaway container that was made and removed"
    )
    assert container_ids() == set(), f"containers with the label remain: {sorted(container_ids())}"


def test_P3_S09_T02a_a_count_that_differs_from_the_manifest_fails_the_restore_test(
    world: BWorld, tmp_path: Path
) -> None:
    backups = tmp_path / "backups"
    folder = backup_ok(world, backups)
    counts = {
        world.ref_name: live_counts(world.ref_url),
        world.work_name: live_counts(world.work_url),
    }
    manifest = json.loads((folder / "MANIFEST.json").read_text(encoding="utf-8"))
    assert counts[world.ref_name]["ref.entity"] > 0, "the world has no entity"
    bump(manifest, "ref.entity", bare_unique(counts)["ref.entity"])
    (folder / "MANIFEST.json").write_text(json.dumps(manifest), encoding="utf-8")
    rewrite_sums(folder)  # so that the failure cannot be a SHA-256 mismatch of MANIFEST.json
    before = events(world.work_url, "ops.restore_test")
    rc, text = ops_command(world, "restore-test", backups)
    assert rc != 0, (
        f"`std ops restore-test` exited 0 with a wrong count in MANIFEST.json:\n{text[-1500:]}"
    )
    assert "sha256mismatch" not in normalized(text), f"failed for the wrong reason:\n{text[-1500:]}"
    after = events(world.work_url, "ops.restore_test")
    assert after[: len(before)] == before and len(after) == len(before) + 1, (
        f"events ops.restore_test before {[e for e, _ in before]}, after {[e for e, _ in after]}; "
        "expected the failed test to be recorded as one event"
    )
    assert container_ids() == set(), f"containers with the label remain: {sorted(container_ids())}"


# --------------------------------------------------------------------------- T03


def test_P3_S09_T03_retention_keeps_the_last_7_days_and_the_first_backup_of_each_month() -> None:
    from standard.ops import backup

    today = date(2026, 11, 18)
    # Two backups a day for 91 days (Aug 20 to Nov 18: today and the 90 days before). The plan says
    # "the last 7 days" and not whether the day 7 days back counts: that day has no backup here (an
    # owner item), and neither have Sep 1 and Sep 2, so that the first backup of September is on
    # Sep 3.
    skipped = {today - timedelta(days=7), date(2026, 9, 1), date(2026, 9, 2)}
    days = [today - timedelta(days=i) for i in range(91)]
    names = [f"{d:%Y%m%d}-{t}" for d in days if d not in skipped for t in ("030000", "150000")]
    gen.rng("p3_s09_t03").shuffle(names)  # a directory listing has no order

    last_7_days = {n for n in names if n[:8] >= f"{today - timedelta(days=6):%Y%m%d}"}
    first_of_month = {min(n for n in names if n[:6] == month) for month in {n[:6] for n in names}}
    expected = last_7_days | first_of_month

    kept = backup.retention(names, today)
    assert set(kept) == expected, (
        f"kept but not expected: {sorted(set(kept) - expected)}; "
        f"expected but not kept: {sorted(expected - set(kept))}"
    )
    assert set(backup.retention(sorted(names), today)) == expected  # pure: same input, same set
    assert {"20260820-030000", "20260903-030000", "20261001-030000", "20261101-030000"} <= set(kept)
    assert not {"20261001-150000", "20260920-030000", "20261110-150000"} & set(kept)


# --------------------------------------------------------------------------- pruning


def plant_backup(w: BWorld, backups: Path, name: str) -> tuple[list[int], int]:
    """An old backup folder with a dump per database, SHA256SUMS and MANIFEST.json, made by the
    test. Returns the sizes of the dumps and the folder's whole size."""
    folder = backups / name
    folder.mkdir(parents=True)
    rng = gen.rng(f"p3_s09_plant_{name}")
    sizes = []
    for db in (w.ref_name, w.work_name):
        data = rng.randbytes(300 + rng.randrange(200))
        (folder / f"{db}.dump").write_bytes(data)
        sizes.append(len(data))
    (folder / "MANIFEST.json").write_text("{}", encoding="utf-8")
    lines = [f"{sha256_of(p)}  {p.name}" for p in sorted(folder.glob("*.dump"))]
    (folder / "SHA256SUMS").write_text("\n".join(lines) + "\n", encoding="utf-8")
    total = sum(p.stat().st_size for p in folder.iterdir())
    return sizes, total


def test_P3_S09_T03a_the_command_prunes_old_dailies_and_lists_each_deletion(
    world: BWorld, tmp_path: Path
) -> None:
    backups = tmp_path / "backups"
    recent = f"{date.today() - timedelta(days=3):%Y%m%d}-030000"
    keep = [
        "20260301-030000",
        "20260401-030000",
        recent,
    ]  # first of March, first of April, last 7 days
    drop = ["20260302-030000", "20260315-030000", "20260410-030000"]  # older dailies
    planted = {n: plant_backup(world, backups, n) for n in [*keep, *drop]}
    shas = {n: {p.name: sha256_of(p) for p in (backups / n).glob("*.dump")} for n in drop}
    before = events(world.work_url, "ops.backup_prune")

    new = backup_ok(world, backups)

    left = {f.name for f in folders(backups)}
    assert left == {*keep, new.name}, f"folders after the backup: {sorted(left)}"
    made = events(world.work_url, "ops.backup_prune")
    assert made[: len(before)] == before and len(made) > len(before), (
        "the backup deleted old folders but recorded no new ops.backup_prune event"
    )
    payloads = [p for _, p in made[len(before) :]]
    blob = json.dumps(payloads)
    nums: set[int] = set().union(*(numbers(p) for p in payloads))
    for name in drop:
        sizes, total = planted[name]
        assert name in blob, f"the deleted folder {name} is not listed in {blob[:800]}"
        for file_name, sha in shas[name].items():
            assert sha in blob, f"the SHA-256 of {name}/{file_name} is not listed in {blob[:800]}"
        assert all(s in nums for s in sizes) or total in nums, (
            f"neither the sizes {sizes} of the dumps of {name} nor its total {total} are listed: "
            f"{sorted(nums)[:20]}"
        )
    for name in keep:
        assert name not in blob, f"the kept folder {name} is listed as deleted"


# --------------------------------------------------------------------------- T04


def test_P3_S09_T04_a_corrupted_dump_fails_the_restore_test_with_a_sha256_mismatch(
    world: BWorld, tmp_path: Path
) -> None:
    backups = tmp_path / "backups"
    folder = backup_ok(world, backups)
    dump = folder / f"{world.work_name}.dump"
    data = bytearray(dump.read_bytes())
    data[len(data) // 2] ^= 0x01  # one byte flipped, the size is the same
    dump.write_bytes(bytes(data))
    since = int(time.time())
    rc, text = ops_command(world, "restore-test", backups)
    actions = label_actions(since)
    assert rc != 0, f"`std ops restore-test` exited 0 with a corrupted dump:\n{text[-1500:]}"
    norm = normalized(text)
    assert "sha256" in norm and "mismatch" in norm, f"expected a SHA-256 mismatch:\n{text[-1500:]}"
    assert "create" not in actions, (
        f"a throwaway container was made ({sorted(actions)}); the check must come before restoring"
    )
