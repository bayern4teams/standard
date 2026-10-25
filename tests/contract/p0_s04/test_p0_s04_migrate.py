"""P0-S04 contract tests T01-T03: the migration runner (10-phase-0.md P0-S04, 02 §5).

The tests drive `std db migrate` and `std db status` in a subprocess (03 §1.1) and check the outcome
in `public.schema_migrations` with their own SQL (D1). Expected checksums are the SHA-256 of the
migration files, computed by the test from the files themselves (L2).

T01 and T03 need a refdb on which nothing is migrated yet. The locked `refdb` fixture migrates in
its setup, so these tests start their own fresh refdb container in the test body through the same
locked helper the fixture uses (`support.containers._start_refdb`: pinned digest, loopback port,
`std.test=1` label, docker/refdb/init). T02 requests the locked `work_db` fixture in the test body
(`request.getfixturevalue`), so a missing `std db migrate` fails the test, not its setup (03 §2).
"""

from __future__ import annotations

import hashlib
import re
import shutil
import threading
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from subprocess import CompletedProcess

import psycopg
import pytest
from support.cli import run_std
from support.containers import PgServer, WorkDb, _start_refdb, write_env
from support.evidence import REPO, save_sql

MIGRATIONS = (
    REPO / "src" / "standard" / "migrations"
)  # 02 §2, §5: migrations/<db>/<NNNN>_<slug>.sql
DATABASES = ("stdref", "stdwork")
CORE = (
    "0001_core.sql"  # 10-phase-0.md P0-S04: migrations/stdref/0001_core.sql, stdwork/0001_core.sql
)
EDITED_MESSAGE = "edited after it was applied"  # T02; 02 §5: "migration NNNN was edited after ..."
SHA256_HEX = re.compile(r"\b[0-9a-f]{64}\b")

ROWS_SQL = "SELECT version, slug, sha256, applied_at FROM public.schema_migrations ORDER BY version"
COUNT_SQL = (
    "SELECT version, count(*) FROM public.schema_migrations GROUP BY version ORDER BY version"
)


# --------------------------------------------------------------------------- helpers


def _file_sha256(path: Path) -> str:
    if not path.is_file():
        pytest.fail(f"{path} missing: it is created in P0-S04 (10-phase-0.md)", pytrace=False)
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _versions_on_disk(folder: Path) -> set[int]:
    """The NNNN of every migrations/<db>/<NNNN>_<slug>.sql file (02 §5)."""
    if not folder.is_dir():
        pytest.fail(f"{folder} missing: it is created in P0-S04 (10-phase-0.md)", pytrace=False)
    return {int(p.name[:4]) for p in folder.glob("*.sql") if re.fullmatch(r"\d{4}_.+\.sql", p.name)}


def _out(r: CompletedProcess[str]) -> str:
    return (r.stdout or "") + (r.stderr or "")


def _ok(r: CompletedProcess[str], what: str) -> None:
    assert r.returncode == 0, f"{what} exited {r.returncode}:\n{_out(r)[-2000:]}"


def _rows(url: str, query: str = ROWS_SQL) -> list[tuple[object, ...]]:
    with psycopg.connect(url) as conn:
        return list(conn.execute(query).fetchall())


@contextmanager
def _fresh_refdb() -> Iterator[PgServer]:
    """A new refdb container after docker/refdb/init only: no migration applied yet."""
    srv = _start_refdb(volume=None)
    try:
        yield srv
    finally:
        srv.container.stop()


# --------------------------------------------------------------------------- T01


