"""Red team probes of P3-S09 round 4 (the F15 fix, not part of the test suite). Prints lines starting with RT:.

Run on the server through srv-test.sh with `-s evidence/P3-S09/redteam/probes/test_rt_s09_round4.py`.
"""

from __future__ import annotations

import json
import os
import sys
import time
from collections.abc import Iterator
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
for extra in (ROOT / "tests", ROOT / "tests" / "contract" / "p3_s09"):
    sys.path.insert(0, str(extra))

import psycopg  # noqa: E402
import pytest  # noqa: E402
from contract.p3_s05.p3_s05_world import merge_world  # noqa: E402
from p3_s09_world import (  # noqa: E402
    BWorld,
    container_ids,
    folders,
    make_work_db,
    ops_command,
    remove_containers,
    start_stack,
)


def rt(msg: str) -> None:
    print("RT: " + msg.replace("\n", " | "), flush=True)


@pytest.fixture(scope="module")
def world(tmp_path_factory: pytest.TempPathFactory) -> Iterator[BWorld]:
    root = tmp_path_factory.mktemp("rts09r4")
    stack, srv = start_stack(root / "env")
    try:
        work_db = make_work_db(srv, root / "work-env")
        with merge_world(srv, work_db, root) as w:
            yield BWorld(w.env, stack.project, w.ref_url, w.work_url)
    finally:
        stack.down()


@pytest.fixture(autouse=True)
def _cleanup() -> Iterator[None]:
    before = container_ids()
    yield
    leaked = container_ids() - before
    if leaked:
        rt(f"CLEANUP removing leaked labelled containers {len(leaked)}")
    remove_containers(leaked)


GOOD = "0" * 64 + "  a.dump\n"


def plant(b: Path, name: str, sums: bytes = GOOD.encode(), files: tuple[str, ...] = ("a.dump",)) -> Path:
    f = b / name
    f.mkdir(parents=True)
    (f / "MANIFEST.json").write_text("{}")
    (f / "SHA256SUMS").write_bytes(sums)
    for n in files:
        (f / n).write_bytes(b"x" * 10)
    return f


def evs(w: BWorld, before: set[int]) -> list[tuple[int, str, dict]]:
    with psycopg.connect(w.work_url, autocommit=True) as c:
        rows = c.execute(
            "SELECT event_id, action, payload FROM work.decision_event "
            "WHERE action IN ('ops.backup','ops.backup_prune','ops.restore_test') ORDER BY event_id"
        ).fetchall()
    return [r for r in rows if r[0] not in before]


def seen(w: BWorld) -> set[int]:
    with psycopg.connect(w.work_url, autocommit=True) as c:
        return {r[0] for r in c.execute("SELECT event_id FROM work.decision_event").fetchall()}


def names(b: Path) -> list[str]:
    return sorted(p.name for p in b.iterdir())


def show(tag: str, w: BWorld, before: set[int], rc: int, text: str) -> None:
    for i, a, p in evs(w, before):
        if a == "ops.backup":
            rt(f"{tag} event {i} {a}: folder={p['folder']} files={[f['name'] for f in p['files']]}")
        elif a == "ops.backup_prune":
            rt(f"{tag} event {i} {a}: deleted={[d['folder'] for d in p['deleted']]} error={p.get('error')!r}")
        else:
            rt(f"{tag} event {i} {a}: ok={p['ok']} backup={p['backup']} problems={p['problems']}")
    rt(f"{tag} rc={rc} tail={text.strip()[-330:]!r}")


# (a) damaged SHA256SUMS + ordinary old daily + kept first-of-month, two nights, then restore-test (e)
def test_a_damaged_with_daily_and_monthly_two_nights(world, tmp_path):
    b = tmp_path / "b-a"
    plant(b, "20200201-000000")                                 # first of month: kept
    plant(b, "20200205-000000")                                 # ordinary old daily, sorts BEFORE the damaged one
    bad = plant(b, "20200215-000000", sums=b"\xff\xfe\x00bad")  # damaged
    plant(b, "20200220-000000")                                 # ordinary old daily, sorts AFTER
    plant(b, "20200301-000000")                                 # first of next month: kept
    plant(b, "20200302-000000")                                 # old daily
    before = seen(world)
    time.sleep(1.1)
    rc, text = ops_command(world, "backup", b)
    show("A night1", world, before, rc, text)
    rt(f"A night1 entries={names(b)}")
    rt(f"A night1 damaged kept={bad.exists()} untouched={(bad / 'SHA256SUMS').read_bytes() == b'\xff\xfe\x00bad'} dump kept={(bad / 'a.dump').exists()}")
    new = [f for f in folders(b) if not f.name.startswith("2020")]
    rt(f"A night1 new folder complete: {[(f.name, sorted(x.name for x in f.iterdir())) for f in new]}")
    before = seen(world)
    time.sleep(1.1)
    rc, text = ops_command(world, "backup", b)
    show("A night2", world, before, rc, text)
    rt(f"A night2 entries={names(b)}")
    before = seen(world)
    rc, text = ops_command(world, "restore-test", b)
    show("A restore-test", world, before, rc, text)


