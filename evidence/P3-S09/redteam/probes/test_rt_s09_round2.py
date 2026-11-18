"""Red team probes of P3-S09 round 2 (not part of the repo). Prints lines starting with RT:."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import psycopg
import pytest
from contract.p3_s05.p3_s05_world import merge_world, merge_ok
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
from support.cli import REPO, child_env

HOLD = """\
import sys

import psycopg

conn = psycopg.connect(sys.argv[1], autocommit=True)
conn.execute(sys.argv[2])
print("locked", flush=True)
sys.stdin.read()
"""
EXCL = "SELECT pg_advisory_lock(hashtext('std.global'))"
SHARED = "SELECT pg_advisory_lock_shared(hashtext('std.global'))"


def rt(msg: str) -> None:
    print("RT: " + msg.replace("\n", " | "), flush=True)


@pytest.fixture(scope="module")
def mw(tmp_path_factory: pytest.TempPathFactory) -> Iterator[tuple[BWorld, object]]:
    root = tmp_path_factory.mktemp("rts09r2")
    stack, srv = start_stack(root / "env")
    try:
        work_db = make_work_db(srv, root / "work-env")
        with merge_world(srv, work_db, root) as w:
            yield BWorld(w.env, stack.project, w.ref_url, w.work_url), w
    finally:
        stack.down()


@pytest.fixture
def world(mw: tuple[BWorld, object]) -> BWorld:
    return mw[0]


@pytest.fixture(autouse=True)
def _cleanup() -> Iterator[None]:
    before = container_ids()
    yield
    leaked = container_ids() - before
    if leaked:
        rt(f"CLEANUP removing leaked labelled containers {len(leaked)}")
    remove_containers(leaked)


def popen_std(w: BWorld, args: list[str], extra: dict[str, str] | None = None, umask=None):
    env = child_env({"COMPOSE_PROJECT_NAME": w.project, **(extra or {})})
    return subprocess.Popen(
        ["uv", "run", "--frozen", "--project", str(REPO), "std", *args],
        cwd=w.env.parent, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        start_new_session=True, preexec_fn=(lambda: os.umask(umask)) if umask is not None else None,
    )


def holder(w: BWorld, tmp: Path, sql: str) -> subprocess.Popen[str]:
    script = tmp / "hold.py"
    script.write_text(HOLD, encoding="utf-8")
    p = subprocess.Popen([sys.executable, str(script), w.work_url, sql], stdin=subprocess.PIPE,
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    assert p.stdout.readline().strip() == "locked"
    return p


def release(p: subprocess.Popen[str]) -> None:
    p.stdin.close()
    p.wait(timeout=60)


def locks(w: BWorld) -> list[tuple[str, bool]]:
    with psycopg.connect(w.work_url, autocommit=True) as c:
        return sorted(c.execute(
            "SELECT mode, granted FROM pg_locks WHERE locktype='advisory'"
            " AND database=(SELECT oid FROM pg_database WHERE datname=current_database())"
        ).fetchall())


def settle(p, t=40):
    try:
        out, err = p.communicate(timeout=t)
    except subprocess.TimeoutExpired:
        os.killpg(p.pid, signal.SIGKILL)
        out, err = p.communicate()
        return "TIMEOUT", out, err
    return p.returncode, out, err


def blocked(p, secs=6) -> bool:
    time.sleep(secs)
    return p.poll() is None


def n_events(w: BWorld, action: str) -> int:
    return len(events(w.work_url, action))


def good_backup(w: BWorld, b: Path) -> Path:
    rc, text = ops_command(w, "backup", b)
    assert rc == 0, text[-800:]
    return folders(b)[-1]


# ----------------------------------------------------------------- A: lock semantics


def test_A1_exclusive_blocks_writers_with_message(world, tmp_path):
    h = holder(world, tmp_path, EXCL)
    try:
        for args in (["events", "apply"], ["refdata", "seed"]):
            p = popen_std(world, args)
            b = blocked(p)
            rt(f"A1 exclusive held: `{' '.join(args)}` blocked={b}")
            release_needed = h
            if b:
                pass
            os.killpg(p.pid, signal.SIGKILL)
            _, _, err = settle(p, 20)
            rt(f"A1 stderr {err[-200:]!r}")
        rt(f"A1 locks after killed waiting writers (exclusive held): {locks(world)}")
    finally:
        release(h)
    rt(f"A1 locks after holder release: {locks(world)}")


def test_A2_shared_does_not_block_shared(world, tmp_path):
    h = holder(world, tmp_path, SHARED)
    try:
        t0 = time.time()
        p = popen_std(world, ["events", "apply"])
        rc, out, err = settle(p, 60)
        rt(f"A2 shared held by another: `events apply` rc={rc} in {time.time() - t0:.1f}s stderr_wait_msg={'waiting' in err}")
    finally:
        release(h)


def test_A3_backup_waits_for_writer_and_blocks_new_writers(world, tmp_path):
    b = tmp_path / "b"
    h = holder(world, tmp_path, SHARED)
    pb = popen_std(world, ["ops", "backup"], {"BACKUP_DIR": str(b), "STD_BACKUP_LOCK_WAIT_S": "120"})
    rt(f"A3 backup blocked while a writer holds shared: {blocked(pb, 5)}; locks={locks(world)}")
    n0 = n_events(world, "ops.backup")
    pw = popen_std(world, ["events", "apply"])
    rt(f"A3 new writer blocked behind the waiting backup: {blocked(pw, 5)}")
    release(h)
    t0 = time.time()
    rcb, _, _ = settle(pb, 120)
    tb = time.time()
    rcw, _, errw = settle(pw, 120)
    tw = time.time()
    rt(f"A3 after holder release: backup rc={rcb} done at +{tb - t0:.1f}s; writer rc={rcw} done at +{tw - t0:.1f}s; writer printed wait line={'waiting' in errw}; backup events {n_events(world, 'ops.backup') - n0}")
    rt(f"A3 folders {[f.name for f in folders(b)]}")


def test_A4_backup_timeout_releases_queued_writers(world, tmp_path):
    b = tmp_path / "b"
    h = holder(world, tmp_path, SHARED)
    try:
        pb = popen_std(world, ["ops", "backup"], {"BACKUP_DIR": str(b), "STD_BACKUP_LOCK_WAIT_S": "8"})
        time.sleep(2)
        pw = popen_std(world, ["events", "apply"])
        t0 = time.time()
        rcb, _, errb = settle(pb, 60)
        rcw, _, errw = settle(pw, 60)
        rt(f"A4 backup rc={rcb} ; queued writer rc={rcw} done +{time.time() - t0:.1f}s while holder STILL holds shared ; backup msg={errb[-120:]!r}")
        rt(f"A4 folders={[f.name for f in folders(b)]} locks={locks(world)}")
    finally:
        release(h)


def test_A5_crashed_holders_release(world, tmp_path):
    h = holder(world, tmp_path, EXCL)
    h.kill()
    h.wait()
    time.sleep(1)
    rt(f"A5 SIGKILL of exclusive holder: locks={locks(world)}")
    # a blocked writer that is killed leaves no lock and no queue entry
    h = holder(world, tmp_path, EXCL)
    p = popen_std(world, ["events", "apply"])
    blocked(p, 5)
    os.killpg(p.pid, signal.SIGKILL)
    p.wait()
    time.sleep(1)
    rt(f"A5 killed waiting writer, exclusive still held: locks={locks(world)}")
    release(h)
    # killed backup waiting for a shared holder: later writers must not hang behind a ghost
    hs = holder(world, tmp_path, SHARED)
    pb = popen_std(world, ["ops", "backup"], {"BACKUP_DIR": str(tmp_path / "bx"), "STD_BACKUP_LOCK_WAIT_S": "120"})
    blocked(pb, 4)
    os.killpg(pb.pid, signal.SIGKILL)
    pb.wait()
    time.sleep(1)
    t0 = time.time()
    p = popen_std(world, ["events", "apply"])
    rc, _, err = settle(p, 40)
    rt(f"A5 writer after killed waiting backup: rc={rc} in {time.time() - t0:.1f}s locks={locks(world)}")
    release(hs)


@pytest.mark.parametrize("sig", [signal.SIGINT, signal.SIGTERM])
def test_A5b_signalled_waiting_backup(world, tmp_path, sig):
    hs = holder(world, tmp_path, SHARED)
    pb = popen_std(world, ["ops", "backup"], {"BACKUP_DIR": str(tmp_path / "bx"), "STD_BACKUP_LOCK_WAIT_S": "300"})
    blocked(pb, 4)
    os.killpg(pb.pid, sig)
    rc, _, _ = settle(pb, 20)
    time.sleep(1)
    rt(f"A5b {sig.name} to a waiting backup: rc={rc} locks={locks(world)}")
    t0 = time.time()
    p = popen_std(world, ["events", "apply"])
    rcw, _, _ = settle(p, 25)
    rt(f"A5b writer after {sig.name}ed waiting backup: rc={rcw} in {time.time() - t0:.1f}s locks={locks(world)}")
    release(hs)
    time.sleep(1)


def test_A6_read_only_commands_not_locked(world, tmp_path):
    h = holder(world, tmp_path, EXCL)
    try:
        for args in (["db", "status"], ["ops", "orphan-check"], ["refdata", "status"],
                     ["release", "daily", "--dry-run"], ["entity", "at", "--help"], ["release", "diff"], ["release", "impact"],
                     ["writeback", "plan"], ["audit", "report"], ["vocab", "approve"], ["bindings", "list"],
                     ["review", "push"], ["actions", "confirm"], ["writemode", "confirm"], ["policy", "approve"]):
            p = popen_std(world, args)
            t0 = time.time()
            rc, out, err = settle(p, 12)
            rt(f"A6 exclusive held: `std {' '.join(args)}` rc={rc} {time.time() - t0:.1f}s waiting_msg={'waiting' in err} tail={(err or out)[-90:]!r}")
    finally:
        release(h)


def test_A7_writes_matrix():
    from standard.cli import build_parser, writes
    cmds = ["run --binding 1", "run --db x --phase y", "writeback plan", "writeback apply", "writeback undo",
            "release daily", "release daily --dry-run", "release diff", "release impact", "release apply",
            "events apply", "refdata load --source a --version b", "refdata seed", "refdata fetch --source a",
            "refdata prune", "refdata register-manual --source a --version b --path c", "review pull", "review push",
            "entity merge --from 1 --into 2", "entity split", "entity show", "entity at",
            "audit draw", "audit pull", "audit resume", "audit report", "vocab load", "vocab approve",
            "bindings confirm", "bindings reject", "bindings set-context", "bindings suggest", "writemode confirm", "actions confirm",
            "policy approve", "model register", "profile run", "bench run", "db migrate", "ops orphan-check", "ops restore-test"]
    unlocked, locked = [], []
    for c in cmds:
        try:
            a, _ = build_parser().parse_known_args(c.split())
        except SystemExit:
            rt(f"A7 parse error for {c!r}")
            continue
        (locked if writes(a) else unlocked).append(c)
    rt(f"A7 LOCKED: {locked}")
    rt(f"A7 NOT locked: {unlocked}")


def test_A8_protocol_writer_vs_backup_consistent(world, tmp_path):
    """A writer that follows the lock protocol (shared lock per batch) while a backup runs: counts == restored."""
    with psycopg.connect(world.work_url, autocommit=True) as c:
        c.execute("CREATE TABLE IF NOT EXISTS public.rt_conc (id bigserial PRIMARY KEY, v text)")
    stop = threading.Event()

    def writer() -> None:
        with psycopg.connect(world.work_url, autocommit=True) as c:
            while not stop.is_set():
                c.execute(SHARED)
                for _ in range(10):
                    c.execute("INSERT INTO public.rt_conc (v) VALUES ('x')")
                    time.sleep(0.002)
                c.execute("SELECT pg_advisory_unlock_shared(hashtext('std.global'))")
                time.sleep(0.01)

    th = threading.Thread(target=writer)
    th.start()
    try:
        b = tmp_path / "b"
        rc, text = ops_command(world, "backup", b)
        rt(f"A8 backup under lock-following writer rc={rc}")
    finally:
        stop.set()
        th.join()
    m = json.loads((folders(b)[-1] / "MANIFEST.json").read_text())
    rt(f"A8 manifest rt_conc={m['databases'][world.work_name].get('public.rt_conc')}")
    rc, text = ops_command(world, "restore-test", b)
    rt(f"A8 restore-test rc={rc} {text[-200:]!r}")


def test_A9_raw_writer_round1_probe(world, tmp_path):
    """The round-1 F1 probe unchanged: a writer that is not a locked `std` command."""
    stop = threading.Event()

    def writer() -> None:
        with psycopg.connect(world.work_url, autocommit=True) as c:
            while not stop.is_set():
                c.execute("INSERT INTO public.rt_conc (v) VALUES ('x')")
                time.sleep(0.002)

    th = threading.Thread(target=writer)
    th.start()
    try:
        b = tmp_path / "b"
        rc, text = ops_command(world, "backup", b)
    finally:
        stop.set()
        th.join()
    m = json.loads((folders(b)[-1] / "MANIFEST.json").read_text())
    rc2, text2 = ops_command(world, "restore-test", b)
    rt(f"A9 raw writer: backup rc={rc} manifest rt_conc={m['databases'][world.work_name].get('public.rt_conc')} restore-test rc={rc2} {text2[-200:]!r}")


def test_A10_nested_entity_merge(mw, tmp_path):
    world, w = mw
    ids = list(w.e.values())
    res: dict = {}

    def go() -> None:
        try:
            res["r"] = merge_ok(w, ids[0], ids[1])
        except BaseException as e:  # noqa: BLE001
            res["e"] = repr(e)[:300]

    t0 = time.time()
    th = threading.Thread(target=go, daemon=True)
    th.start()
    th.join(240)
    rt(f"A10 entity merge (then events apply) under the lock: finished={not th.is_alive()} in {time.time() - t0:.1f}s result={res}")
    rt(f"A10 locks after = {locks(world)}")


def test_A11_merge_blocks_with_message(mw, tmp_path):
    world, w = mw
    h = holder(world, tmp_path, EXCL)
    try:
        p = popen_std(world, ["entity", "merge", "--from", "1", "--into", "2", "--reason", "x", "--actor", "a", "--actor-type", "human"])
        b = blocked(p, 5)
        os.killpg(p.pid, signal.SIGKILL)
        _, _, err = settle(p, 20)
        rt(f"A11 entity merge blocked={b} stderr={err[-160:]!r}")
    finally:
        release(h)


# ----------------------------------------------------------------- B: F2 complete / F4 prune


def test_B1_incomplete_folders(world, tmp_path):
    b = tmp_path / "b"
    good = good_backup(world, b)
    # newest: empty folder
    (b / "29990101-000000").mkdir(mode=0o700)
    rc, text = ops_command(world, "restore-test", b)
    rt(f"B1 empty newest folder: restore-test rc={rc} tail={text[-160:]!r}")
    # newest: MANIFEST but no SHA256SUMS
    nb = b / "29990102-000000"
    nb.mkdir()
    (nb / "MANIFEST.json").write_text((good / "MANIFEST.json").read_text())
    rc, text = ops_command(world, "restore-test", b)
    rt(f"B1 MANIFEST only newest: rc={rc} tail={text[-160:]!r}")
    # newest: SHA256SUMS but no MANIFEST (+ dumps)
    nc = b / "29990103-000000"
    nc.mkdir()
    for f in good.iterdir():
        if f.name != "MANIFEST.json":
            (nc / f.name).write_bytes(f.read_bytes())
    rc, text = ops_command(world, "restore-test", b)
    rt(f"B1 SHA256SUMS without MANIFEST newest: rc={rc} tail={text[-160:]!r}")
    # only incomplete folders
    only = tmp_path / "only"
    (only / "20250101-000000").mkdir(parents=True)
    n0 = n_events(world, "ops.restore_test")
    rc, text = ops_command(world, "restore-test", only)
    rt(f"B1 only incomplete: rc={rc} events_added={n_events(world, 'ops.restore_test') - n0} tail={text[-160:]!r}")
    # byte flipped in a dump: event on failure?
    fl = tmp_path / "fl"
    g = good_backup(world, fl)
    d = next(g.glob("*.dump"))
    raw = bytearray(d.read_bytes())
    raw[len(raw) // 2] ^= 0xFF
    d.write_bytes(bytes(raw))
    n0 = n_events(world, "ops.restore_test")
    rc, text = ops_command(world, "restore-test", fl)
    rt(f"B1 flipped byte: rc={rc} events_added={n_events(world, 'ops.restore_test') - n0} tail={text[-200:]!r} containers={len(container_ids())}")
    # empty SHA256SUMS + flipped byte (F7 remainder)
    (g / "SHA256SUMS").write_text("")
    rc, text = ops_command(world, "restore-test", fl)
    rt(f"B1 empty SHA256SUMS + flipped byte: rc={rc} sha_msg={'SHA' in text} tail={text[-200:]!r}")


def test_B2_killed_backup_leaves_partial_forever(world, tmp_path):
    b = tmp_path / "b"
    good_backup(world, b)
    time.sleep(1.1)
    p = popen_std(world, ["ops", "backup"], {"BACKUP_DIR": str(b)})
    t0 = time.time()
    while time.time() - t0 < 60 and len(folders(b)) < 2:
        time.sleep(0.01)
    os.killpg(p.pid, signal.SIGKILL)
    p.wait()
    time.sleep(1.1)
    part = folders(b)[-1]
    rt(f"B2 killed: partial folder {part.name} files={sorted(x.name for x in part.iterdir())}")
    # age the partial folder to a date retention drops, then back up again
    old = b / "20200301-000000"
    part.rename(old)
    time.sleep(1.1)
    rc, text = ops_command(world, "backup", b)
    rt(f"B2 next backup rc={rc}; old partial folder still there={old.exists()} (prune only deletes tool-made folders); folders={[f.name for f in folders(b)]}")
    rc, text = ops_command(world, "restore-test", b)
    rt(f"B2 restore-test rc={rc}")


def test_B3_prune_cases(world, tmp_path):
    b = tmp_path / "b"
    good = good_backup(world, b)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "MANIFEST.json").write_text("{}")
    (b / "20200102-000000").symlink_to(outside, target_is_directory=True)
    (b / "20200103-000000").symlink_to(tmp_path / "nothing")  # dangling
    (b / "20200104-000000").write_text("a file named like a backup")
    time.sleep(1.1)
    rc, text = ops_command(world, "backup", b)
    rt(f"B3 symlink/dangling/file named like a backup: rc={rc} outside_intact={(outside / 'MANIFEST.json').exists()} tail={text[-120:]!r}")
    # old tool-made folder that cannot be removed: prune error after the dump loses the event?
    first = b / "20200214-000000"  # the first backup of its month is kept; the next one is dropped
    first.mkdir()
    (first / "MANIFEST.json").write_text("{}")
    old = b / "20200215-000000"
    old.mkdir()
    (old / "MANIFEST.json").write_text("{}")
    sub = old / "sub"
    sub.mkdir()
    (sub / "f").write_text("x")
    sub.chmod(0o500)
    n0 = n_events(world, "ops.backup")
    time.sleep(1.1)
    rc, text = ops_command(world, "backup", b)
    sub.chmod(0o700)
    rt(f"B3 undeletable old folder: rc={rc} ops.backup events added={n_events(world, 'ops.backup') - n0} complete folders now={[f.name for f in folders(b) if (f / 'SHA256SUMS').exists()]} tail={text[-200:]!r}")


# ----------------------------------------------------------------- C: label sweep


def test_C1_sweep_after_sigkill(world, tmp_path):
    b = tmp_path / "b"
    good_backup(world, b)
    p = popen_std(world, ["ops", "restore-test"], {"BACKUP_DIR": str(b)})
    t0 = time.time()
    while time.time() - t0 < 120 and not container_ids():
        time.sleep(0.05)
    time.sleep(1)
    os.killpg(p.pid, signal.SIGKILL)
    p.wait()
    time.sleep(2)
    rt(f"C1 after SIGKILL labelled containers={len(container_ids())}")
    rc, text = ops_command(world, "restore-test", b)
    rt(f"C1 next restore-test rc={rc} labelled containers left={len(container_ids())}")


def test_C2_sweep_kills_concurrent_restore_test(world, tmp_path):
    b = tmp_path / "b"
    good_backup(world, b)
    pa = popen_std(world, ["ops", "restore-test"], {"BACKUP_DIR": str(b)})
    t0 = time.time()
    while time.time() - t0 < 120 and not container_ids():
        time.sleep(0.05)
    time.sleep(float(os.environ.get("RT_C2_OFFSET", "0.2")))
    pb = popen_std(world, ["ops", "restore-test"], {"BACKUP_DIR": str(b)})
    rca, outa, erra = settle(pa, 300)
    rcb, outb, errb = settle(pb, 300)
    rt(f"C2 concurrent restore-tests: A rc={rca} tail={(erra or outa)[-160:]!r} | B rc={rcb} tail={(errb or outb)[-120:]!r}")
    rt(f"C2 labelled containers left={len(container_ids())}")


def test_C3_sweep_scope(world, tmp_path):
    """A container of ANOTHER project that carries the label is removed too (label is the only scope)."""
    img = subprocess.run(["docker", "images", "-q"], capture_output=True, text=True).stdout.split()[0]
    cid = subprocess.run(["docker", "create", "--label", "std.restore-test=1", "--label", "rt.other=owner-project", img, "true"],
                         capture_output=True, text=True).stdout.strip()
    b = tmp_path / "b"
    good_backup(world, b)
    rc, _ = ops_command(world, "restore-test", b)
    still = subprocess.run(["docker", "ps", "-aq", "--filter", f"id={cid}"], capture_output=True, text=True).stdout.strip()
    rt(f"C3 foreign container with the label: removed={not still} (restore-test rc={rc})")
    if still:
        subprocess.run(["docker", "rm", "-f", cid], capture_output=True)


# ----------------------------------------------------------------- D: modes


@pytest.mark.parametrize("mask", [0o077, 0o022, 0o000])
def test_D_modes(world, tmp_path, mask):
    b = tmp_path / f"b{mask:o}"
    p = popen_std(world, ["ops", "backup"], {"BACKUP_DIR": str(b)}, umask=mask)
    rc, out, err = settle(p, 300)
    f = folders(b)[-1]
    st = {x.name[:12]: oct(x.stat().st_mode & 0o777) for x in [b, f, *f.iterdir()]}
    rt(f"D umask {mask:03o}: rc={rc} modes={st}")


@pytest.mark.parametrize("off", ["0.2", "1", "2", "4"])
def test_C2b_offsets(world, tmp_path, off):
    os.environ["RT_C2_OFFSET"] = off
    try:
        test_C2_sweep_kills_concurrent_restore_test(world, tmp_path)
        rt(f"C2b offset {off} done")
    finally:
        os.environ.pop("RT_C2_OFFSET", None)
