"""`std ops backup` and `std ops restore-test` (40-phase-3.md P3-S09; D20a, #122).

`backup` takes the exclusive global lock on stdwork (a running `std run` holds it shared), dumps
stdref and stdwork with the pg_dump inside the reference server's container, writes `SHA256SUMS`
and `MANIFEST.json`, prunes old backups and records the events. `restore-test` verifies the newest
backup, restores it into a throwaway container, compares every table's row count with the manifest,
runs the orphan check on the restored pair, and removes the container.

The plan names no key of `MANIFEST.json` or of an event payload (owner items). The manifest is
`{"created": ..., "databases": {db name: {"schema.table": row count}}}`. The compose file is
`docker/refdb/compose.yml` relative to the working directory, as the owner's crontab runs from the
project folder (90-owner-actions.md); `COMPOSE_PROJECT_NAME` selects the project.
`writer_lock` is the other side of D20a: every writing command holds the shared lock while it runs.
ponytail: the throwaway container keeps its data in an anonymous volume that `docker rm -v` removes.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import time
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import psycopg
from pydantic import SecretStr

from standard import events
from standard.config import Settings
from standard.db import lockwait
from standard.ops import orphans

ACTOR = events.Actor("std ops backup", "system")
EXIT_RUN_ACTIVE = 6  # plan: "a run is active; backup skipped"
FOLDER = re.compile(r"^\d{8}-\d{6}$")  # BACKUP_DIR/<YYYYMMDD-HHMMSS>/
SUM_LINE = re.compile(r"^([0-9a-f]{64}) [ *]?(.+)$")
COMPOSE = ["docker", "compose", "-f", "docker/refdb/compose.yml"]
LABEL = "std.restore-test=1"
KEEP_DAYS = 7  # #122: every backup of the last 7 days (today and the 6 days before)
INCOMPLETE = ".incomplete"  # marker inside a folder until its SHA256SUMS is written
LOCK_SQL = "SELECT pg_advisory_lock(hashtext('std.global'))"
SHARED_SQL = "SELECT pg_advisory_lock_shared(hashtext('std.global'))"
TRY_SHARED_SQL = "SELECT pg_try_advisory_lock_shared(hashtext('std.global'))"
COUNTS_SQL = (  # `SELECT count(*)` of every base table, in one statement
    "SELECT table_schema || '.' || table_name, (xpath('/row/c/text()', query_to_xml("
    "format('SELECT count(*) AS c FROM %I.%I', table_schema, table_name), false, true, '')))"
    "[1]::text::bigint FROM information_schema.tables WHERE table_type = 'BASE TABLE' "
    "AND table_schema NOT IN ('pg_catalog', 'information_schema') ORDER BY 1"
)


class OpsError(Exception):
    """A failure with its fix in the message (J11); the CLI prints it and exits 1."""


def retention(names: Iterable[str], today: date) -> set[str]:
    """The backup folder names to keep: the last 7 days, and the first backup of each month."""
    cutoff = f"{today - timedelta(days=KEEP_DAYS - 1):%Y%m%d}"
    names = sorted(names)
    first: dict[str, str] = {}
    for name in names:
        first.setdefault(name[:6], name)
    return {n for n in names if n[:8] >= cutoff or first[n[:6]] == n}


@contextmanager
def writer_lock(settings: Settings) -> Iterator[None]:
    """Hold the shared global lock on stdwork while a writing command runs (plan, "Global lock").
    Waits up to `STD_LOCK_WAIT_S` while `std ops backup` holds the exclusive lock and says so; on
    timeout the shared helper (#285-9) names the holder's pid, says to retry, and exits nonzero.
    The lock ends with the connection. ponytail: if stdwork is unreachable the command runs
    without the lock and reports that database itself."""
    try:
        conn = psycopg.connect(settings.std_work_url.get_secret_value(), autocommit=True)
    except psycopg.Error:
        conn = None
    if conn is None:
        yield
        return
    with conn:
        row = conn.execute(TRY_SHARED_SQL).fetchone()
        if not (row and row[0]):
            print(
                "std: waiting for `std ops backup` to finish (it holds the global lock)...",
                file=sys.stderr,
                flush=True,
            )
            lockwait.acquire(
                conn,
                SHARED_SQL,
                [],
                name="std.global",
                holder=lockwait.key_holder("std.global"),
                url=settings.std_work_url.get_secret_value(),
                wait_s=settings.std_lock_wait_s,
            )
        yield


def folders(backup_dir: Path) -> list[Path]:
    """The backup folders of `backup_dir` (real folders named like a backup), oldest first."""
    if not backup_dir.is_dir():
        return []
    return sorted(
        p
        for p in backup_dir.iterdir()
        if p.is_dir() and not p.is_symlink() and FOLDER.match(p.name)
    )


def made_by_tool(folders_: list[Path]) -> list[Path]:
    """The finished-or-nearly folders that hold the tool's `MANIFEST.json` and no `.incomplete`
    marker; the others are someone else's or a killed backup's (`prune` handles the marked ones)."""
    return [
        f for f in folders_ if (f / "MANIFEST.json").is_file() and not (f / INCOMPLETE).exists()
    ]


def complete(backup_dir: Path) -> list[Path]:
    """The finished backups, oldest first: `SHA256SUMS` is written last, so a folder that a killed
    backup left has none."""
    return [f for f in made_by_tool(folders(backup_dir)) if (f / "SHA256SUMS").is_file()]


def _write(path: Path, data: bytes) -> None:
    """A new file readable by its owner only (the dumps hold personal data); the mode is set here,
    not left to the umask."""
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f:
        f.write(data)


def sums(folder: Path) -> dict[str, str]:
    """File name -> SHA-256 of `folder/SHA256SUMS` (sha256sum format)."""
    found: dict[str, str] = {}
    for line in (folder / "SHA256SUMS").read_text(encoding="utf-8").splitlines():
        if m := SUM_LINE.match(line.strip()):
            found[m[2]] = m[1]
    return found


def sha256_of(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def sha_mismatches(folder: Path) -> list[str]:
    """One message for each file of `SHA256SUMS` that is missing or has another SHA-256."""
    bad = []
    for name, sha in sums(folder).items():
        path = folder / name
        if not path.is_file():
            bad.append(f"SHA-256 mismatch: {folder.name}/{name} is missing")
        elif sha256_of(path) != sha:
            bad.append(f"SHA-256 mismatch: {folder.name}/{name} differs from SHA256SUMS")
    return bad


def prune(
    backup_dir: Path, today: date, deleted: list[dict[str, Any]] | None = None
) -> list[dict[str, Any]]:
    """Delete the backups that `retention` drops (#122 allows it), and the folders that a killed
    backup left (marked `.incomplete`) when they are older than the oldest kept backup. Returns
    what was deleted: folder, and the name, size and SHA-256 (from SHA256SUMS) of each file.
    `deleted` collects them as they go, so a failure part-way still reports what is gone."""
    deleted = [] if deleted is None else deleted
    failed: list[str] = []
    all_ = folders(backup_dir)
    names = [f.name for f in made_by_tool(all_)]
    keep = retention(names, today)
    partial = [f.name for f in all_ if (f / INCOMPLETE).exists() and keep and f.name < min(keep)]
    for name in sorted(set(names) - keep | set(partial)):
        folder = backup_dir / name
        try:
            listed = sums(folder) if (folder / "SHA256SUMS").is_file() else {}
        except UnicodeDecodeError as exc:  # bit rot: keep the folder, go on with the others (F15)
            failed.append(f"{name}/SHA256SUMS is not readable ({exc})")
            continue
        files = [
            {"name": p.name, "size": p.stat().st_size, "sha256": listed.get(p.name)}
            for p in sorted(folder.iterdir())
            if p.is_file()
        ]
        shutil.rmtree(folder)
        deleted.append({"folder": name, "files": files})
    if failed:
        raise OSError("; ".join(failed))
    return deleted


def _run(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[Any]:
    # C5: reason=the plan (P3-S09) names these docker commands, no input is a shell string;
    # approved=owner plan 40-phase-3.md; review=2027-05-18
    return subprocess.run(cmd, check=False, **kwargs)  # noqa: S603


def _db_url(url: SecretStr, db: str) -> str:
    """`url` with another database (the admin role reads every table; std_app may not)."""
    return urlsplit(url.get_secret_value())._replace(path=f"/{db}").geturl()


def _db_name(url: SecretStr) -> str:
    return urlsplit(url.get_secret_value()).path.lstrip("/")


def counts(url: str) -> dict[str, int]:
    with psycopg.connect(url, autocommit=True) as conn:
        return {str(q): int(n) for q, n in conn.execute(COUNTS_SQL).fetchall()}


def _folder_size(folder: Path) -> int:
    return sum(p.stat().st_size for p in folder.iterdir() if p.is_file())


def _check_disk(settings: Settings, backup_dir: Path, names: tuple[str, ...]) -> None:
    """G2: free space of `backup_dir` >= 2 x the last backup, or for the first backup 2 x both
    databases."""
    old = complete(backup_dir)
    if old:
        need = 2 * _folder_size(old[-1])
    else:
        need = 0
        for db in names:
            with psycopg.connect(_db_url(settings.std_admin_url, db), autocommit=True) as conn:
                row = conn.execute("SELECT pg_database_size(current_database())").fetchone()
                need += 2 * int(row[0]) if row else 0
    free = shutil.disk_usage(backup_dir).free
    if free < need:
        raise OpsError(
            f"only {free} bytes are free in BACKUP_DIR, {need} are needed. "
            "Fix: free space there or point BACKUP_DIR at a larger disk"
        )


def _dump(db: str, path: Path) -> None:
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as out:
        r = _run(
            [*COMPOSE, "exec", "-T", "refdb", "pg_dump", "-Fc", "-U", "std_admin", db],
            stdout=out,
            stderr=subprocess.PIPE,
        )
    if r.returncode:
        raise OpsError(
            f"pg_dump of {db} exited {r.returncode}: {r.stderr.decode(errors='replace')[-500:]} "
            "Fix: start docker/refdb (`docker compose -f docker/refdb/compose.yml up -d`) and run "
            "from the project folder"
        )


def backup(settings: Settings) -> int:
    """Run `std ops backup`. Returns 0, or 6 when a run kept the lock for the whole wait."""
    backup_dir = settings.backup_dir
    if backup_dir is None:
        raise OpsError("BACKUP_DIR is not set. Fix: set BACKUP_DIR in .env to a folder")
    names = (_db_name(settings.std_ref_url), _db_name(settings.std_work_url))
    with psycopg.connect(settings.std_work_url.get_secret_value(), autocommit=True) as work:
        work.execute(
            "SELECT set_config('lock_timeout', %s, false)", [f"{settings.std_backup_lock_wait_s}s"]
        )
        # Postgres does not see a dead client while its backend waits for a lock: without this the
        # request of a killed backup stays queued and blocks every new writer (F10)
        work.execute("SELECT set_config('client_connection_check_interval', '1s', false)")
        try:
            work.execute(LOCK_SQL)
        except psycopg.errors.LockNotAvailable:
            print(
                "error: a run is active; backup skipped. Fix: wait until the run ends, or raise "
                "STD_BACKUP_LOCK_WAIT_S",
                file=sys.stderr,
            )
            return EXIT_RUN_ACTIVE
        backup_dir.mkdir(parents=True, exist_ok=True)
        _check_disk(settings, backup_dir, names)
        now = datetime.now().astimezone()
        folder = backup_dir / f"{now:%Y%m%d-%H%M%S}"
        # made under a hidden name with its marker, then renamed: a killed backup never leaves a
        # folder without the marker. ponytail: a kill before the rename leaves `.new-*` behind
        building = backup_dir / f".new-{folder.name}"
        building.mkdir(mode=0o700)
        _write(building / INCOMPLETE, b"")
        building.rename(folder)
        try:
            found = {db: counts(_db_url(settings.std_admin_url, db)) for db in names}
            for db in names:
                _dump(db, folder / f"{db}.dump")
            manifest = {"created": now.isoformat(), "databases": found}
            _write(folder / "MANIFEST.json", json.dumps(manifest, indent=1).encode())
            files = sorted(p for p in folder.iterdir() if p.is_file() and p.name != INCOMPLETE)
            _write(
                folder / "SHA256SUMS",
                "".join(f"{sha256_of(p)}  {p.name}\n" for p in files).encode(),
            )
            (folder / INCOMPLETE).unlink()
        except Exception:
            shutil.rmtree(folder)  # our own half-written folder: restore-test must not pick it up
            raise
        deleted: list[dict[str, Any]] = []
        prune_error = ""
        try:
            prune(backup_dir, now.date(), deleted)
        except OSError as exc:  # the backup is complete: record it, then fail loudly (F12)
            prune_error = f"{type(exc).__name__}: {exc}"
        listed = sums(folder)
        with work.transaction():
            payload = {
                "folder": folder.name,
                "files": [
                    {"name": p.name, "size": p.stat().st_size, "sha256": listed[p.name]}
                    for p in sorted(folder.iterdir())
                    if p.name in listed
                ],
            }
            events.record(work, ACTOR, "ops.backup", "ops", "backup", payload=payload)
            if deleted or prune_error:
                payload = {"deleted": deleted}
                if prune_error:
                    payload["error"] = prune_error
                events.record(work, ACTOR, "ops.backup_prune", "ops", "backup", payload=payload)
        if prune_error:
            raise OpsError(
                f"the backup {folder.name} is complete but prune failed ({prune_error}). "
                "Fix: make the folder removable (owner, mode) or delete it by hand"
            )
    print(f"std ops backup: {folder} ({len(deleted)} old backups deleted)")
    return 0


def _wait_ready(container: str) -> None:
    """The entrypoint's temporary server listens on the socket only; TCP means the final one."""
    for _ in range(120):
        r = _run(
            ["docker", "exec", container, "pg_isready", "-h", "127.0.0.1", "-U", "postgres"],
            capture_output=True,
        )
        if r.returncode == 0:
            return
        time.sleep(1)
    raise OpsError("the throwaway container did not become ready. Fix: check `docker logs` of it")


def _restore_and_compare(
    settings: Settings, folder: Path, names: tuple[str, ...]
) -> tuple[list[str], dict[str, Any]]:
    """Restore both dumps into a throwaway container (always removed), compare the counts with
    the manifest, run the orphan check. Returns (problems, the non-empty orphan checks)."""
    manifest = json.loads((folder / "MANIFEST.json").read_text(encoding="utf-8"))["databases"]
    image = _run([*COMPOSE, "config", "--images"], capture_output=True, text=True)
    if image.returncode or not image.stdout.split():
        raise OpsError(f"`docker compose config --images` failed: {image.stderr[-500:]}")
    password = secrets.token_hex(16)
    run = _run(
        [
            "docker",
            "run",
            "-d",
            "--label",
            LABEL,
            "-e",
            f"POSTGRES_PASSWORD={password}",
            "-p",
            "127.0.0.1::5432",
            image.stdout.split()[0],
        ],
        capture_output=True,
        text=True,
    )
    if run.returncode:
        raise OpsError(f"docker run failed: {run.stderr[-500:]}. Fix: check that docker runs")
    container = run.stdout.strip()
    try:
        _wait_ready(container)
        port = _run(["docker", "port", container, "5432/tcp"], capture_output=True, text=True)
        address = port.stdout.splitlines()[0].strip()
        problems: list[str] = []
        urls = {}
        for db in names:
            urls[db] = f"postgresql://postgres:{password}@{address}/{db}"
            made = _run(
                ["docker", "exec", container, "createdb", "-U", "postgres", db],
                capture_output=True,
                text=True,
            )
            with (folder / f"{db}.dump").open("rb") as dump:
                r = _run(
                    [
                        "docker",
                        "exec",
                        "-i",
                        container,
                        "pg_restore",
                        "-U",
                        "postgres",
                        "-d",
                        db,
                        "--no-owner",
                        "--no-acl",
                        "--exit-on-error",
                    ],
                    stdin=dump,
                    capture_output=True,
                    text=True,
                )
            if made.returncode or r.returncode:
                problems.append(f"restore of {db} failed: {(made.stderr + r.stderr)[-500:]}")
                continue
            restored = counts(urls[db])
            for qname in sorted(manifest[db].keys() | restored.keys()):
                want, got = manifest[db].get(qname), restored.get(qname)
                if want != got:
                    problems.append(
                        f"row count differs in {db} {qname}: manifest {want}, restored {got}"
                    )
        found: dict[str, Any] = {}
        if not problems:
            restored_pair = settings.model_copy(
                update={
                    "std_ref_url": SecretStr(urls[names[0]]),
                    "std_work_url": SecretStr(urls[names[1]]),
                }
            )
            report, _ = orphans.check(restored_pair)
            found = {k: v for k, v in report.items() if v["count"]}
            problems += [
                f"orphan-check of the restored pair: {k}: {v['count']}" for k, v in found.items()
            ]
        return problems, found
    finally:
        _run(["docker", "rm", "-f", "-v", container], capture_output=True)


def restore_test(settings: Settings) -> int:
    """Run `std ops restore-test` on the newest backup. Returns 0, or 1 when a check failed."""
    if settings.backup_dir is None:
        raise OpsError("BACKUP_DIR is not set. Fix: set BACKUP_DIR in .env to a folder")
    found = complete(settings.backup_dir)
    if not found:
        raise OpsError("BACKUP_DIR holds no complete backup. Fix: run `std ops backup` first")
    folder = found[-1]
    # a run killed with SIGKILL cannot remove its container; ponytail: two runs at once would
    # remove each other's container (the owner's cron runs one)
    leaked = _run(
        ["docker", "ps", "-aq", "--filter", f"label={LABEL}"], capture_output=True, text=True
    )
    for container in leaked.stdout.split():
        _run(["docker", "rm", "-f", "-v", container], capture_output=True)
    names = (_db_name(settings.std_ref_url), _db_name(settings.std_work_url))
    problems = sha_mismatches(folder)  # before anything is restored
    orphan_found: dict[str, Any] = {}
    if not problems:
        problems, orphan_found = _restore_and_compare(settings, folder, names)
    payload = {
        "backup": folder.name,
        "ok": not problems,
        "problems": problems,
        "orphans": orphan_found,
    }
    with psycopg.connect(settings.std_work_url.get_secret_value()) as work:
        events.record(work, ACTOR, "ops.restore_test", "ops", "restore-test", payload=payload)
        work.commit()
    for problem in problems:
        print(f"error: {problem}", file=sys.stderr)
    print(f"std ops restore-test: {folder.name} {'failed' if problems else 'ok'}")
    return 1 if problems else 0