def test_P0_S04_T01_migrate_status_and_idempotent_rerun(tmp_path: Path) -> None:
    with _fresh_refdb() as srv:
        env = write_env(tmp_path / "env", refdb=srv)

        _ok(run_std(["db", "migrate"], env), "`std db migrate` on a fresh refdb")
        expected = {db: _file_sha256(MIGRATIONS / db / CORE) for db in DATABASES}

        status = run_std(["db", "status"], env)
        _ok(status, "`std db status`")
        out = status.stdout or ""
        for db in DATABASES:
            assert db in out, f"`std db status` does not list {db}:\n{out}"
            lines = [line for line in out.splitlines() if expected[db] in line]
            assert lines, (
                f"`std db status` does not show the SHA-256 {expected[db]} of {db}/{CORE}:\n{out}"
            )
            assert any("0001" in line and "applied" in line.lower() for line in lines), (
                f"`std db status` does not list {db} 0001 as applied with its SHA-256:\n{out}"
            )

        before: dict[str, list[tuple[object, ...]]] = {}
        for db in DATABASES:
            before[db] = _rows(srv.admin_url(db))
            core = [(v, s, h) for v, s, h, _ in before[db] if v == 1]
            assert core == [(1, "core", expected[db])], (
                f"{db}.public.schema_migrations row for version 1 is {core}, expected "
                f"[(1, 'core', <sha256 of {db}/{CORE}>)]"
            )
            save_sql(
                f"T01_{db}_schema_migrations",
                ROWS_SQL,
                [(v, s, h) for v, s, h, _ in before[db]],
            )

        _ok(run_std(["db", "migrate"], env), "a second `std db migrate`")
        for db in DATABASES:
            after = _rows(srv.admin_url(db))
            assert after == before[db], (
                f"the second `std db migrate` changed {db}.public.schema_migrations: "
                f"{len(before[db])} rows before, {len(after)} after"
            )


# --------------------------------------------------------------------------- T02


def test_P0_S04_T02_edited_applied_migration_aborts(
    request: pytest.FixtureRequest, tmp_path: Path
) -> None:
    # The locked work_db fixture runs `std db migrate --target stdwork` on a fresh stdwork_<rand>.
    work_db: WorkDb = request.getfixturevalue("work_db")
    env = write_env(tmp_path / "env", refdb=work_db.server, work_db=work_db.name)

    if not MIGRATIONS.is_dir():
        pytest.fail(f"{MIGRATIONS} missing: it is created in P0-S04 (10-phase-0.md)", pytrace=False)
    folder = tmp_path / "migrations"
    shutil.copytree(MIGRATIONS, folder, ignore=shutil.ignore_patterns("__pycache__"))
    seam = {"STD_MIGRATIONS_DIR": str(folder)}
    target = ["db", "migrate", "--target", "stdwork"]

    # Given: the copy is identical, so stdwork 0001 counts as applied and nothing is pending.
    _ok(run_std(target, env, extra_env=seam), "`std db migrate` with an unchanged copy")
    before = _rows(work_db.admin_url())
    assert [v for v, *_ in before if v == 1] == [1], f"stdwork 0001 is not applied: {before}"

    edited = folder / "stdwork" / CORE
    edited.write_text(
        edited.read_text(encoding="utf-8") + f"\n-- P0-S04-T02 edit {uuid.uuid4().hex}\n",
        encoding="utf-8",
    )

    r = run_std(target, env, extra_env=seam)
    assert r.returncode != 0, f"`std db migrate` after editing applied stdwork/{CORE} exited 0"
    assert EDITED_MESSAGE in _out(r), (
        f"the message does not contain {EDITED_MESSAGE!r}:\n{_out(r)[-2000:]}"
    )
    after = _rows(work_db.admin_url())
    assert after == before, "the aborted run changed stdwork public.schema_migrations"


# --------------------------------------------------------------------------- T03


def test_P0_S04_T03_concurrent_migrate_advisory_lock(tmp_path: Path) -> None:
    with _fresh_refdb() as srv:
        env = write_env(tmp_path / "env", refdb=srv)
        start = threading.Barrier(2)
        results: list[CompletedProcess[str] | BaseException] = [RuntimeError("not run")] * 2

        def migrate(i: int) -> None:
            start.wait()
            try:
                results[i] = run_std(["db", "migrate"], env)
            except BaseException as e:  # reported by the assertions below
                results[i] = e

        threads = [threading.Thread(target=migrate, args=(i,)) for i in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        for i, r in enumerate(results):
            assert isinstance(r, CompletedProcess), f"process {i + 1} did not run: {r!r}"
            _ok(r, f"concurrent `std db migrate` process {i + 1} of 2")

        for db in DATABASES:
            expected = {v: 1 for v in _versions_on_disk(MIGRATIONS / db)}
            counts = dict(_rows(srv.admin_url(db), COUNT_SQL))
            save_sql(f"T03_{db}_rows_per_version", COUNT_SQL, sorted(counts.items()))
            assert counts == expected, (
                f"{db}.public.schema_migrations rows per version {counts}, expected exactly one "
                f"per migration file {expected}"
            )
