"""Unit tests of the untested surface of `standard.ops.backup` (P3-S09, Q5 coverage mini-cycle).

The Q5 gate rerun counted 626 no-tests mutants: everything in `std ops backup` and
`std ops restore-test` that only the whole-store subprocess tests reach (MUTATE.txt: T01/T02/T04
are not M, the implementer adds unit tests of the rest of backup.py) plus the prune/retention and
folder helpers. Everything here is real (03 §4, #100): the databases are the real `refdb` server
plus a second real refdb server (`rt_server`) that plays the throwaway restore container's role,
the subprocesses are real - `docker` is a real executable script in a folder prepended to `PATH`
that answers with real exit codes, real stderr and real SQL side effects on rt_server - the
advisory-lock holders are real subprocesses, and events are read back with real SQL. No test
here runs a real `pg_dump`: the dumps are the scripted bytes the `docker` executable emits, and
`pg_restore` fidelity of real `-Fc` dumps is the contract's T02 (it restores a real compose
stack). The 120-probe give-up of `_wait_ready` is not exercised: its only real seam is 120 real
seconds of sleep.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import uuid
from collections.abc import Iterator
from contextlib import chdir, contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import psycopg
import pytest
from psycopg import sql
from pydantic import SecretStr
from support.containers import PgServer, WorkDb, _run_or_fail, _start_refdb, write_env

from standard.config import Settings
from standard.ops import backup

TODAY = date(2026, 11, 18)
REF_DUMP = b"custom-format-dump-bytes"
TPL_REF = "stdref_tpl"
TPL_WORK = "stdwork_tpl"
FAKE_DOWN = "postgresql://std_app:***@127.0.0.1:9/none"  # closed port (03 §3)
FAKE_ADMIN = "postgresql://std_admin:***@127.0.0.1:9/postgres"


# --------------------------------------------------------------------------- the real servers


@pytest.fixture(scope="session")
def mut_work(refdb: PgServer, tmp_path_factory: pytest.TempPathFactory) -> Iterator[WorkDb]:
    """One migrated stdwork for the session (like the per-test `work_db`, but shared to keep
    these 40 cheap tests cheap); per-test state is filtered by event_id and tmp folders."""
    name = f"stdwork_mut_{os.getpid()}"
    ident = sql.Identifier(name)
    with psycopg.connect(refdb.admin_url("postgres"), autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE DATABASE {} OWNER std_admin").format(ident))
    try:
        with psycopg.connect(refdb.admin_url("postgres"), autocommit=True) as conn:
            conn.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(ident))
            conn.execute(
                sql.SQL("GRANT CONNECT, TEMPORARY ON DATABASE {} TO std_app").format(ident)
            )
        with psycopg.connect(refdb.admin_url(name), autocommit=True) as conn:
            conn.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
            conn.execute("CREATE EXTENSION IF NOT EXISTS btree_gist")
        env = write_env(tmp_path_factory.mktemp("mut-work-env"), refdb=refdb, work_db=name)
        _run_or_fail(["db", "migrate", "--target", "stdwork"], env, "mut_work")
        yield WorkDb(name, refdb)
    finally:
        with psycopg.connect(refdb.admin_url("postgres"), autocommit=True) as conn:
            conn.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(ident))


@pytest.fixture(scope="session")
def rt_server(tmp_path_factory: pytest.TempPathFactory) -> Iterator[PgServer]:
    """A second real refdb server: `restore-test` restores its pair here (the throwaway
    container's role), so `docker port`, the counts connects and the orphan check all hit a real
    Postgres over a real TCP port. Two template clones of its migrated stdref/stdwork give every
    test a real fresh pair through the `createdb` of the docker executable."""
    srv = _start_refdb(volume=None)
    try:
        with psycopg.connect(srv.admin_url("postgres"), autocommit=True) as conn:
            # the throwaway container's user: init used POSTGRES_USER=std_admin, so "postgres"
            # (the user backup.py's URLs use, set by `docker run`'s POSTGRES_PASSWORD) is created
            # here; the seam's `docker run` gives it the container's token password
            conn.execute("CREATE ROLE postgres LOGIN SUPERUSER")
        env = write_env(tmp_path_factory.mktemp("rt-env"), refdb=srv)
        _run_or_fail(["db", "migrate"], env, "rt_server")
        _make_template(srv, "stdref", TPL_REF)
        _make_template(srv, "stdwork", TPL_WORK)
        yield srv
    finally:
        srv.container.stop()


def _make_template(srv: PgServer, source: str, tpl: str) -> None:
    with psycopg.connect(srv.admin_url("postgres"), autocommit=True) as conn:
        conn.execute(
            sql.SQL("CREATE DATABASE {} TEMPLATE {} OWNER std_admin").format(
                sql.Identifier(tpl), sql.Identifier(source)
            )
        )
        conn.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(sql.Identifier(tpl)))
        conn.execute(
            sql.SQL("GRANT CONNECT, TEMPORARY ON DATABASE {} TO std_app").format(
                sql.Identifier(tpl)
            )
        )


# --------------------------------------------------------------------------- the docker seam

SHIM = """#!{python}
import json
import sys

CFG = json.load(open({cfg!r}))
argv = sys.argv[1:]
RC = CFG["rc"]


def log():
    with open(CFG["calls"], "a", encoding="utf-8") as f:
        f.write(" ".join(argv) + chr(10))


def admin_sql(url, stmts, param=None):
    import psycopg

    with psycopg.connect(url, autocommit=True) as conn:
        for stmt in stmts:
            conn.execute(stmt, param)


def literal(value):
    from psycopg import sql

    return sql.SQL("ALTER ROLE postgres PASSWORD {{}}").format(sql.Literal(value))


def main():
    log()
    if "pg_dump" in argv:
        code = RC.get("dump", 0)
        if code:
            sys.stderr.buffer.write(CFG["dump_err"].encode())
            return code
        sys.stdout.buffer.write(CFG["dump_bytes"].encode())
        return 0
    if "config" in argv:
        print(CFG["image"])
        return RC.get("config", 0)
    if argv[:1] == ["ps"]:
        # `docker ps -aq --filter label=...` (argv[1:] starts at "ps")
        print(open(CFG["leaks"], encoding="utf-8").read(), end="")
        return 0
    if argv[:1] == ["run"]:
        token = next(a.split("=", 1)[1] for a in argv if a.startswith("POSTGRES_PASSWORD="))
        # the real throwaway container starts its postgres superuser with this password
        # (a utility statement: the password is a literal, never a bind parameter)
        admin_sql(CFG["admin"], [literal(token)])
        print("ctr-shim")
        return RC.get("run", 0)
    if "pg_isready" in argv:
        return RC.get("ready", 0)
    if argv[:1] == ["port"]:
        print(CFG["address"])
        return 0
    if "createdb" in argv:
        db = argv[-1]
        if RC.get("createdb", 0):
            sys.stderr.write("createdb: error: database creation failed (seam rc)" + chr(10))
            return RC["createdb"]
        try:
            admin_sql(CFG["admin"], [
                'CREATE DATABASE "' + db + '" TEMPLATE "' + CFG["tpl"][db] + '" OWNER std_admin',
                'REVOKE ALL ON DATABASE "' + db + '" FROM PUBLIC',
                'GRANT CONNECT, TEMPORARY ON DATABASE "' + db + '" TO std_app',
            ])
        except Exception as exc:
            sys.stderr.write("createdb: error: " + str(exc) + chr(10))
            return 1
        return 0
    if "pg_restore" in argv:
        db = argv[argv.index("-d") + 1]
        data = sys.stdin.buffer.read()
        with open(CFG["bytes"], "a", encoding="utf-8") as f:
            f.write(db + " " + str(len(data)) + chr(10))
        try:
            admin_sql(CFG["admin"].replace("/postgres", "/" + db), CFG["plant"].get(db, []))
        except Exception as exc:
            sys.stderr.write("pg_restore: error: " + str(exc) + chr(10))
            return 1
        return RC.get("restore", 0)
    return 0


sys.exit(main())
"""


def make_docker_seam(
    tmp_path: Path,
    rt: PgServer | None = None,
    *,
    rc: dict[str, int] | None = None,
    plant: dict[str, list[Any]] | None = None,
    tpl: dict[str, str] | None = None,
    leaks: str = "",
    dump_bytes: bytes = REF_DUMP,
    dump_err: str = "pg_dump: error: connection to server failed",
) -> Path:
    """A real executable `docker` in tmp/bin-<rand>: a real process with real exit codes that
    runs real SQL on the rt server for createdb/pg_restore; every call is appended to calls.log,
    so the command order is observable."""
    bin_dir = tmp_path / f"bin-{uuid.uuid4().hex[:8]}"
    bin_dir.mkdir()
    cfg = bin_dir / "cfg.json"
    json.dump(
        {
            "calls": str(bin_dir / "calls.log"),
            "leaks": str(bin_dir / "leaks.txt"),
            "bytes": str(bin_dir / "bytes.log"),
            "admin": rt.admin_url("postgres") if rt else "postgresql://x:***}@127.0.0.1:9/x",
            "address": f"{rt.host}:{rt.port}" if rt else "127.0.0.1:9",
            "image": "refdb-image:latest",
            "rc": rc or {},
            "plant": plant or {},
            "tpl": tpl or {},
            "dump_bytes": dump_bytes.decode(),
            "dump_err": dump_err,
        },
        cfg.open("w", encoding="utf-8"),
    )
    (bin_dir / "leaks.txt").write_text(leaks, encoding="utf-8")
    shim = bin_dir / "docker"
    shim.write_text(SHIM.format(python=sys.executable, cfg=str(cfg)), encoding="utf-8")
    shim.chmod(0o755)
    return bin_dir


@contextmanager
def seam_path(bin_dir: Path) -> Iterator[None]:
    """Run the body with the seam's folder first in `PATH` (a real PATH lookup, restored after)."""
    old = os.environ["PATH"]
    os.environ["PATH"] = f"{bin_dir}{os.pathsep}{old}"
    try:
        yield
    finally:
        os.environ["PATH"] = old


def calls_of(bin_dir: Path) -> list[str]:
    log = bin_dir / "calls.log"
    return log.read_text(encoding="utf-8").splitlines() if log.is_file() else []


# --------------------------------------------------------------------------- small real helpers


def settings_for(tmp_path: Path, **keys: Any) -> Settings:
    values: dict[str, Any] = {
        "std_admin_url": FAKE_ADMIN,
        "std_ref_url": FAKE_DOWN,
        "std_work_url": FAKE_DOWN,
        "backup_dir": tmp_path / "bk",
        **keys,
    }
    with chdir(tmp_path):  # no .env here: the owner's file is never read (03 §3)
        return Settings(**values)


def plant_folder(
    base: Path, name: str, files: dict[str, bytes], *, marker: bool = False, sums: bool = True
) -> Path:
    folder = base / name
    folder.mkdir(parents=True)
    for file_name, data in files.items():
        (folder / file_name).write_bytes(data)
    if sums:
        body = "".join(f"{hashlib.sha256(b).hexdigest()}  {n}\n" for n, b in sorted(files.items()))
        (folder / "SHA256SUMS").write_text(body, encoding="utf-8")
    if marker:
        (folder / backup.INCOMPLETE).write_bytes(b"")
    return folder


def day_stamp(days_ago: int) -> str:
    return (datetime.now() - timedelta(days=days_ago)).strftime("%Y%m%d-%H%M%S")


def last_event_id(url: str) -> int:
    with psycopg.connect(url) as conn:
        row = conn.execute("SELECT COALESCE(max(event_id), 0) FROM work.decision_event").fetchone()
    return int(row[0]) if row else 0


def events_after(url: str, since: int) -> list[tuple[str, dict[str, Any]]]:
    with psycopg.connect(url) as conn:
        rows = conn.execute(
            "SELECT action, payload FROM work.decision_event WHERE event_id > %s ORDER BY event_id",
            [since],
        ).fetchall()
    return [(action, dict(payload)) for action, payload in rows]


def event_since(rt: PgServer) -> int:
    """Restore-test pairs are created from the templates, which already hold the migration's
    seed events: the watermark of the template excludes them from every events_after read."""
    return last_event_id(rt.admin_url(TPL_WORK))


HOLDER = """\
import sys

import psycopg

conn = psycopg.connect(sys.argv[1])
cur = conn.cursor()
cur.execute(sys.argv[2])
print("locked", flush=True)
sys.stdin.read()
"""


def start_holder(url: str, lock_sql: str) -> subprocess.Popen[str]:
    holder = subprocess.Popen(  # a real process holding a real advisory lock
        [sys.executable, "-c", HOLDER, url, lock_sql],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    assert holder.stdout is not None
    assert holder.stdout.readline().strip() == "locked"
    return holder


# --------------------------------------------------------------------------- retention and sums


def test_retention_keeps_the_first_backup_of_each_month_even_inside_the_window() -> None:
    # 20261110 is November's first backup: kept by the monthly rule. 20261111 is neither rule.
    # 20261112 sits exactly on the cutoff (today minus 6 days).
    names = [
        "20260801-010000",
        "20260820-010000",
        "20260920-010000",
        "20261110-010000",
        "20261111-010000",
        "20261112-010000",
        "20261118-230000",
    ]
    assert backup.retention(names, TODAY) == {
        "20260801-010000",
        "20260920-010000",
        "20261110-010000",
        "20261112-010000",
        "20261118-230000",
    }


def test_retention_drops_the_day_before_the_cutoff_when_the_month_has_no_earlier_name() -> None:
    names = ["20261105-010000", "20261111-010000", "20261113-010000", "20261118-010000"]
    assert backup.retention(names, TODAY) == {
        "20261105-010000",
        "20261113-010000",
        "20261118-010000",
    }


def test_sums_reads_binary_markers_and_ignores_malformed_lines(tmp_path: Path) -> None:
    folder = tmp_path / "20261118-030000"
    folder.mkdir()
    sha_a = hashlib.sha256(b"a").hexdigest()
    sha_b = hashlib.sha256(b"b").hexdigest()
    (folder / "SHA256SUMS").write_text(
        f"{sha_a}  a.dump\n{sha_b} *b.dump\nnot a line\nabc  short.dump\n\n", encoding="utf-8"
    )
    assert backup.sums(folder) == {"a.dump": sha_a, "b.dump": sha_b}


def test_sha256_of_hashes_the_exact_bytes(tmp_path: Path) -> None:
    (tmp_path / "e").write_bytes(b"")
    (tmp_path / "a").write_bytes(b"abc")
    assert backup.sha256_of(tmp_path / "e") == hashlib.sha256(b"").hexdigest()
    assert backup.sha256_of(tmp_path / "a") == (
        "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
    )


def test_write_creates_an_owner_only_file_and_refuses_to_replace(tmp_path: Path) -> None:
    target = tmp_path / "MANIFEST.json"
    backup._write(target, b"{}")
    assert target.read_bytes() == b"{}"
    assert target.stat().st_mode & 0o777 == 0o600
    with pytest.raises(FileExistsError):
        backup._write(target, b"other")


# --------------------------------------------------------------------------- folder helpers


def test_folders_skips_symlinks_and_names_with_the_wrong_shape(tmp_path: Path) -> None:
    real = tmp_path / "20261102-030000"
    real.mkdir()
    (tmp_path / "20261101-030000").symlink_to(real)  # a symlink named like a backup
    (tmp_path / "2026113-030000").mkdir()  # a short date
    (tmp_path / "20261104-0300000").mkdir()  # too many digits
    (tmp_path / "20261105-030000").write_text("a file, not a folder", encoding="utf-8")
    assert [f.name for f in backup.folders(tmp_path)] == ["20261102-030000"]


def test_made_by_tool_and_complete_separate_the_tool_finished_folders(tmp_path: Path) -> None:
    good = plant_folder(tmp_path, "20261110-030000", {"x.dump": b"1", "MANIFEST.json": b"{}"})
    plant_folder(
        tmp_path, "20261111-030000", {"x.dump": b"1", "MANIFEST.json": b"{}"}, marker=True
    )  # a killed backup: neither made_by_tool nor complete
    plant_folder(tmp_path, "20261112-030000", {"x.dump": b"1"})  # not made by the tool
    stranger = tmp_path / "20261113-030000"
    stranger.mkdir()
    (stranger / "MANIFEST.json").mkdir()  # a directory named MANIFEST.json is not a manifest
    (stranger / "SHA256SUMS").write_text("", encoding="utf-8")
    (tmp_path / "20261114-030000").mkdir()  # no manifest, no sums
    made = backup.made_by_tool(backup.folders(tmp_path))
    assert [f.name for f in made] == ["20261110-030000"]
    assert backup.complete(tmp_path) == [good]


# --------------------------------------------------------------------------- prune


def test_prune_deletes_old_dailies_and_old_partials_and_reports_them(tmp_path: Path) -> None:
    plant_folder(tmp_path, "20260301-030000", {"x.dump": b"1", "MANIFEST.json": b"{}"})
    old = plant_folder(tmp_path, "20260302-030000", {"x.dump": b"12345", "MANIFEST.json": b"{}"})
    plant_folder(tmp_path, "20261117-030000", {"x.dump": b"1", "MANIFEST.json": b"{}"})
    plant_folder(tmp_path, "20260228-030000", {}, marker=True, sums=False)  # < oldest kept
    plant_folder(
        tmp_path, "20261117-050000", {"x.dump": b"1"}, marker=True, sums=False
    )  # newer: a backup that may still finish
    plant_folder(tmp_path, "20260227-030000", {"x.dump": b"1"})  # foreign folder: never touched
    sums_size = (old / "SHA256SUMS").stat().st_size  # the folder is deleted: read it before
    sink: list[dict[str, Any]] = []
    out = backup.prune(tmp_path, TODAY, sink)
    assert out == [
        {
            "folder": "20260228-030000",
            "files": [{"name": ".incomplete", "size": 0, "sha256": None}],
        },
        {
            "folder": "20260302-030000",
            "files": [
                {"name": "MANIFEST.json", "size": 2, "sha256": hashlib.sha256(b"{}").hexdigest()},
                {"name": "SHA256SUMS", "size": sums_size, "sha256": None},
                {"name": "x.dump", "size": 5, "sha256": hashlib.sha256(b"12345").hexdigest()},
            ],
        },
    ]
    assert out is sink  # the caller's list is filled as the folders go
    assert [f.name for f in backup.folders(tmp_path)] == [
        "20260227-030000",
        "20260301-030000",
        "20261117-030000",
        "20261117-050000",
    ]


def test_prune_keeps_partials_while_nothing_is_kept(tmp_path: Path) -> None:
    kept = plant_folder(tmp_path, "20260228-030000", {"x.dump": b"1"}, marker=True)
    assert backup.prune(tmp_path, TODAY) == []
    assert kept.exists()


def test_prune_keeps_a_bit_rot_folder_and_raises_after_the_others(tmp_path: Path) -> None:
    plant_folder(tmp_path, "20260301-030000", {"x.dump": b"1", "MANIFEST.json": b"{}"})
    gone = plant_folder(
        tmp_path, "20260302-030000", {"x.dump": b"1", "MANIFEST.json": b"{}"}
    )  # droppable and readable: deleted
    rot = plant_folder(
        tmp_path, "20260303-030000", {"x.dump": b"1", "MANIFEST.json": b"{}"}, sums=False
    )  # droppable, unreadable SHA256SUMS: kept (F15)
    (rot / "SHA256SUMS").write_bytes(b"\xff\xfe not utf-8\n")
    with pytest.raises(OSError) as raised:
        backup.prune(tmp_path, TODAY)
    assert "20260303-030000/SHA256SUMS is not readable" in str(raised.value)
    assert not gone.exists()
    assert rot.exists()


# --------------------------------------------------------------------------- urls, counts, _run


def test_db_name_reads_the_database_of_the_url() -> None:
    assert backup._db_name(SecretStr(FAKE_DOWN)) == "none"


def test_db_url_keeps_the_credentials_and_swaps_the_database() -> None:
    swapped = backup._db_url(SecretStr(FAKE_ADMIN), "stdref")
    assert swapped == "postgresql://std_admin:***@127.0.0.1:9/stdref"


def test_counts_returns_the_real_row_counts_as_ints(rt_server: PgServer) -> None:
    found = backup.counts(rt_server.admin_url(TPL_WORK))
    # the real migrated template: `db migrate` itself records decision events (counts > 0)
    assert found["work.decision_event"] > 0
    assert all(isinstance(v, int) for v in found.values())


def test_run_executes_the_command_and_never_checks_exit_codes(tmp_path: Path) -> None:
    script = tmp_path / "probe.sh"
    script.write_text("#!/bin/sh\npwd\nexit 3\n", encoding="utf-8")
    script.chmod(0o755)
    other = tmp_path / "cwd-here"
    other.mkdir()
    result = backup._run([str(script)], cwd=str(other), stdout=subprocess.PIPE, text=True)
    assert result.returncode == 3  # check=False: a non-zero exit is returned, not raised
    assert result.stdout is not None and result.stdout.strip() == str(other)


# --------------------------------------------------------------------------- _dump and _wait_ready


def test_dump_writes_the_dump_stdout_to_a_0600_file(tmp_path: Path, rt_server: PgServer) -> None:
    bin_dir = make_docker_seam(tmp_path, rt_server)
    target = tmp_path / "stdref.dump"
    with seam_path(bin_dir):
        backup._dump("stdref", target)
    assert target.read_bytes() == REF_DUMP
    assert target.stat().st_mode & 0o777 == 0o600
    assert calls_of(bin_dir) == [
        "compose -f docker/refdb/compose.yml exec -T refdb pg_dump -Fc -U std_admin stdref"
    ]


def test_dump_failure_names_the_database_the_exit_and_the_stderr(
    tmp_path: Path, rt_server: PgServer
) -> None:
    bin_dir = make_docker_seam(
        tmp_path, rt_server, rc={"dump": 2}, dump_err="boom " * 90 + "|TAIL|"
    )
    target = tmp_path / "stdref.dump"
    with seam_path(bin_dir), pytest.raises(backup.OpsError) as raised:
        backup._dump("stdref", target)
    assert "pg_dump of stdref exited 2" in str(raised.value)
    assert "|TAIL|" in str(raised.value)  # the tail of the real stderr of the process
    assert "docker/refdb" in str(raised.value)
    assert target.read_bytes() == b""


def test_wait_ready_returns_when_the_server_answers(tmp_path: Path, rt_server: PgServer) -> None:
    bin_dir = make_docker_seam(tmp_path, rt_server)
    with seam_path(bin_dir):
        backup._wait_ready("ctr-shim")
    assert calls_of(bin_dir) == ["exec ctr-shim pg_isready -h 127.0.0.1 -U postgres"]


# --------------------------------------------------------------------------- writer_lock


def test_writer_lock_runs_without_the_lock_when_stdwork_is_down(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ran = False
    with backup.writer_lock(settings_for(tmp_path)):
        ran = True
    assert ran
    assert capsys.readouterr().err == ""


def test_writer_lock_free_path_says_nothing(
    refdb: PgServer, mut_work: WorkDb, capsys: pytest.CaptureFixture[str]
) -> None:
    settings = Settings(
        std_admin_url=refdb.admin_url("postgres"),
        std_ref_url=refdb.app_url("stdref"),
        std_work_url=mut_work.app_url(),
    )
    ran = False
    with backup.writer_lock(settings):
        ran = True
    assert ran
    assert capsys.readouterr().err == ""  # the shared lock was free: no waiting, no message


def test_writer_lock_contended_says_so_and_gives_up_after_the_wait(
    refdb: PgServer,
    mut_work: WorkDb,
    capsys: pytest.CaptureFixture[str],
) -> None:
    holder = start_holder(
        mut_work.admin_url(), "SELECT pg_advisory_lock(hashtext('std.global'))"
    )  # what a running `std ops backup` holds: the exclusive global lock
    settings = Settings(
        std_admin_url=refdb.admin_url("postgres"),
        std_ref_url=refdb.app_url("stdref"),
        std_work_url=mut_work.app_url(),
        std_lock_wait_s=1,
    )
    try:
        with pytest.raises(SystemExit) as raised, backup.writer_lock(settings):
            pass
        assert raised.value.code == 1
    finally:
        holder.kill()
        holder.wait()
    assert "waiting for `std ops backup` to finish" in capsys.readouterr().err


# --------------------------------------------------------------------------- std ops backup


def backup_settings(refdb: PgServer, mut_work: WorkDb, tmp_path: Path, **keys: Any) -> Settings:
    return settings_for(
        tmp_path,
        std_admin_url=refdb.admin_url("postgres"),
        std_ref_url=refdb.app_url("stdref"),
        std_work_url=mut_work.app_url(),
        **keys,
    )


def test_backup_without_backup_dir_is_refused(tmp_path: Path) -> None:
    with pytest.raises(backup.OpsError, match="BACKUP_DIR is not set"):
        backup.backup(settings_for(tmp_path, backup_dir=None))


def test_backup_exits_6_when_a_run_holds_the_lock(
    tmp_path: Path,
    refdb: PgServer,
    mut_work: WorkDb,
    capsys: pytest.CaptureFixture[str],
) -> None:
    bin_dir = make_docker_seam(tmp_path)
    holder = start_holder(
        mut_work.admin_url(), "SELECT pg_advisory_lock_shared(hashtext('std.global'))"
    )  # what a running `std run` holds (plan, "Global lock")
    settings = backup_settings(refdb, mut_work, tmp_path, std_backup_lock_wait_s=1)
    try:
        with seam_path(bin_dir):
            assert backup.backup(settings) == backup.EXIT_RUN_ACTIVE
    finally:
        holder.kill()
        holder.wait()
    assert "a run is active; backup skipped" in capsys.readouterr().err
    assert calls_of(bin_dir) == []  # nothing was dumped
    assert not (tmp_path / "bk").exists()


def test_backup_first_run_writes_a_complete_folder_and_records_the_event(
    tmp_path: Path,
    refdb: PgServer,
    mut_work: WorkDb,
    capsys: pytest.CaptureFixture[str],
) -> None:
    bin_dir = make_docker_seam(tmp_path)
    settings = backup_settings(refdb, mut_work, tmp_path)
    snap = {
        db: backup.counts(backup._db_url(settings.std_admin_url, db))
        for db in ("stdref", mut_work.name)
    }
    since = last_event_id(mut_work.admin_url())
    with seam_path(bin_dir):
        assert backup.backup(settings) == 0
    out = capsys.readouterr()
    assert "0 old backups deleted" in out.out
    assert out.err == ""
    found = backup.folders(tmp_path / "bk")
    assert len(found) == 1
    folder = found[0]
    assert (folder / "stdref.dump").read_bytes() == REF_DUMP
    assert not (folder / backup.INCOMPLETE).exists()
    work_dump = f"{mut_work.name}.dump"  # the dump is named after the real database
    for name in ("stdref.dump", work_dump, "MANIFEST.json", "SHA256SUMS"):
        assert (folder / name).stat().st_mode & 0o777 == 0o600
    manifest = json.loads((folder / "MANIFEST.json").read_text(encoding="utf-8"))
    assert manifest["databases"] == snap  # the real row counts of the two real databases
    assert backup.sha_mismatches(folder) == []
    recorded = events_after(mut_work.admin_url(), since)
    assert [a for a, _ in recorded] == ["ops.backup"]
    payload = recorded[0][1]
    assert payload["folder"] == folder.name
    assert {(f["name"], f["sha256"]) for f in payload["files"]} == {
        (n, backup.sha256_of(folder / n)) for n in ("stdref.dump", work_dump, "MANIFEST.json")
    }
    called = calls_of(bin_dir)
    assert len(called) == 2 and all("pg_dump" in c for c in called)
    assert any(c.endswith(" stdref") for c in called)
    assert any(c.endswith(f" {mut_work.name}") for c in called)


def test_backup_prunes_old_dailies_and_records_the_prune_event(
    tmp_path: Path,
    refdb: PgServer,
    mut_work: WorkDb,
    capsys: pytest.CaptureFixture[str],
) -> None:
    bin_dir = make_docker_seam(tmp_path)
    bk = tmp_path / "bk"
    bk.mkdir()
    plant_folder(bk, "20200101-030000", {"x.dump": b"1", "MANIFEST.json": b"{}"})
    plant_folder(bk, "20200105-030000", {"x.dump": b"12345", "MANIFEST.json": b"{}"})
    settings = backup_settings(refdb, mut_work, tmp_path)
    since = last_event_id(mut_work.admin_url())
    with seam_path(bin_dir):
        assert backup.backup(settings) == 0
    assert "1 old backups deleted" in capsys.readouterr().out
    recorded = events_after(mut_work.admin_url(), since)
    assert [a for a, _ in recorded] == ["ops.backup", "ops.backup_prune"]
    deleted = recorded[1][1]["deleted"]
    assert deleted[0]["folder"] == "20200105-030000"
    assert {f["name"] for f in deleted[0]["files"]} == {"MANIFEST.json", "SHA256SUMS", "x.dump"}
    assert "20200105-030000" not in [f.name for f in backup.folders(bk)]
    assert "20200101-030000" in [f.name for f in backup.folders(bk)]


def test_backup_dump_failure_removes_the_half_built_folder(
    tmp_path: Path, refdb: PgServer, mut_work: WorkDb
) -> None:
    bin_dir = make_docker_seam(tmp_path, rc={"dump": 1}, dump_err="pg_dump: error: FATAL: boom")
    settings = backup_settings(refdb, mut_work, tmp_path)
    since = last_event_id(mut_work.admin_url())
    with seam_path(bin_dir), pytest.raises(backup.OpsError, match="pg_dump of stdref exited 1"):
        backup.backup(settings)
    assert backup.folders(tmp_path / "bk") == []
    assert events_after(mut_work.admin_url(), since) == []


def test_backup_reports_prune_failure_but_keeps_both_events(
    tmp_path: Path, refdb: PgServer, mut_work: WorkDb
) -> None:
    bin_dir = make_docker_seam(tmp_path)
    bk = tmp_path / "bk"
    bk.mkdir()
    plant_folder(bk, "20200101-030000", {"x.dump": b"1", "MANIFEST.json": b"{}"})
    rot = plant_folder(bk, "20200105-030000", {"x.dump": b"1", "MANIFEST.json": b"{}"}, sums=False)
    (rot / "SHA256SUMS").write_bytes(b"\xff\xfe not utf-8\n")
    settings = backup_settings(refdb, mut_work, tmp_path)
    since = last_event_id(mut_work.admin_url())
    with seam_path(bin_dir), pytest.raises(backup.OpsError, match="complete but prune failed"):
        backup.backup(settings)
    recorded = events_after(mut_work.admin_url(), since)
    assert [a for a, _ in recorded] == ["ops.backup", "ops.backup_prune"]  # F12
    payload = recorded[1][1]
    assert isinstance(payload["error"], str) and "is not readable" in payload["error"]
    newest = backup.complete(bk)[-1]
    assert backup.sha_mismatches(newest) == []  # the backup itself is complete and kept


def test_backup_disk_check_needs_twice_the_last_backup_size(
    tmp_path: Path, refdb: PgServer, mut_work: WorkDb
) -> None:
    bin_dir = make_docker_seam(tmp_path)
    bk = tmp_path / "bk"
    bk.mkdir()
    plant_folder(
        bk,
        day_stamp(1),
        {"stdref.dump": b"0" * 100, "stdwork.dump": b"0" * 100, "MANIFEST.json": b"{}"},
    )
    settings = backup_settings(refdb, mut_work, tmp_path)
    with seam_path(bin_dir):
        assert backup.backup(settings) == 0  # free space really is above 2 x the last backup
    assert backup.sha_mismatches(backup.complete(bk)[-1]) == []


def test_backup_disk_check_refuses_below_twice_the_last_backup(
    tmp_path: Path, refdb: PgServer, mut_work: WorkDb
) -> None:
    bin_dir = make_docker_seam(tmp_path)
    bk = tmp_path / "bk"
    bk.mkdir()
    yesterday = plant_folder(
        bk,
        day_stamp(1),
        {"stdref.dump": b"0", "stdwork.dump": b"0", "big.dump": b"", "MANIFEST.json": b"{}"},
    )
    os.truncate(yesterday / "big.dump", 9 * 1024**3)  # sparse: st_size is what the check reads (G2)
    need = 2 * backup._folder_size(yesterday)
    settings = backup_settings(refdb, mut_work, tmp_path)
    with seam_path(bin_dir), pytest.raises(backup.OpsError) as raised:
        backup.backup(settings)
    assert "Fix: free space there or point BACKUP_DIR at a larger disk" in str(raised.value)
    assert f"{need} are needed" in str(raised.value)  # 2 x the 9 GiB sparse backup
    assert backup.folders(bk) == [yesterday]  # nothing was built, nothing was pruned


# --------------------------------------------------------------------------- std ops restore-test


def restore_names() -> tuple[str, str]:
    hex_ = uuid.uuid4().hex[:8]
    return f"stdref_{hex_}", f"stdwork_{hex_}"


def make_restore_folder(
    tmp_path: Path,
    rt: PgServer,
    ref: str,
    work: str,
    extra: dict[str, int] | None = None,
    ref_extra: dict[str, int] | None = None,
) -> Path:
    bk = tmp_path / "bk"
    bk.mkdir()
    manifest = {
        "created": "x",
        "databases": {
            ref: {**backup.counts(rt.admin_url(TPL_REF)), **(ref_extra or {})},
            work: {**backup.counts(rt.admin_url(TPL_WORK)), **(extra or {})},
        },
    }
    return plant_folder(
        bk,
        day_stamp(1),
        {
            f"{ref}.dump": b"REFDUMP",
            f"{work}.dump": b"WORKDUMP",
            "MANIFEST.json": json.dumps(manifest).encode(),
        },
    )


def restore_settings(tmp_path: Path, rt: PgServer, ref: str, work: str) -> Settings:
    return settings_for(
        tmp_path,
        std_admin_url=rt.admin_url("postgres"),
        std_ref_url=rt.app_url(ref),  # the pair names; the restore target is the rt server
        std_work_url=rt.app_url(work),
    )


def ensure_work_db(rt: PgServer, work: str) -> None:
    """The event database must exist even when the createdb of the seam never ran (SHA
    mismatch, createdb failure): make it from the real template, as the seam would."""
    with psycopg.connect(rt.admin_url("postgres"), autocommit=True) as conn:
        conn.execute(
            sql.SQL("CREATE DATABASE {} TEMPLATE {} OWNER std_admin").format(
                sql.Identifier(work), sql.Identifier(TPL_WORK)
            )
        )
        conn.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(sql.Identifier(work)))
        conn.execute(
            sql.SQL("GRANT CONNECT, TEMPORARY ON DATABASE {} TO std_app").format(
                sql.Identifier(work)
            )
        )


def test_restore_test_without_a_complete_backup_is_refused(tmp_path: Path) -> None:
    with pytest.raises(backup.OpsError, match="BACKUP_DIR is not set"):
        backup.restore_test(settings_for(tmp_path, backup_dir=None))
    with pytest.raises(backup.OpsError, match="holds no complete backup"):
        backup.restore_test(settings_for(tmp_path))


def test_restore_test_refuses_a_corrupted_dump_before_restoring(
    tmp_path: Path,
    rt_server: PgServer,
    capsys: pytest.CaptureFixture[str],
) -> None:
    ref, work = restore_names()
    folder = make_restore_folder(tmp_path, rt_server, ref, work)
    ensure_work_db(rt_server, work)  # the event database, as on a real stdwork
    bin_dir = make_docker_seam(tmp_path, rt_server)
    (folder / f"{ref}.dump").write_bytes(b"REFdump")  # one byte differs from SHA256SUMS
    settings = restore_settings(tmp_path, rt_server, ref, work)
    with seam_path(bin_dir):
        assert backup.restore_test(settings) == 1
    err = capsys.readouterr().err
    assert f"SHA-256 mismatch: {folder.name}/{ref}.dump differs from SHA256SUMS" in err
    assert not [c for c in calls_of(bin_dir) if c.split()[:1] == ["run"]]
    recorded = events_after(rt_server.app_url(work), event_since(rt_server))
    assert [a for a, _ in recorded] == ["ops.restore_test"]
    assert recorded[0][1]["ok"] is False


def test_restore_test_ok_compares_counts_and_removes_the_container(
    tmp_path: Path,
    rt_server: PgServer,
    capsys: pytest.CaptureFixture[str],
) -> None:
    ref, work = restore_names()
    folder = make_restore_folder(tmp_path, rt_server, ref, work)
    bin_dir = make_docker_seam(tmp_path, rt_server, tpl={ref: TPL_REF, work: TPL_WORK})
    settings = restore_settings(tmp_path, rt_server, ref, work)
    with seam_path(bin_dir):
        assert backup.restore_test(settings) == 0
    assert f"restore-test: {folder.name} ok" in capsys.readouterr().out
    calls = calls_of(bin_dir)
    assert any("pg_restore" in c for c in calls)  # both dumps really were piped to it
    assert (bin_dir / "bytes.log").read_text(encoding="utf-8").splitlines() == [
        f"{ref} {len(b'REFDUMP')}",
        f"{work} {len(b'WORKDUMP')}",
    ]
    assert calls[-1].split()[:3] == ["rm", "-f", "-v"]  # the container is always removed
    recorded = events_after(rt_server.app_url(work), event_since(rt_server))
    assert [a for a, _ in recorded] == ["ops.orphan_check", "ops.restore_test"]
    restore_event = recorded[1][1]
    assert restore_event == {"backup": folder.name, "ok": True, "problems": [], "orphans": {}}


def test_restore_test_reports_every_row_count_difference(
    tmp_path: Path,
    rt_server: PgServer,
    capsys: pytest.CaptureFixture[str],
) -> None:
    ref, work = restore_names()
    folder = make_restore_folder(tmp_path, rt_server, ref, work)
    (folder / "MANIFEST.json").write_text(
        json.dumps(
            {
                "created": "x",
                "databases": {
                    ref: backup.counts(rt_server.admin_url(TPL_REF)),
                    work: {"public.planted": 5},
                },
            }
        ),
        encoding="utf-8",
    )
    # re-hash the folder: SHA256SUMS must describe the rewritten manifest (F: sums gate first)
    (folder / "SHA256SUMS").write_text(
        "".join(
            f"{backup.sha256_of(p)}  {p.name}\n"
            for p in sorted(folder.iterdir())
            if p.is_file() and p.name != "SHA256SUMS"
        ),
        encoding="utf-8",
    )
    bin_dir = make_docker_seam(
        tmp_path,
        rt_server,
        tpl={ref: TPL_REF, work: TPL_WORK},
        plant={work: ["CREATE TABLE public.planted AS SELECT generate_series(1, 3) AS n"]},
    )
    settings = restore_settings(tmp_path, rt_server, ref, work)
    with seam_path(bin_dir):
        assert backup.restore_test(settings) == 1
    err = capsys.readouterr().err
    assert f"row count differs in {work} public.planted: manifest 5, restored 3" in err
    for table, rows in backup.counts(rt_server.admin_url(TPL_WORK)).items():
        # the restored template tables keep the migration's seed rows: manifest has no entry
        assert f"row count differs in {work} {table}: manifest None, restored {rows}" in err
    assert calls_of(bin_dir)[-1].split()[:3] == ["rm", "-f", "-v"]


def test_restore_test_createdb_failure_is_a_problem_but_cleans_up(
    tmp_path: Path,
    rt_server: PgServer,
    capsys: pytest.CaptureFixture[str],
) -> None:
    ref, work = restore_names()
    make_restore_folder(tmp_path, rt_server, ref, work)
    ensure_work_db(rt_server, work)  # the event database: createdb fails, the event still lands
    bin_dir = make_docker_seam(tmp_path, rt_server, rc={"createdb": 1})
    settings = restore_settings(tmp_path, rt_server, ref, work)
    with seam_path(bin_dir):
        assert backup.restore_test(settings) == 1
    err = capsys.readouterr().err
    assert f"restore of {ref} failed: createdb: error" in err
    assert calls_of(bin_dir)[-1].split()[:3] == ["rm", "-f", "-v"]


def test_restore_test_images_failure_raises(tmp_path: Path, rt_server: PgServer) -> None:
    ref, work = restore_names()
    make_restore_folder(tmp_path, rt_server, ref, work)
    bin_dir = make_docker_seam(tmp_path, rt_server, rc={"config": 1})
    with seam_path(bin_dir), pytest.raises(backup.OpsError, match="config --images.*failed"):
        backup.restore_test(restore_settings(tmp_path, rt_server, ref, work))
    assert not [c for c in calls_of(bin_dir) if c.split()[:1] == ["run"]]


def test_restore_test_docker_run_failure_raises_without_cleanup(
    tmp_path: Path, rt_server: PgServer
) -> None:
    ref, work = restore_names()
    make_restore_folder(tmp_path, rt_server, ref, work)
    bin_dir = make_docker_seam(tmp_path, rt_server, rc={"run": 1})
    with seam_path(bin_dir), pytest.raises(backup.OpsError, match="docker run failed"):
        backup.restore_test(restore_settings(tmp_path, rt_server, ref, work))
    assert not [c for c in calls_of(bin_dir) if c.split()[:1] == ["rm"]]


def test_restore_test_removes_leaked_containers_before_the_new_one(
    tmp_path: Path, rt_server: PgServer
) -> None:
    ref, work = restore_names()
    make_restore_folder(tmp_path, rt_server, ref, work)
    bin_dir = make_docker_seam(
        tmp_path, rt_server, tpl={ref: TPL_REF, work: TPL_WORK}, leaks="ca\ncb\n"
    )
    settings = restore_settings(tmp_path, rt_server, ref, work)
    with seam_path(bin_dir):
        assert backup.restore_test(settings) == 0
    rm = [c for c in calls_of(bin_dir) if c.split()[:1] == ["rm"]]
    assert [c.split()[-1] for c in rm] == ["ca", "cb", "ctr-shim"]


def test_restore_test_reports_orphans_of_the_restored_pair(
    tmp_path: Path,
    rt_server: PgServer,
    capsys: pytest.CaptureFixture[str],
) -> None:
    ref, work = restore_names()
    make_restore_folder(
        tmp_path, rt_server, ref, work, ref_extra={"ref.applied_event": 1}
    )  # the manifest knows the dump's row: only the orphan check may complain
    bin_dir = make_docker_seam(
        tmp_path,
        rt_server,
        tpl={ref: TPL_REF, work: TPL_WORK},
        plant={ref: ["INSERT INTO ref.applied_event (event_id) VALUES (424242424)"]},
    )  # a ref event the restored stdwork never saw: a real orphan
    settings = restore_settings(tmp_path, rt_server, ref, work)
    with seam_path(bin_dir):
        assert backup.restore_test(settings) == 1
    assert "orphan-check of the restored pair: applied_event.event_id: 1" in (
        capsys.readouterr().err
    )
    recorded = events_after(rt_server.app_url(work), event_since(rt_server))
    assert [a for a, _ in recorded] == ["ops.orphan_check", "ops.restore_test"]
    assert recorded[1][1]["orphans"] == {"applied_event.event_id": {"count": 1, "ids": [424242424]}}
