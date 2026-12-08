"""Unit tests of the untested surface of `standard.ops.backup` (P3-S09, Q5 coverage mini-cycle).

The Q5 gate rerun counted 626 no-tests mutants: everything in `std ops backup` and
`std ops restore-test` that only the whole-store subprocess tests reach (MUTATE.txt: T01/T02/T04
are not M, the implementer adds unit tests of the rest of backup.py) plus the prune/retention and
folder helpers. Both external worlds are faked in process here: `psycopg.connect` (FakePg) and
`subprocess.run` (FakeRun) - no real pg_dump, docker call or database is involved; the contract
tests T01/T02/T04 run the real ones. Every test asserts observable behavior: exit codes, printed
lines, files and their modes, the commands issued and the recorded event payloads.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
from contextlib import chdir, nullcontext
from datetime import date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from urllib.parse import urlsplit

import psycopg
import pytest
from pydantic import SecretStr

from standard.config import Settings
from standard.ops import backup

TODAY = date(2026, 11, 18)
REF = "postgresql://std_app:ref-pw@dbhost:5433/stdref"
WORK = "postgresql://std_app:work-pw@dbhost:5433/stdwork"
ADMIN = "postgresql://std_admin:adm-pw@dbhost:5433/postgres"
DUMP_BYTES = b"custom-format-dump-bytes"
RESTORE_ADDRESS = "127.0.0.1:55432"
ADMIN_REF = "postgresql://std_admin:adm-pw@dbhost:5433/stdref"


# --------------------------------------------------------------------------- the faked worlds


class FakeResult:
    """The result of `conn.execute(...)`: fixed rows behind fetchone()/fetchall()."""

    def __init__(self, rows: list[Any]) -> None:
        self.rows = rows

    def fetchone(self) -> Any:
        return self.rows[0] if self.rows else None

    def fetchall(self) -> list[Any]:
        return list(self.rows)


class FakeConn:
    """A psycopg connection answered from the FakePg table of its (host, user, database)."""

    def __init__(self, url: str, pg: FakePg) -> None:
        self.pg = pg
        parts = urlsplit(url)
        db = parts.path.lstrip("/")
        if (parts.hostname or "").startswith("127.0.0.1"):  # the throwaway restore container
            self.table: dict[str, list[Any]] = {"query_to_xml": pg.restored.get(db, [])}
        elif parts.username == "std_admin":  # counts and database sizes through the admin URL
            self.table = {
                "query_to_xml": pg.counts.get(db, []),
                "pg_database_size": [(pg.db_size,)],
            }
        else:  # std_app on stdwork: the global advisory lock
            self.table = {
                "pg_try_advisory_lock_shared": [(pg.try_shared,)],
                "set_config": [(None,)],
            }
        self.executed: list[tuple[str, Any]] = []

    def __enter__(self) -> FakeConn:
        return self

    def __exit__(self, *exc: object) -> bool:
        return False

    def transaction(self) -> Any:
        return nullcontext()

    def commit(self) -> None:
        self.pg.commits += 1

    def execute(self, q: object, params: Any = None) -> FakeResult:
        text = str(q)
        self.executed.append((text, params))
        if self.pg.lock_raises and "pg_advisory_lock" in text and "_shared" not in text:
            raise psycopg.errors.LockNotAvailable("a run is active; backup skipped")
        for key, rows in self.table.items():
            if key in text:
                return FakeResult(rows)
        return FakeResult([])


class FakePg:
    """The stand-in of `psycopg.connect` inside standard.ops.backup."""

    def __init__(self) -> None:
        self.counts: dict[str, list[Any]] = {}  # database -> rows of COUNTS_SQL
        self.restored: dict[str, list[Any]] = {}  # database -> rows on the throwaway container
        self.db_size = 1000
        self.try_shared = True
        self.lock_raises = False
        self.down = False
        self.connects: list[str] = []
        self.conns: list[FakeConn] = []
        self.commits = 0

    def __call__(self, url: str, **kwargs: Any) -> FakeConn:
        self.connects.append(url)
        if self.down:
            raise psycopg.OperationalError("stdwork is down")
        conn = FakeConn(url, self)
        self.conns.append(conn)
        return conn


class FakeRun:
    """The stand-in of `subprocess.run`: canned docker/pg_dump results, every call recorded."""

    def __init__(self) -> None:
        self.calls: list[tuple[tuple[str, ...], dict[str, Any]]] = []
        self.images_rc = 0
        self.images_out = "refdb-image:latest"
        self.run_rc = 0
        self.createdb_rc = 0
        self.restore_rc = 0
        self.dump_rc = 0
        self.dump_err = b"pg_dump: error: connection to server failed"
        self.dump_bytes = DUMP_BYTES
        self.ready = [0]  # pg_isready return codes, the last one repeated
        self.leaked = ""  # stdout of `docker ps -aq`
        self.stdin_of: dict[str, bytes] = {}  # db -> bytes fed to pg_restore

    def __call__(self, cmd: list[str], **kw: Any) -> subprocess.CompletedProcess[Any]:
        cmd_t = tuple(cmd)
        self.calls.append((cmd_t, kw))
        rc, out, err = 0, "", ""
        if "pg_dump" in cmd_t:
            rc, err = self.dump_rc, self.dump_err
            if rc == 0 and kw.get("stdout") is not None:
                kw["stdout"].write(self.dump_bytes)
        elif "pg_isready" in cmd_t:
            rc = self.ready.pop(0) if len(self.ready) > 1 else self.ready[0]
            err = "pg_isready: no response" if rc else "accepting connections"
        elif cmd_t[:2] == ("docker", "port"):
            out = f"{RESTORE_ADDRESS}\n"
        elif cmd_t[:2] == ("docker", "ps"):
            out = self.leaked
        elif cmd_t[:2] == ("docker", "run"):
            rc = self.run_rc
            if rc:
                out, err = "", "docker: Cannot connect to the Docker daemon"
            else:
                out = "ctr-1\n"
        elif "pg_restore" in cmd_t:
            self.stdin_of[cmd_t[cmd_t.index("-d") + 1]] = kw["stdin"].read()
            rc, err = self.restore_rc, "pg_restore: error: bad dump" if self.restore_rc else ""
        elif "createdb" in cmd_t:
            rc = self.createdb_rc
            err = "createdb: error: database creation failed" if self.createdb_rc else ""
        elif "config" in cmd_t:
            rc = self.images_rc
            out = f"{self.images_out}\n"
            err = "compose config failed" if self.images_rc else ""
        text = bool(kw.get("text"))

        def fit(x: str | bytes) -> Any:
            raw = x if isinstance(x, bytes) else str(x).encode()
            return raw.decode() if text else raw

        return subprocess.CompletedProcess(list(cmd), rc, fit(out), fit(err))


def patch_world(
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[FakePg, FakeRun, list[tuple[str, Any]], dict[str, int]]:
    """Swap the database, the subprocesses, the disk reading, the sleeps and events.record
    inside backup.py for fakes; returns (pg, docker, events, disk), `disk["free"]` sets it."""
    pg, docker, events = FakePg(), FakeRun(), []
    disk = {"free": 10**12}
    monkeypatch.setattr(backup.psycopg, "connect", pg)
    monkeypatch.setattr(backup.subprocess, "run", docker)
    monkeypatch.setattr(backup.shutil, "disk_usage", lambda p: SimpleNamespace(free=disk["free"]))
    monkeypatch.setattr(backup.time, "sleep", lambda s: None)

    def record(
        work_conn: Any,
        actor: Any,
        action: str,
        subject_kind: str,
        subject_id: str,
        *,
        reason: str | None = None,
        evidence: dict[str, Any] | None = None,
        payload: dict[str, Any] | None = None,
    ) -> int:
        events.append((action, payload))
        return len(events)

    monkeypatch.setattr(backup.events, "record", record)
    return pg, docker, events, disk


def settings_for(tmp_path: Path, **keys: Any) -> Settings:
    values: dict[str, Any] = {
        "std_admin_url": ADMIN,
        "std_ref_url": REF,
        "std_work_url": WORK,
        "backup_dir": tmp_path / "bk",
    }
    with chdir(tmp_path):  # no .env here: the owner's file is never read (03 §3)
        return Settings(**{**values, **keys})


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


def n_calls(docker: FakeRun, *fragments: str) -> int:
    return sum(all(f in cmd for f in fragments) for cmd, _ in docker.calls)


def restored_like(counts: dict[str, dict[str, int]]) -> dict[str, list[Any]]:
    return {db: [(t, str(n)) for t, n in tables.items()] for db, tables in counts.items()}


def patch_orphans(monkeypatch: pytest.MonkeyPatch, report: dict[str, Any]) -> None:
    monkeypatch.setattr(backup.orphans, "check", lambda s: (report, {}))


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
    # November's first name is 20261105 (kept by the monthly rule); 20261111 is before the
    # cutoff and is not the monthly first: dropped, although its calendar month is the current.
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
        tmp_path,
        "20261111-030000",
        {"x.dump": b"1", "MANIFEST.json": b"{}"},
        marker=True,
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


# --------------------------------------------------------------------------- db urls and counts


def test_db_name_reads_the_database_of_the_url() -> None:
    assert backup._db_name(SecretStr(WORK)) == "stdwork"
    assert backup._db_name(SecretStr(ADMIN)) == "postgres"


def test_db_url_keeps_the_credentials_of_the_url() -> None:
    assert backup._db_url(SecretStr(ADMIN), "stdref") == ADMIN_REF


def test_counts_returns_the_row_counts_as_ints(monkeypatch: pytest.MonkeyPatch) -> None:
    pg, _, _, _ = patch_world(monkeypatch)
    pg.counts = {"stdref": [("public.a", "3"), ("public.b", 7)]}
    assert backup.counts(ADMIN_REF) == {"public.a": 3, "public.b": 7}


# --------------------------------------------------------------------------- _run, _dump, ready


def test_run_passes_the_command_and_never_checks(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    seen: dict[str, Any] = {}

    def fake_run(cmd: list[str], **kw: Any) -> subprocess.CompletedProcess[str]:
        seen["cmd"], seen["kw"] = cmd, kw
        return subprocess.CompletedProcess(cmd, 3, stdout="out")

    monkeypatch.setattr(backup.subprocess, "run", fake_run)
    result = backup._run(["true"], cwd=str(tmp_path))
    assert result.returncode == 3
    assert seen["cmd"] == ["true"]
    assert seen["kw"]["check"] is False
    assert seen["kw"]["cwd"] == str(tmp_path)


def test_dump_writes_the_pg_dump_stdout_to_a_0600_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    pg, docker, _, _ = patch_world(monkeypatch)
    target = tmp_path / "stdref.dump"
    backup._dump("stdref", target)
    assert target.read_bytes() == DUMP_BYTES
    assert target.stat().st_mode & 0o777 == 0o600
    cmd, kw = docker.calls[0]
    assert cmd == (
        *backup.COMPOSE,
        "exec",
        "-T",
        "refdb",
        "pg_dump",
        "-Fc",
        "-U",
        "std_admin",
        "stdref",
    )
    assert kw["stderr"] is subprocess.PIPE


def test_dump_failure_names_the_database_the_exit_and_the_stderr(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _, docker, _, _ = patch_world(monkeypatch)
    docker.dump_rc, docker.dump_err = 2, b"boom " * 90 + b"|TAIL|"
    target = tmp_path / "stdref.dump"
    with pytest.raises(backup.OpsError) as raised:
        backup._dump("stdref", target)
    assert "pg_dump of stdref exited 2" in str(raised.value)
    assert "|TAIL|" in str(raised.value)
    assert "docker/refdb" in str(raised.value)
    assert target.read_bytes() == b""


def test_wait_ready_returns_when_pg_isready_succeeds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, docker, _, _ = patch_world(monkeypatch)
    docker.ready = [1, 1, 0]
    backup._wait_ready("ctr-1")
    assert n_calls(docker, "pg_isready") == 3


def test_wait_ready_gives_up_after_120_probes(monkeypatch: pytest.MonkeyPatch) -> None:
    _, docker, _, _ = patch_world(monkeypatch)
    docker.ready = [1]
    with pytest.raises(backup.OpsError, match="did not become ready"):
        backup._wait_ready("ctr-1")
    assert n_calls(docker, "pg_isready") == 120


# --------------------------------------------------------------------------- writer_lock


def test_writer_lock_runs_without_the_lock_when_stdwork_is_down(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    pg, _, _, _ = patch_world(monkeypatch)
    pg.down = True
    ran = False
    with backup.writer_lock(settings_for(tmp_path)):
        ran = True
    assert ran
    assert capsys.readouterr().err == ""


def test_writer_lock_free_path_says_nothing_and_waits_for_nothing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    pg, _, _, _ = patch_world(monkeypatch)
    waits: list[dict[str, Any]] = []
    monkeypatch.setattr(backup.lockwait, "acquire", lambda conn, *a, **kw: waits.append(kw))
    with backup.writer_lock(settings_for(tmp_path)):
        pass
    assert any("pg_try_advisory_lock_shared" in q for c in pg.conns for q, _ in c.executed)
    assert waits == []
    assert capsys.readouterr().err == ""


def test_writer_lock_contended_says_so_and_waits_for_the_holder(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    pg, _, _, _ = patch_world(monkeypatch)
    pg.try_shared = False
    waits: list[dict[str, Any]] = []
    monkeypatch.setattr(backup.lockwait, "acquire", lambda conn, *a, **kw: waits.append(kw))
    settings = settings_for(tmp_path)
    ran = False
    with backup.writer_lock(settings):
        ran = True
    assert ran
    assert "waiting for `std ops backup` to finish" in capsys.readouterr().err
    assert waits[0]["name"] == "std.global"
    assert waits[0]["wait_s"] == settings.std_lock_wait_s


# --------------------------------------------------------------------------- std ops backup


def test_backup_without_backup_dir_is_refused(tmp_path: Path) -> None:
    with pytest.raises(backup.OpsError, match="BACKUP_DIR is not set"):
        backup.backup(settings_for(tmp_path, backup_dir=None))


def test_backup_exits_6_when_a_run_holds_the_lock(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    pg, docker, events, _ = patch_world(monkeypatch)
    pg.lock_raises = True
    assert backup.backup(settings_for(tmp_path)) == backup.EXIT_RUN_ACTIVE
    assert "a run is active; backup skipped" in capsys.readouterr().err
    assert events == []
    assert n_calls(docker, "pg_dump") == 0
    assert not (tmp_path / "bk").exists()


def test_backup_first_run_writes_a_complete_folder_and_records_the_event(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    pg, docker, events, _ = patch_world(monkeypatch)
    pg.counts = {"stdref": [("public.a", "2")], "stdwork": [("public.b", "5")]}
    settings = settings_for(tmp_path)
    assert backup.backup(settings) == 0
    out = capsys.readouterr()
    assert "0 old backups deleted" in out.out
    assert out.err == ""
    found = backup.folders(settings.backup_dir or Path("."))
    assert len(found) == 1
    folder = found[0]
    assert (folder / "stdref.dump").read_bytes() == DUMP_BYTES
    assert not (folder / backup.INCOMPLETE).exists()
    for name in ("stdref.dump", "stdwork.dump", "MANIFEST.json", "SHA256SUMS"):
        assert (folder / name).stat().st_mode & 0o777 == 0o600
    manifest = json.loads((folder / "MANIFEST.json").read_text(encoding="utf-8"))
    assert manifest["databases"] == {"stdref": {"public.a": 2}, "stdwork": {"public.b": 5}}
    assert backup.sha_mismatches(folder) == []
    assert [a for a, _ in events] == ["ops.backup"]
    payload = events[0][1]
    assert payload is not None and payload["folder"] == folder.name
    assert {(f["name"], f["sha256"]) for f in payload["files"]} == {
        (n, backup.sha256_of(folder / n)) for n in ("stdref.dump", "stdwork.dump", "MANIFEST.json")
    }
    lock_sqls = [(q, p) for c in pg.conns for q, p in c.executed]
    assert ("SELECT pg_advisory_lock(hashtext('std.global'))", None) in lock_sqls
    assert ("SELECT set_config('lock_timeout', %s, false)", ["3600s"]) in lock_sqls
    assert any("client_connection_check_interval" in q for q, _ in lock_sqls)
    assert n_calls(docker, "pg_dump") == 2


def test_backup_prunes_old_dailies_and_records_the_prune_event(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    pg, _, events, _ = patch_world(monkeypatch)
    pg.counts = {"stdref": [], "stdwork": []}
    bk = tmp_path / "bk"
    bk.mkdir()
    plant_folder(bk, "20200101-030000", {"x.dump": b"1", "MANIFEST.json": b"{}"})
    plant_folder(bk, "20200105-030000", {"x.dump": b"12345", "MANIFEST.json": b"{}"})
    assert backup.backup(settings_for(tmp_path)) == 0
    assert "1 old backups deleted" in capsys.readouterr().out
    assert [a for a, _ in events] == ["ops.backup", "ops.backup_prune"]
    deleted = events[1][1]["deleted"]
    assert deleted[0]["folder"] == "20200105-030000"
    assert {f["name"] for f in deleted[0]["files"]} == {
        "MANIFEST.json",
        "SHA256SUMS",
        "x.dump",
    }
    assert "20200105-030000" not in [f.name for f in backup.folders(bk)]
    assert "20200101-030000" in [f.name for f in backup.folders(bk)]


def test_backup_dump_failure_removes_the_half_built_folder(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    pg, docker, events, _ = patch_world(monkeypatch)
    pg.counts = {"stdref": [], "stdwork": []}
    docker.dump_rc, docker.dump_err = 1, b"pg_dump: error: FATAL: boom"
    settings = settings_for(tmp_path)
    with pytest.raises(backup.OpsError, match="pg_dump of stdref exited 1"):
        backup.backup(settings)
    assert list((settings.backup_dir or Path(".")).iterdir()) == []
    assert events == []


def test_backup_reports_prune_failure_but_keeps_both_events(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    pg, _, events, _ = patch_world(monkeypatch)
    pg.counts = {"stdref": [], "stdwork": []}
    bk = tmp_path / "bk"
    bk.mkdir()
    plant_folder(bk, "20200101-030000", {"x.dump": b"1", "MANIFEST.json": b"{}"})
    rot = plant_folder(bk, "20200105-030000", {"x.dump": b"1", "MANIFEST.json": b"{}"}, sums=False)
    (rot / "SHA256SUMS").write_bytes(b"\xff\xfe not utf-8\n")
    settings = settings_for(tmp_path)
    with pytest.raises(backup.OpsError, match="complete but prune failed"):
        backup.backup(settings)
    assert [a for a, _ in events] == ["ops.backup", "ops.backup_prune"]
    payload = events[1][1]
    assert isinstance(payload["error"], str) and "is not readable" in payload["error"]
    newest = backup.complete(bk)[-1]
    assert backup.sha_mismatches(newest) == []  # the backup itself is complete and kept


def test_backup_first_disk_check_needs_twice_both_databases(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    pg, _, _, disk = patch_world(monkeypatch)
    pg.db_size = 1000  # 2 * (1000 + 1000) needed
    disk["free"] = 3999
    settings = settings_for(tmp_path)
    with pytest.raises(backup.OpsError) as raised:
        backup.backup(settings)
    assert "only 3999 bytes are free in BACKUP_DIR, 4000 are needed" in str(raised.value)
    assert backup.folders(settings.backup_dir or Path(".")) == []


def test_backup_disk_check_needs_twice_the_last_backup_size(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    pg, _, _, disk = patch_world(monkeypatch)
    pg.counts = {"stdref": [], "stdwork": []}
    bk = tmp_path / "bk"
    bk.mkdir()
    yesterday = plant_folder(
        bk,
        day_stamp(1),
        {"stdref.dump": b"0" * 100, "stdwork.dump": b"0" * 100, "MANIFEST.json": b"{}"},
    )
    need = 2 * backup._folder_size(yesterday)
    disk["free"] = need - 1
    settings = settings_for(tmp_path)
    with pytest.raises(backup.OpsError) as raised:
        backup.backup(settings)
    assert f"{need} are needed" in str(raised.value)
    disk["free"] = need
    assert backup.backup(settings) == 0
    assert backup.sha_mismatches(backup.complete(bk)[-1]) == []


# --------------------------------------------------------------------------- std ops restore-test


def plant_pair(base: Path, name: str, counts: dict[str, dict[str, int]]) -> Path:
    return plant_folder(
        base,
        name,
        {
            "stdref.dump": b"REFDUMP",
            "stdwork.dump": b"WORKDUMP",
            "MANIFEST.json": json.dumps({"created": "x", "databases": counts}).encode(),
        },
    )


def test_restore_test_without_a_complete_backup_is_refused(tmp_path: Path) -> None:
    with pytest.raises(backup.OpsError, match="BACKUP_DIR is not set"):
        backup.restore_test(settings_for(tmp_path, backup_dir=None))
    with pytest.raises(backup.OpsError, match="holds no complete backup"):
        backup.restore_test(settings_for(tmp_path))


def test_restore_test_refuses_a_corrupted_dump_before_restoring(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _, docker, events, _ = patch_world(monkeypatch)
    bk = tmp_path / "bk"
    bk.mkdir()
    plant_pair(bk, day_stamp(2), {"stdref": {"public.a": 1}})
    newest = plant_pair(bk, day_stamp(1), {"stdref": {"public.a": 2}, "stdwork": {"public.b": 5}})
    (newest / "stdref.dump").write_bytes(b"REFdump")  # one byte differs from SHA256SUMS
    assert backup.restore_test(settings_for(tmp_path)) == 1
    err = capsys.readouterr()
    assert f"SHA-256 mismatch: {newest.name}/stdref.dump differs from SHA256SUMS" in err.err
    assert n_calls(docker, "docker", "run") == 0  # nothing was restored (the plan, step order)
    assert n_calls(docker, "docker", "rm") == 0
    action, payload = events[0]
    assert action == "ops.restore_test"
    assert payload["backup"] == newest.name and payload["ok"] is False


def test_restore_test_ok_compares_counts_and_removes_the_container(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    pg, docker, events, _ = patch_world(monkeypatch)
    counts = {"stdref": {"public.a": 2}, "stdwork": {"public.b": 5}}
    pg.restored = restored_like(counts)
    patch_orphans(monkeypatch, {"orphans": {"count": 0}})
    bk = tmp_path / "bk"
    bk.mkdir()
    plant_pair(bk, day_stamp(2), {"stdref": {"public.a": 99}})  # an older decoy
    newest = plant_pair(bk, day_stamp(1), counts)
    assert backup.restore_test(settings_for(tmp_path)) == 0
    assert f"restore-test: {newest.name} ok" in capsys.readouterr().out
    assert n_calls(docker, "docker", "rm", "-f", "-v", "ctr-1") == 1
    assert docker.stdin_of == {"stdref": b"REFDUMP", "stdwork": b"WORKDUMP"}
    assert events == [
        (
            "ops.restore_test",
            {"backup": newest.name, "ok": True, "problems": [], "orphans": {}},
        )
    ]
    assert pg.commits == 1


def test_restore_test_reports_every_row_count_difference(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    pg, docker, _, _ = patch_world(monkeypatch)
    pg.restored = {
        "stdref": [("public.a", "2"), ("public.b", "1")],  # extra table with rows
        "stdwork": [],
    }
    bk = tmp_path / "bk"
    bk.mkdir()
    plant_pair(bk, day_stamp(1), {"stdref": {"public.a": 2, "public.c": 3}, "stdwork": {}})
    assert backup.restore_test(settings_for(tmp_path)) == 1
    err = capsys.readouterr().err
    assert "row count differs in stdref public.b: manifest None, restored 1" in err
    assert "row count differs in stdref public.c: manifest 3, restored None" in err
    assert "row count differs in stdref public.a" not in err
    assert n_calls(docker, "docker", "rm", "-f", "-v", "ctr-1") == 1


def test_restore_test_createdb_failure_is_a_problem_but_cleans_up(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    pg, docker, _, _ = patch_world(monkeypatch)
    pg.restored = restored_like({"stdwork": {"public.b": 5}})
    docker.createdb_rc = 1
    bk = tmp_path / "bk"
    bk.mkdir()
    plant_pair(bk, day_stamp(1), {"stdref": {"public.a": 2}, "stdwork": {"public.b": 5}})
    assert backup.restore_test(settings_for(tmp_path)) == 1
    assert "restore of stdref failed: createdb: error" in capsys.readouterr().err
    assert n_calls(docker, "docker", "rm", "-f", "-v", "ctr-1") == 1


def test_restore_test_images_failure_raises(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _, docker, _, _ = patch_world(monkeypatch)
    docker.images_rc = 1
    bk = tmp_path / "bk"
    bk.mkdir()
    plant_pair(bk, day_stamp(1), {"stdref": {}, "stdwork": {}})
    with pytest.raises(backup.OpsError, match="config --images.*failed"):
        backup.restore_test(settings_for(tmp_path))


def test_restore_test_docker_run_failure_raises_without_cleanup(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _, docker, _, _ = patch_world(monkeypatch)
    docker.run_rc = 1
    bk = tmp_path / "bk"
    bk.mkdir()
    plant_pair(bk, day_stamp(1), {"stdref": {}, "stdwork": {}})
    with pytest.raises(backup.OpsError, match="docker run failed"):
        backup.restore_test(settings_for(tmp_path))
    assert n_calls(docker, "docker", "rm", "-f", "-v", "ctr-1") == 0


def test_restore_test_removes_leaked_containers_before_the_new_one(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    pg, docker, _, _ = patch_world(monkeypatch)
    pg.restored = restored_like({"stdref": {}, "stdwork": {}})
    patch_orphans(monkeypatch, {})
    docker.leaked = "ca\ncb\n"
    bk = tmp_path / "bk"
    bk.mkdir()
    plant_pair(bk, day_stamp(1), {"stdref": {}, "stdwork": {}})
    assert backup.restore_test(settings_for(tmp_path)) == 0
    seq = [cmd[-1] for cmd, _ in docker.calls if cmd[:2] == ("docker", "rm")]
    assert seq == ["ca", "cb", "ctr-1"]  # the leaked ones before the new one, removed after too


def test_restore_test_reports_orphans_of_the_restored_pair(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    pg, docker, events, _ = patch_world(monkeypatch)
    pg.restored = restored_like({"stdref": {}, "stdwork": {}})
    patch_orphans(monkeypatch, {"pairs": {"count": 3}, "dups": {"count": 0}})
    bk = tmp_path / "bk"
    bk.mkdir()
    plant_pair(bk, day_stamp(1), {"stdref": {}, "stdwork": {}})
    assert backup.restore_test(settings_for(tmp_path)) == 1
    assert "orphan-check of the restored pair: pairs: 3" in capsys.readouterr().err
    assert events[0][1]["orphans"] == {"pairs": {"count": 3}}


def test_restore_test_raises_when_the_container_never_becomes_ready(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _, docker, _, _ = patch_world(monkeypatch)
    docker.ready = [1]
    bk = tmp_path / "bk"
    bk.mkdir()
    plant_pair(bk, day_stamp(1), {"stdref": {}, "stdwork": {}})
    with pytest.raises(backup.OpsError, match="did not become ready"):
        backup.restore_test(settings_for(tmp_path))
    assert n_calls(docker, "docker", "rm", "-f", "-v", "ctr-1") == 1  # finally: always removed
