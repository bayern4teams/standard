"""Red team probes of P3-S09 (not part of the repo). Prints lines starting with RT:."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import threading
import time
import uuid
from collections.abc import Iterator
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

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
    rewrite_sums,
    sha256_of,
    start_stack,
)
from support.cli import REPO, child_env

IMAGE = "pgvector/pgvector:0.8.7-pg17-trixie@sha256:7a7e9f22015b67edb4bef5c59daeebcd7e74bfa570df6ce60ae01237c8648a84"


def rt(msg: str) -> None:
    print("RT: " + msg.replace("\n", " | "), flush=True)


@pytest.fixture(scope="module")
def world(tmp_path_factory: pytest.TempPathFactory) -> Iterator[BWorld]:
    root = tmp_path_factory.mktemp("rts09")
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


def newest(backups: Path) -> Path:
    return folders(backups)[-1]


def good_backup(w: BWorld, backups: Path) -> Path:
    rc, text = ops_command(w, "backup", backups)
    assert rc == 0, text[-800:]
    return newest(backups)


def n_events(w: BWorld, action: str) -> int:
    return len(events(w.work_url, action))


# ------------------------------------------------------------------ A: the backup holds the data


def test_A_backup_content_equals_source(world: BWorld, tmp_path: Path) -> None:
    backups = tmp_path / "b"
    folder = good_backup(world, backups)
    name = "rt-a-" + uuid.uuid4().hex[:8]
    r = subprocess.run(
        ["docker", "run", "-d", "--name", name, "--label", "std.rt=1", "-e", "POSTGRES_PASSWORD=rtpw",
         "-p", "127.0.0.1::5432", IMAGE], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    try:
        for _ in range(90):
            if subprocess.run(["docker", "exec", name, "pg_isready", "-h", "127.0.0.1", "-U", "postgres"],
                              capture_output=True).returncode == 0:
                break
            time.sleep(1)
        port = subprocess.run(["docker", "port", name, "5432/tcp"], capture_output=True, text=True).stdout.splitlines()[0]
        total_tables = 0
        for db, live in ((world.ref_name, world.ref_url), (world.work_name, world.work_url)):
            subprocess.run(["docker", "exec", name, "createdb", "-U", "postgres", db], check=True)
            with (folder / f"{db}.dump").open("rb") as f:
                p = subprocess.run(["docker", "exec", "-i", name, "pg_restore", "-U", "postgres", "-d", db,
                                    "--no-owner", "--no-acl"], stdin=f, capture_output=True, text=True)
            rt(f"A pg_restore {db} rc={p.returncode} stderr={p.stderr[-200:]!r}")
            restored = f"postgresql://postgres:rtpw@{port}/{db}"
            q = ("SELECT table_schema, table_name FROM information_schema.tables WHERE table_type='BASE TABLE' "
                 "AND table_schema NOT IN ('pg_catalog','information_schema') ORDER BY 1,2")
            with psycopg.connect(live, autocommit=True) as a, psycopg.connect(restored, autocommit=True) as b:
                tabs = a.execute(q).fetchall()
                assert tabs == b.execute(q).fetchall()
                diffs = []
                for s, t in tabs:
                    sql = (f'SELECT count(*), md5(coalesce(string_agg(x::text, \'|\' ORDER BY x::text), \'\')) '
                           f'FROM "{s}"."{t}" x')
                    ra, rb = a.execute(sql).fetchone(), b.execute(sql).fetchone()
                    if ra != rb:
                        diffs.append((s, t, ra, rb))
                    total_tables += 1
            rt(f"A {db}: tables={len(tabs)} differing={diffs}")
        rt(f"A total tables compared={total_tables}")
    finally:
        subprocess.run(["docker", "rm", "-f", "-v", name], capture_output=True)


# ------------------------------------------------------------------ B: concurrent writes


def test_B_concurrent_writer(world: BWorld, tmp_path: Path) -> None:
    with psycopg.connect(world.work_url, autocommit=True) as c:
        c.execute("CREATE TABLE IF NOT EXISTS public.rt_conc (id bigserial PRIMARY KEY, v text)")
    stop = threading.Event()

    def writer() -> None:
        with psycopg.connect(world.work_url, autocommit=True) as c:
            while not stop.is_set():
                c.execute("INSERT INTO public.rt_conc (v) VALUES ('x')")
                time.sleep(0.002)

    th = threading.Thread(target=writer)
    th.start()
    try:
        backups = tmp_path / "b"
        rc, text = ops_command(world, "backup", backups)
        rt(f"B backup under writer rc={rc} {text[-120:]!r}")
    finally:
        stop.set()
        th.join()
    folder = newest(backups)
    m = json.loads((folder / "MANIFEST.json").read_text())
    with psycopg.connect(world.work_url, autocommit=True) as c:
        live = c.execute("SELECT count(*) FROM public.rt_conc").fetchone()[0]
    rt(f"B manifest rt_conc={m['databases'][world.work_name].get('public.rt_conc')} live_after={live}")
    rc, text = ops_command(world, "restore-test", backups)
    rt(f"B restore-test after concurrent writes rc={rc} {text[-400:]!r}")
    with psycopg.connect(world.work_url, autocommit=True) as c:
        c.execute("DROP TABLE public.rt_conc")


# ------------------------------------------------------------------ C: corrupt and truncated backups


def test_C1_no_sha256sums(world: BWorld, tmp_path: Path) -> None:
    folder = good_backup(world, tmp_path / "b")
    (folder / "SHA256SUMS").unlink()
    before = n_events(world, "ops.restore_test")
    rc, text = ops_command(world, "restore-test", tmp_path / "b")
    rt(f"C1 no SHA256SUMS rc={rc} events_added={n_events(world, 'ops.restore_test') - before} tail={text[-250:]!r}")


def test_C2_empty_sums_flipped_dump(world: BWorld, tmp_path: Path) -> None:
    folder = good_backup(world, tmp_path / "b")
    (folder / "SHA256SUMS").write_text("", encoding="utf-8")
    d = folder / f"{world.work_name}.dump"
    data = bytearray(d.read_bytes())
    data[len(data) // 2] ^= 1
    d.write_bytes(bytes(data))
    rc, text = ops_command(world, "restore-test", tmp_path / "b")
    rt(f"C2 empty SHA256SUMS + flipped byte rc={rc} tail={text[-300:]!r}")


def test_C3_truncated_dump_unlisted(world: BWorld, tmp_path: Path) -> None:
    folder = good_backup(world, tmp_path / "b")
    d = folder / f"{world.ref_name}.dump"
    data = d.read_bytes()
    d.write_bytes(data[: len(data) * 6 // 10])
    lines = [ln for ln in (folder / "SHA256SUMS").read_text().splitlines() if "MANIFEST" in ln]
    (folder / "SHA256SUMS").write_text("\n".join(lines) + "\n")
    rc, text = ops_command(world, "restore-test", tmp_path / "b")
    rt(f"C3 truncated ref dump, sums hold only MANIFEST rc={rc} tail={text[-300:]!r}")


def test_C4_manifest_missing_db(world: BWorld, tmp_path: Path) -> None:
    folder = good_backup(world, tmp_path / "b")
    m = json.loads((folder / "MANIFEST.json").read_text())
    m["databases"].pop(world.work_name)
    (folder / "MANIFEST.json").write_text(json.dumps(m))
    rewrite_sums(folder)
    before = n_events(world, "ops.restore_test")
    rc, text = ops_command(world, "restore-test", tmp_path / "b")
    rt(f"C4 manifest without a db rc={rc} events_added={n_events(world, 'ops.restore_test') - before} tail={text[-300:]!r}")


def test_C5_manifest_all_empty(world: BWorld, tmp_path: Path) -> None:
    folder = good_backup(world, tmp_path / "b")
    m = json.loads((folder / "MANIFEST.json").read_text())
    for db in m["databases"]:
        m["databases"][db] = {}
    (folder / "MANIFEST.json").write_text(json.dumps(m))
    rewrite_sums(folder)
    rc, text = ops_command(world, "restore-test", tmp_path / "b")
    rt(f"C5 manifest with empty tables rc={rc} tail={text[-200:]!r}")


# ------------------------------------------------------------------ D: prune


def test_D1_prune_deletes_foreign_dir(world: BWorld, tmp_path: Path) -> None:
    backups = tmp_path / "b"
    foreign = backups / "20200101-120000"
    foreign.mkdir(parents=True)
    (foreign / "holiday.jpg").write_bytes(b"precious")
    rc, text = ops_command(world, "backup", backups)
    rt(f"D1 rc={rc} foreign dir 20200101-120000 still exists={foreign.exists()}")


def test_D2_prune_symlink(world: BWorld, tmp_path: Path) -> None:
    backups = tmp_path / "b"
    backups.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "precious").write_text("x")
    (backups / "20200102-000000").symlink_to(outside, target_is_directory=True)
    before = n_events(world, "ops.backup")
    rc, text = ops_command(world, "backup", backups)
    new = [f.name for f in folders(backups) if not f.is_symlink()]
    rt(f"D2 symlink rc={rc} backup_event_added={n_events(world, 'ops.backup') - before} new_folders={new} "
       f"outside_intact={(outside / 'precious').exists()} tail={text[-250:]!r}")


def test_D3_retention_pure() -> None:
    from standard.ops import backup

    t = date(2026, 11, 18)
    rt(f"D3 boundary: {sorted(backup.retention(['20261112-000000','20261111-000000','20261110-000000','20261101-000000'], t))}")
    rt(f"D3 garbage name: {sorted(backup.retention(['20261111-000000','99999999-999999','00000000-000000'], t))}")
    try:
        rt(f"D3 non-date names: {sorted(backup.retention(['x', ''], t))}")
    except Exception as e:  # noqa: BLE001
        rt(f"D3 non-date names raise {e!r}")
    rt(f"D3 clock jumped back 5y, names from now: {sorted(backup.retention(['20261111-000000','20261101-000000'], date(2021,1,1)))}")
    # clock forward by 1 year: newest existing is dropped unless first of month
    rt(f"D3 clock jumped fwd to 2027-11-18, names Nov 2026 (first Nov 1 kept?): {sorted(backup.retention(['20261111-000000','20261117-000000'], date(2027,11,18)))}")


# ------------------------------------------------------------------ E: kill mid-backup


def popen_std(w: BWorld, args: list[str], extra: dict[str, str]) -> subprocess.Popen[str]:
    env = child_env({"COMPOSE_PROJECT_NAME": w.project, **extra})
    return subprocess.Popen(["uv", "run", "--frozen", "--project", str(REPO), "std", *args], cwd=w.env.parent,
                            env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                            start_new_session=True)


def test_E_sigterm_mid_backup(world: BWorld, tmp_path: Path) -> None:
    backups = tmp_path / "b"
    good = good_backup(world, backups)
    time.sleep(1.1)
    p = popen_std(world, ["ops", "backup"], {"BACKUP_DIR": str(backups)})
    t0 = time.time()
    while time.time() - t0 < 60 and len(folders(backups)) < 2:
        time.sleep(0.01)
    os.killpg(p.pid, signal.SIGTERM)
    p.wait(timeout=60)
    time.sleep(2)
    fs = folders(backups)
    rt(f"E after SIGTERM folders={[f.name for f in fs]} partial_files={sorted(x.name for x in fs[-1].iterdir()) if len(fs) > 1 else None}")
    ps = subprocess.run(["docker", "ps", "--format", "{{.Names}}", "--filter", f"label=com.docker.compose.project={world.project}"],
                        capture_output=True, text=True).stdout.split()
    rt(f"E stack containers {ps}")
    before = n_events(world, "ops.restore_test")
    rc, text = ops_command(world, "restore-test", backups)
    rt(f"E restore-test with partial newest rc={rc} events_added={n_events(world, 'ops.restore_test') - before} tail={text[-250:]!r}")
    # lock released?
    with psycopg.connect(world.work_url, autocommit=True) as c:
        got = c.execute("SELECT pg_try_advisory_lock(hashtext('std.global'))").fetchone()[0]
    rt(f"E lock free after kill={got}")
    # next backup: partial folder stays? prune?
    time.sleep(1.1)
    rc, text = ops_command(world, "backup", backups)
    rt(f"E next backup rc={rc} folders={[f.name for f in folders(backups)]}")


# ------------------------------------------------------------------ F: kill mid-restore-test


def test_F_sigkill_mid_restore(world: BWorld, tmp_path: Path) -> None:
    backups = tmp_path / "b"
    good_backup(world, backups)
    p = popen_std(world, ["ops", "restore-test"], {"BACKUP_DIR": str(backups)})
    t0 = time.time()
    seen_ps = False
    while time.time() - t0 < 120 and not container_ids():
        out = subprocess.run(["ps", "-eo", "args"], capture_output=True, text=True).stdout
        seen_ps = seen_ps or any("POSTGRES_PASSWORD=" in ln and "docker run" in ln for ln in out.splitlines())
        time.sleep(0.05)
    time.sleep(1)
    out = subprocess.run(["ps", "-eo", "args"], capture_output=True, text=True).stdout
    seen_ps = seen_ps or any("POSTGRES_PASSWORD=" in ln for ln in out.splitlines())
    os.killpg(p.pid, signal.SIGKILL)
    p.wait()
    time.sleep(2)
    leaked = container_ids()
    rt(f"F password visible in process list (ps args)={seen_ps}; after SIGKILL labelled containers left={len(leaked)}")
    rc, text = ops_command(world, "restore-test", backups)
    rt(f"F next restore-test rc={rc}; labelled containers still left={len(container_ids())}")


# ------------------------------------------------------------------ G, H, J: modes, injection, secrets


def test_G_H_J_permissions_injection_secrets(world: BWorld, tmp_path: Path) -> None:
    backups = tmp_path / "x y; touch PWNED $(id)"
    rc, text = ops_command(world, "backup", backups)
    folder = newest(backups)
    rt(f"H hostile BACKUP_DIR rc={rc} PWNED_exists={any(tmp_path.rglob('PWNED'))} cwd_PWNED={(world.env.parent / 'PWNED').exists()}")
    st = {p.name: oct(p.stat().st_mode & 0o777) for p in [backups, folder, *folder.iterdir()]}
    rt(f"G modes {st} umask={oct(os.umask(0o022))}")
    pw = urlsplit(world.ref_url).password
    blob = text + (folder / "MANIFEST.json").read_text()
    ev = json.dumps([p for a in ("ops.backup", "ops.backup_prune", "ops.restore_test") for _, p in events(world.work_url, a)])
    rt(f"J password in stdout/manifest={pw in blob} in events={pw in ev}")
    rc, text = ops_command(world, "restore-test", backups)
    ev = json.dumps([p for _, p in events(world.work_url, "ops.restore_test")])
    rt(f"J restore-test rc={rc} password in output={pw in text} in events={pw in ev}")


# ------------------------------------------------------------------ K: orphan in the backup


def test_K_orphan_is_detected(world: BWorld, tmp_path: Path) -> None:
    with psycopg.connect(world.ref_url, autocommit=True) as c:
        c.execute("INSERT INTO ref.applied_event (event_id) VALUES (9200001)")
    try:
        backups = tmp_path / "b"
        good_backup(world, backups)
        rc, text = ops_command(world, "restore-test", backups)
        rt(f"K orphan planted before backup: restore-test rc={rc} tail={text[-300:]!r}")
    finally:
        with psycopg.connect(world.ref_url, autocommit=True) as c:
            c.execute("DELETE FROM ref.applied_event WHERE event_id = 9200001")


# ------------------------------------------------------------------ M, N: concurrency, lock wait values


def test_M_two_backups_at_once(world: BWorld, tmp_path: Path) -> None:
    backups = tmp_path / "b"
    res: list[tuple[int, str]] = []

    def go() -> None:
        res.append(ops_command(world, "backup", backups))

    ts = [threading.Thread(target=go) for _ in range(2)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    rt(f"M two backups rc={[r[0] for r in res]} folders={[f.name for f in folders(backups)]} tails={[r[1][-120:] for r in res if r[0]]}")


def test_N_lock_wait_values(world: BWorld, tmp_path: Path) -> None:
    for v in ("0", "-1", "abc", "3000000"):
        rc, text = ops_command(world, "backup", tmp_path / f"b{v}", STD_BACKUP_LOCK_WAIT_S=v)
        rt(f"N STD_BACKUP_LOCK_WAIT_S={v} rc={rc} tail={text[-260:]!r}")


# ------------------------------------------------------------------ I: file size limit (disk full proxy)


def test_I_dump_write_fails(world: BWorld, tmp_path: Path) -> None:
    backups = tmp_path / "b"
    env = child_env({"COMPOSE_PROJECT_NAME": world.project, "BACKUP_DIR": str(backups)})
    cmd = f"ulimit -f 40 && exec uv run --frozen --project {REPO} std ops backup"
    p = subprocess.run(["bash", "-c", cmd], cwd=world.env.parent, env=env, capture_output=True, text=True, timeout=300)
    left = [(f.name, sorted(x.name for x in f.iterdir())) for f in folders(backups)] if backups.exists() else []
    rt(f"I file-size limit (write failure) rc={p.returncode} left={left} tail={(p.stdout + p.stderr)[-300:]!r}")