# (b) damaged SHA256SUMS in a kept folder: a daily of the last 7 days; and in the newest folder for restore-test
def test_b_damaged_in_kept_and_newest_folder(world, tmp_path):
    b = tmp_path / "b-b"
    yday = f"{date.today() - timedelta(days=1):%Y%m%d}-120000"
    kept = plant(b, yday, sums=b"\xff\xfe")
    plant(b, "20200301-000000")
    plant(b, "20200315-000000")
    before = seen(world)
    time.sleep(1.1)
    rc, text = ops_command(world, "backup", b)
    show("B kept-daily-damaged night1", world, before, rc, text)
    rt(f"B kept damaged still there={kept.exists()} entries={names(b)}")
    rc, text = ops_command(world, "restore-test", b)
    rt(f"B restore-test after (newest = new backup) rc={rc} tail={text.strip()[-150:]!r}")
    # the newest folder itself damaged afterwards (bit rot of SHA256SUMS), then restore-test and a backup
    newest = folders(b)[-1]
    (newest / "SHA256SUMS").write_bytes(b"\xff\xfe")
    before = seen(world)
    rc, text = ops_command(world, "restore-test", b)
    show("B restore-test newest damaged", world, before, rc, text)
    before = seen(world)
    time.sleep(1.1)
    rc, text = ops_command(world, "backup", b)
    show("B backup with newest damaged", world, before, rc, text)
    rt(f"B entries={names(b)}")
    before = seen(world)
    rc, text = ops_command(world, "restore-test", b)
    show("B restore-test after new backup", world, before, rc, text)


# (c) several damaged folders, mixed causes, a good one between; then an unreadable SHA256SUMS (mode 000)
def test_c_several_damaged(world, tmp_path):
    b = tmp_path / "b-c"
    plant(b, "20200101-000000")
    d1 = plant(b, "20200110-000000", sums=b"\xff")
    plant(b, "20200111-000000")
    d2 = plant(b, "20200112-000000", sums=b"abc \xc3\x28 def")   # invalid UTF-8 sequence
    plant(b, "20200113-000000", sums=b"")                        # empty SHA256SUMS: valid, deleted
    d3 = plant(b, "20200114-000000", sums=("a" * 64 + "  caf\xe9.dump\n").encode("latin-1"))
    plant(b, "20200115-000000")
    before = seen(world)
    time.sleep(1.1)
    rc, text = ops_command(world, "backup", b)
    show("C several", world, before, rc, text)
    rt(f"C kept damaged={[d.exists() for d in (d1, d2, d3)]} entries={names(b)}")
    # unreadable (mode 000) SHA256SUMS in the middle: does the loop stop and strand the later folders?
    assert os.geteuid() != 0
    b2 = tmp_path / "b-c2"
    plant(b2, "20200101-000000")
    plant(b2, "20200110-000000")
    u = plant(b2, "20200111-000000")
    (u / "SHA256SUMS").chmod(0)
    plant(b2, "20200112-000000")
    plant(b2, "20200113-000000")
    before = seen(world)
    try:
        time.sleep(1.1)
        rc, text = ops_command(world, "backup", b2)
    finally:
        (u / "SHA256SUMS").chmod(0o600)
    show("C unreadable sums", world, before, rc, text)
    rt(f"C unreadable entries={names(b2)}")


# (d) half-failed prune: a damaged folder (kept, message collected) and then a stuck folder (rmtree error aborts)
def test_d_damaged_then_stuck(world, tmp_path):
    assert os.geteuid() != 0
    b = tmp_path / "b-d"
    plant(b, "20200101-000000")
    plant(b, "20200110-000000", sums=b"\xff")           # damaged, sorts first
    stuck = plant(b, "20200115-000000")
    sub = stuck / "m_sub"
    sub.mkdir()
    (sub / "f").write_text("x")
    sub.chmod(0o500)
    plant(b, "20200120-000000")                          # after the stuck one
    before = seen(world)
    try:
        time.sleep(1.1)
        rc, text = ops_command(world, "backup", b)
    finally:
        sub.chmod(0o700)
    show("D damaged+stuck", world, before, rc, text)
    rt(f"D entries={names(b)} stuck entries={sorted(x.name for x in stuck.iterdir()) if stuck.exists() else None}")
    # next night
    before = seen(world)
    time.sleep(1.1)
    rc, text = ops_command(world, "backup", b)
    show("D night2", world, before, rc, text)
    rt(f"D night2 entries={names(b)}")
