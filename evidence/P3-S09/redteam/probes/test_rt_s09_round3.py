"""Red team probes of P3-S09 round 3 (not part of the test suite). Prints lines starting with RT:.

Run on the server through srv-test.sh with `-s evidence/P3-S09/redteam/probes/test_rt_s09_round3.py`.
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

ROOT = Path(__file__).resolve().parents[4]
for extra in (ROOT / "tests", ROOT / "tests" / "contract" / "p3_s09"):
    sys.path.insert(0, str(extra))

import psycopg  # noqa: E402
import pytest  # noqa: E402
from contract.p3_s05.p3_s05_world import merge_world  # noqa: E402
from p3_s09_world import (  # noqa: E402
    BWorld,
    container_ids,
    events,
    folders,
    make_work_db,
    ops_command,
    remove_containers,
    start_stack,
)
from support.cli import REPO, child_env  # noqa: E402

HOLD = """\
import sys

import psycopg

conn = psycopg.connect(sys.argv[1], autocommit=True)
conn.execute("SELECT pg_advisory_lock_shared(hashtext('std.global'))")
print("locked", flush=True)
sys.stdin.read()
"""
WAITING_SQL = (
    "SELECT count(*) FROM pg_locks WHERE locktype='advisory' AND NOT granted "
    "AND database=(SELECT oid FROM pg_database WHERE datname=current_database())"
)
LOCKS_SQL = (
    "SELECT mode, granted FROM pg_locks WHERE locktype='advisory' "
    "AND database=(SELECT oid FROM pg_database WHERE datname=current_database())"
)


def rt(msg: str) -> None:
    print("RT: " + msg.replace("\n", " | "), flush=True)


@pytest.fixture(scope="module")
def world(tmp_path_factory: pytest.TempPathFactory) -> Iterator[BWorld]:
    root = tmp_path_factory.mktemp("rts09r3")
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


def popen_std(w: BWorld, args: list[str], **env: str) -> subprocess.Popen[str]:
    return subprocess.Popen(
        ["uv", "run", "--frozen", "--project", str(REPO), "std", *args],
        cwd=w.env.parent,
        env=child_env({"COMPOSE_PROJECT_NAME": w.project, **env}),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )


def holder(w: BWorld, tmp: Path) -> subprocess.Popen[str]:
    script = tmp / "hold.py"
    script.write_text(HOLD, encoding="utf-8")
    p = subprocess.Popen(
        [sys.executable, str(script), w.work_url],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    assert p.stdout.readline().strip() == "locked"
    return p


def release(p: subprocess.Popen[str]) -> None:
    p.stdin.close()
    p.wait(timeout=60)


def scalar(w: BWorld, q: str) -> int:
    with psycopg.connect(w.work_url, autocommit=True) as c:
        return int(c.execute(q).fetchone()[0])


def lockrows(w: BWorld) -> list[tuple[str, bool]]:
    with psycopg.connect(w.work_url, autocommit=True) as c:
        return sorted(c.execute(LOCKS_SQL).fetchall())


def settle(p: subprocess.Popen[str], t: float = 40):
    try:
        out, err = p.communicate(timeout=t)
    except subprocess.TimeoutExpired:
        os.killpg(p.pid, signal.SIGKILL)
        out, err = p.communicate()
        return "TIMEOUT", out, err
    return p.returncode, out, err


def wait_waiting(w: BWorld, n: int, t: float = 90) -> bool:
    t0 = time.time()
    while time.time() - t0 < t:
        if scalar(w, WAITING_SQL) >= n:
            return True
        time.sleep(0.2)
    return False


def good_backup(w: BWorld, b: Path) -> Path:
    rc, text = ops_command(w, "backup", b)
    assert rc == 0, text[-800:]
    return folders(b)[-1]


def plant(b: Path, name: str, sums: bytes = b"", manifest: bool = True) -> Path:
    f = b / name
    f.mkdir(parents=True)
    if manifest:
        (f / "MANIFEST.json").write_text("{}")
        (f / "SHA256SUMS").write_bytes(sums)
    return f


def new_events(w: BWorld, before: set[int]) -> list[tuple[int, str, object]]:
    out = []
    with psycopg.connect(w.work_url, autocommit=True) as c:
        for i, a, p in c.execute(
            "SELECT event_id, action, payload FROM work.decision_event "
            "WHERE action IN ('ops.backup','ops.backup_prune') ORDER BY event_id"
        ).fetchall():
            if i not in before:
                out.append((i, a, p))
    return out


def seen(w: BWorld) -> set[int]:
    with psycopg.connect(w.work_url, autocommit=True) as c:
        return {r[0] for r in c.execute(
            "SELECT event_id FROM work.decision_event WHERE action IN ('ops.backup','ops.backup_prune')"
        ).fetchall()}


# ------------------------------------------------------------------------ F10


@pytest.mark.parametrize("sig", [signal.SIGKILL, signal.SIGTERM, signal.SIGINT])
def test_F10_killed_waiting_backup_queued_writer_runs_while_holder_holds(world, tmp_path, sig):
    """Holder (shared) is a long run; backup waits (X queued); a writer queues behind the backup;
    the backup dies. The writer must run now, while the holder still holds its shared lock."""
    h = holder(world, tmp_path)
    try:
        pb = popen_std(world, ["ops", "backup"], BACKUP_DIR=str(tmp_path / "b"), STD_BACKUP_LOCK_WAIT_S="600")
        assert wait_waiting(world, 1), "backup did not wait"
        pw = popen_std(world, ["events", "apply"])
        time.sleep(3)
        rt(f"F10 {sig.name}: writer queued behind waiting backup, running={pw.poll() is None}; locks={lockrows(world)}")
        t0 = time.time()
        os.killpg(pb.pid, sig)
        pb.wait(timeout=30)
        gone = None
        while time.time() - t0 < 30:
            if scalar(world, WAITING_SQL) == 0 or pw.poll() is not None:
                gone = time.time() - t0
                break
            time.sleep(0.1)
        rcw, _, errw = settle(pw, 40)
        rt(f"F10 {sig.name}: queue cleared after {gone}s; queued writer rc={rcw} done +{time.time() - t0:.1f}s; holder still holds={h.poll() is None}; locks={lockrows(world)}; backup dir={[f.name for f in folders(tmp_path / 'b')]}")
    finally:
        release(h)
        time.sleep(1)


def test_F10_second_waiting_backup_and_new_writer_after_kill_of_first(world, tmp_path):
    """Two waiting backups; kill the first; the second must still get the lock when the holder ends."""
    h = holder(world, tmp_path)
    try:
        p1 = popen_std(world, ["ops", "backup"], BACKUP_DIR=str(tmp_path / "b1"), STD_BACKUP_LOCK_WAIT_S="600")
        assert wait_waiting(world, 1)
        p2 = popen_std(world, ["ops", "backup"], BACKUP_DIR=str(tmp_path / "b2"), STD_BACKUP_LOCK_WAIT_S="600")
        assert wait_waiting(world, 2)
        os.killpg(p1.pid, signal.SIGKILL)
        p1.wait()
        time.sleep(3)
        rt(f"F10 two backups, first SIGKILLed: waiting={scalar(world, WAITING_SQL)} locks={lockrows(world)}")
    finally:
        release(h)
    rc2, out, err = settle(p2, 200)
    rt(f"F10 second backup after holder end: rc={rc2} folders={[f.name for f in folders(tmp_path / 'b2')]} tail={(out or err)[-120:]!r}")


def test_F10_stopped_waiting_backup(world, tmp_path):
    """SIGSTOP: the process lives but cannot answer; the socket stays open (Postgres sees a client)."""
    h = holder(world, tmp_path)
    try:
        pb = popen_std(world, ["ops", "backup"], BACKUP_DIR=str(tmp_path / "b"), STD_BACKUP_LOCK_WAIT_S="600")
        assert wait_waiting(world, 1)
        os.killpg(pb.pid, signal.SIGSTOP)
        time.sleep(4)
        pw = popen_std(world, ["events", "apply"])
        time.sleep(8)
        rt(f"F10 SIGSTOPped backup (client alive): new writer blocked={pw.poll() is None}; waiting={scalar(world, WAITING_SQL)}")
        os.killpg(pb.pid, signal.SIGKILL)
        pb.wait()
        rcw, _, _ = settle(pw, 40)
        rt(f"F10 after kill of the stopped backup: writer rc={rcw}")
    finally:
        release(h)
        time.sleep(1)


def test_F10_backup_killed_while_it_holds_exclusive_lock(world, tmp_path):
    """Kill at the stages after the lock: folder states and orphan processes."""
    for stage in ("new", "folder", "manifest"):
        b = tmp_path / f"b-{stage}"
        pb = popen_std(world, ["ops", "backup"], BACKUP_DIR=str(b))
        t0 = time.time()
        hit = False
        while time.time() - t0 < 90 and pb.poll() is None:
            if b.is_dir():
                names = sorted(x.name for x in b.iterdir())
                if stage == "new" and any(n.startswith(".new-") for n in names):
                    hit = True
                if stage == "folder" and any(n[0].isdigit() for n in names):
                    hit = True
                if stage == "manifest" and any((x / "MANIFEST.json").exists() for x in b.iterdir() if x.is_dir()):
                    hit = True
                if hit:
                    break
            time.sleep(0.002)
        try:
            os.killpg(pb.pid, signal.SIGKILL)
        except ProcessLookupError:
            rt(f"F10 stage {stage}: backup had already finished")
        pb.wait()
        time.sleep(2)
        state = {x.name: sorted(y.name for y in x.iterdir()) for x in b.iterdir()} if b.is_dir() else {}
        pw = popen_std(world, ["events", "apply"])
        rcw, _, _ = settle(pw, 40)
        rt(f"F10 kill at stage {stage} (hit={hit}): dir state={state}; waiting={scalar(world, WAITING_SQL)} locks={lockrows(world)}; writer rc={rcw}")
        rc, text = ops_command(world, "backup", b)
        rt(f"F10 next backup after {stage} kill: rc={rc}; entries={sorted(x.name for x in b.iterdir())}")
        rc, text = ops_command(world, "restore-test", b)
        rt(f"F10 restore-test after {stage} kill: rc={rc} tail={text[-100:]!r}")
        time.sleep(1.1)


# ------------------------------------------------------------------------ F11


def test_F11_partial_folder_with_old_monthly_kept(world, tmp_path):
    """The retention keeps the first backup of every month for good, so the oldest kept backup is
    the very first one; a partial folder is pruned only when older than that."""
    b = tmp_path / "b"
    plant(b, "20200101-000000")  # first of month 1: kept (forever)
    part = b / "20200315-000000"
    part.mkdir()
    (part / ".incomplete").write_bytes(b"")
    (part / "x.dump").write_bytes(b"partial")
    part2 = b / "20260101-000000"  # a partial of this year, long before the last 7 days
    part2.mkdir()
    (part2 / ".incomplete").write_bytes(b"")
    (part2 / "x.dump").write_bytes(b"partial")
    time.sleep(1.1)
    for i in (1, 2):
        rc, text = ops_command(world, "backup", b)
        rt(f"F11 oldest kept = 20200101; run {i}: rc={rc}; entries={sorted(x.name for x in b.iterdir())}")
    # now: the same partial, with NO old monthly: only young backups
    b2 = tmp_path / "b2"
    part = b2 / "20200315-000000"
    part.mkdir(parents=True)
    (part / ".incomplete").write_bytes(b"")
    (part / "x.dump").write_bytes(b"partial")
    rc, text = ops_command(world, "backup", b2)
    rt(f"F11 control (only partial + today's backup): rc={rc}; entries={sorted(x.name for x in b2.iterdir())}")


def test_F11_new_folder_leftover_and_marker_after_complete(world, tmp_path):
    b = tmp_path / "b"
    good = good_backup(world, b)
    # kill before the rename leaves .new-<name> (planted: exactly what the code makes)
    left = b / ".new-20200301-000000"
    left.mkdir(mode=0o700)
    (left / ".incomplete").write_bytes(b"")
    # kill between SHA256SUMS and the marker removal: a COMPLETE newest backup with the marker
    time.sleep(1.1)
    newer = b / "29990101-000000"
    newer.mkdir()
    for f in good.iterdir():
        (newer / f.name).write_bytes(f.read_bytes())
    (newer / ".incomplete").write_bytes(b"")
    n0 = len(events(world.work_url, "ops.restore_test"))
    rc, text = ops_command(world, "restore-test", b)
    ev = events(world.work_url, "ops.restore_test")[n0:]
    rt(f"F11 complete-but-marked newest folder: restore-test rc={rc} tested={[e[1].get('backup') for e in ev]} (older complete = {good.name})")
    only = tmp_path / "only"
    only.mkdir()
    o = only / "29990101-000000"
    o.mkdir()
    for f in good.iterdir():
        (o / f.name).write_bytes(f.read_bytes())
    (o / ".incomplete").write_bytes(b"")
    rc, text = ops_command(world, "restore-test", only)
    rt(f"F11 only a complete-but-marked backup: restore-test rc={rc} tail={text[-160:]!r}")
    rc, text = ops_command(world, "backup", b)
    rt(f"F11 later backups: rc={rc}; entries={sorted(x.name for x in b.iterdir())} (the .new-* folder and the marked 2999 folder stay)")
    # name collision: a .new-<name> of the same second
    now = time.strftime("%Y%m%d-%H%M%S")
    rt(f"F11 note: .new-* folders are never listed by folders(), never pruned: leftover persists = {left.exists()}")


# ------------------------------------------------------------------------ F12


def test_F12_prune_errors_other_than_oserror(world, tmp_path):
    for label, sums in (("SHA256SUMS bytes not UTF-8", b"\xff\xfe\x00bad"),):
        b = tmp_path / "b-bad"
        plant(b, "20200201-000000")  # first of month: kept
        old = plant(b, "20200215-000000", sums=sums)
        (old / "a.dump").write_bytes(b"x")
        before = seen(world)
        time.sleep(1.1)
        rc, text = ops_command(world, "backup", b)
        rt(f"F12 {label} in an old tool-made folder: rc={rc}; new events={[(a) for _, a, _ in new_events(world, before)]}; old folder still there={old.exists()}; new complete folder on disk={[f.name for f in folders(b) if (f / 'SHA256SUMS').exists() and not f.name.startswith('2020')]}; tail={text[-200:]!r}")
        rc, text = ops_command(world, "backup", b)
        rt(f"F12 {label} second night: rc={rc} new events={[(a) for _, a, _ in new_events(world, before)]} old still there={old.exists()}")
    # an older good folder behind the damaged one (retention drops it too): never reached
    b = tmp_path / "b-bad2"
    plant(b, "20200201-000000")
    plant(b, "20200210-000000", sums=b"\xff")  # damaged, sorts first
    stale = plant(b, "20200220-000000")  # an ordinary old daily
    (stale / "big.dump").write_bytes(b"x" * 1000)
    rc, text = ops_command(world, "backup", b)
    rt(f"F12 retention stuck behind a damaged SHA256SUMS: rc={rc}; the ordinary old daily is still on disk={stale.exists()}")


def test_F12_non_utf8_file_name_in_old_folder(world, tmp_path):
    b = tmp_path / "b-name"
    plant(b, "20200201-000000")
    old = plant(b, "20200215-000000")
    fd = os.open(os.fsencode(str(old)) + b"/caf\xe9.txt", os.O_CREAT | os.O_WRONLY)
    os.write(fd, b"hello")
    os.close(fd)
    before = seen(world)
    time.sleep(1.1)
    rc, text = ops_command(world, "backup", b)
    rt(f"F12 non-UTF-8 file name inside an old tool-made folder: rc={rc}; new events={[a for _, a, _ in new_events(world, before)]}; old folder deleted={not old.exists()}; new complete={[f.name for f in folders(b) if (f / 'SHA256SUMS').exists() and not f.name.startswith('2020')]}; tail={text[-300:]!r}")


def test_F12_event_order_error_key_and_underreport(world, tmp_path):
    assert os.geteuid() != 0
    b = tmp_path / "b-ord"
    plant(b, "20200201-000000")
    stuck = plant(b, "20200215-000000")
    (stuck / "a.dump").write_bytes(b"x")
    (stuck / "z.dump").write_bytes(b"x")
    sub = stuck / "m_sub"
    sub.mkdir()
    (sub / "f").write_text("x")
    sub.chmod(0o500)
    plant(b, "20200216-000000")  # a second old daily that prune deletes (ordering, success path)
    before = seen(world)
    try:
        time.sleep(1.1)
        rc, text = ops_command(world, "backup", b)
    finally:
        sub.chmod(0o700)
    evs = new_events(world, before)
    for i, a, p in evs:
        rt(f"F12 event {i} {a}: {json.dumps(p)[:420]}")
    rt(f"F12 rc={rc}; ordered by id: {[a for _, a, _ in evs]}; stuck folder entries after={sorted(x.name for x in stuck.iterdir())}; 20200216 still there={(b / '20200216-000000').exists()}")
    # success path with deletions: order and error key absent
    before = seen(world)
    plant(b, "20200301-000000")
    plant(b, "20200302-000000")
    time.sleep(1.1)
    rc, text = ops_command(world, "backup", b)
    evs = new_events(world, before)
    rt(f"F12 success path: rc={rc}; events={[(i, a, 'error' in p) for i, a, p in evs]}")
