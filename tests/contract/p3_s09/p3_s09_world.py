"""Helpers of the P3-S09 contract tests (40-phase-3.md P3-S09, backups and restore test; #122).

Scope (owner, 2026-11-15): the embedder, the reranker and the decision model are not available. No
test of this step needs one: `std ops backup` and `std ops restore-test` read and copy databases,
so nothing here is blocked-owner and nothing is skipped. No test needs a real source database
(G-SRC) or the owner's databases, and none needs off-site storage: `BACKUP_DIR` is a folder in the
test's temporary directory.

The databases are small test databases (a CIP release of a few rows, `merge_world` of P3-S05, in a
fresh stdref and the test's own stdwork). Nothing here touches or copies the 40 GB reference
database.

The plan dumps through `docker compose -f docker/refdb/compose.yml exec -T refdb pg_dump` (P3-S09
`std ops backup`, step 2), so the test needs a compose stack, not a testcontainer. `backup_world`
copies `docker/refdb/` into `docker/refdb/` under the folder of the test's `.env` (the owner's
crontab runs `std ops backup` in the project folder, where `.env` and `docker/` are:
90-owner-actions.md) and starts that copy under a `std-test-*` project name. The command is told the
project through `COMPOSE_PROJECT_NAME`, docker compose's own variable, so the owner's running
stack (project `refdb`) is never reached (B4). The test never reads or writes the owner's
`docker/refdb/.env`.

The plan names the commands, the folder layout (`BACKUP_DIR/<YYYYMMDD-HHMMSS>/<db>.dump`,
`SHA256SUMS`, `MANIFEST.json`), exit code 6 with "a run is active; backup skipped", the events
`ops.backup`, `ops.backup_prune` and `ops.restore_test`, and "a SHA-256 mismatch". It names no key
of `MANIFEST.json`, no key of an event payload, no output format of `restore-test`, and the type of
`today` in `retention`. The surface the tests use is the smallest one; every choice is an owner item
in evidence/P3-S09/progress.md:

- `MANIFEST.json` is read key-agnostic. `manifest_hits` gives every integer whose path names the
  table (`schema.table`, or the schema and the table as two names, or the bare table name when it is
  unique in both databases), so a nested object, a flat `schema.table` key or a list of objects all
  work.
- A command that is still the stub prints "not implemented in this version": `ops_command` fails
  on that text first, so that no exit-code assertion passes by the stub's own exit code 2.

Nothing here imports `standard.*` (03 §2). Expected values come from the plan's text and the
test's own calculation from its input (L2).
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
import time
import uuid
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import psycopg
from contract.p0_s02.test_p0_s02_docker import ComposeStack, refdb_server
from contract.p3_s04.p3_s04_world import rows
from psycopg import sql
from support.cli import run_std
from support.containers import PgServer, WorkDb, write_env

STUB_TEXT = "not implemented"
FOLDER = re.compile(r"^\d{8}-\d{6}$")  # plan: BACKUP_DIR/<YYYYMMDD-HHMMSS>/
LABEL = "std.restore-test=1"  # plan: the throwaway container of `restore-test`
HOLDER = """\
import sys

import psycopg

conn = psycopg.connect(sys.argv[1], autocommit=True)
conn.execute("SELECT pg_advisory_lock_shared(hashtext('std.global'))")
print("locked", flush=True)
sys.stdin.read()
"""  # what a running `std run` does on stdwork (plan, "Global lock"), without the run


# --------------------------------------------------------------------------- the world


@dataclass
class BWorld:
    env: Path  # the `.env` of the world (its folder holds docker/refdb/)
    project: str  # the compose project of the test stack
    ref_url: str  # admin URL of the stdref
    work_url: str  # admin URL of the stdwork

    @property
    def ref_name(self) -> str:
        return db_name(self.ref_url)

    @property
    def work_name(self) -> str:
        return db_name(self.work_url)


def db_name(url: str) -> str:
    return urlsplit(url).path.lstrip("/")


def make_work_db(srv: PgServer, folder: Path) -> WorkDb:
    """A `stdwork_<hex>` database on `srv`, migrated (the `work_db` fixture of tests/support, for a
    server that is not the session `refdb`)."""
    name = f"stdwork_{uuid.uuid4().hex[:12]}"
    ident = sql.Identifier(name)
    with psycopg.connect(srv.admin_url("postgres"), autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE DATABASE {} OWNER std_admin").format(ident))
        conn.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(ident))
        conn.execute(sql.SQL("GRANT CONNECT, TEMPORARY ON DATABASE {} TO std_app").format(ident))
    with psycopg.connect(srv.admin_url(name), autocommit=True) as conn:
        conn.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
        conn.execute("CREATE EXTENSION IF NOT EXISTS btree_gist")
    env = write_env(folder, refdb=srv, work_db=name)
    migrated = run_std(["db", "migrate", "--target", "stdwork"], env)
    assert migrated.returncode == 0, (
        f"`std db migrate --target stdwork`:\n{migrated.stderr[-1500:]}"
    )
    return WorkDb(name, srv)


def start_stack(env_dir: Path) -> tuple[ComposeStack, PgServer]:
    """The refdb compose stack of a copy of docker/refdb/ at `env_dir/docker/refdb/`, started with
    a temporary data folder and fresh passwords; the global `std db migrate` has run."""
    (env_dir / "docker").mkdir(parents=True, exist_ok=True)
    stack = ComposeStack("refdb", env_dir / "docker")
    srv = refdb_server(stack, 240)
    env = write_env(env_dir / "global-env", refdb=srv)
    migrated = run_std(["db", "migrate"], env)
    assert migrated.returncode == 0, f"`std db migrate`:\n{migrated.stderr[-1500:]}"
    return stack, srv


# --------------------------------------------------------------------------- the commands


def ops_command(w: BWorld, command: str, backup_dir: Path, **env: str) -> tuple[int, str]:
    """`std ops <command>` in the world's folder, with its own BACKUP_DIR and `env` variables (for
    example STD_BACKUP_LOCK_WAIT_S). Returns (exit code, stdout + stderr). The unbuilt stub
    fails here, not later (so that no exit-code assertion passes by the stub's own exit code 2)."""
    r = run_std(
        ["ops", command],
        w.env,
        extra_env={"COMPOSE_PROJECT_NAME": w.project, "BACKUP_DIR": str(backup_dir), **env},
        timeout=900,
    )
    text = (r.stdout or "") + (r.stderr or "")
    assert STUB_TEXT not in text, f"`std ops {command}` is not built yet:\n{text[-1000:]}"
    return r.returncode, text


# --------------------------------------------------------------------------- the lock holder


def start_holder(work_url: str, folder: Path) -> subprocess.Popen[str]:
    """A subprocess that holds `pg_advisory_lock_shared(hashtext('std.global'))` on stdwork until
    its stdin is closed. Returns once it holds the lock."""
    script = folder / "hold_lock.py"
    script.write_text(HOLDER, encoding="utf-8")
    proc = subprocess.Popen(
        [sys.executable, str(script), work_url],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        cwd=folder,
    )
    assert proc.stdout is not None
    line = proc.stdout.readline().strip()
    if line != "locked":
        proc.kill()
        _, err = proc.communicate()
        raise AssertionError(f"the lock holder did not start: {line!r} {err[-1000:]}")
    return proc


def stop_holder(proc: subprocess.Popen[str]) -> None:
    """Close its stdin (it releases the lock and exits) and wait for it."""
    assert proc.stdin is not None
    proc.stdin.close()
    try:
        proc.wait(timeout=60)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()
    for stream in (proc.stdout, proc.stderr):
        if stream:
            stream.close()


# --------------------------------------------------------------------------- reading the result


def folders(backup_dir: Path) -> list[Path]:
    """The backup folders of `BACKUP_DIR` (names `YYYYMMDD-HHMMSS`), oldest first."""
    if not backup_dir.is_dir():
        return []
    return sorted(p for p in backup_dir.iterdir() if p.is_dir() and FOLDER.match(p.name))


def sha256_of(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def sums(folder: Path) -> dict[str, str]:
    """name -> SHA-256 of `folder/SHA256SUMS` (sha256sum format: hash, one or two spaces, name)."""
    found: dict[str, str] = {}
    for line in (folder / "SHA256SUMS").read_text(encoding="utf-8").splitlines():
        m = re.match(r"^([0-9a-f]{64}) [ *]?(.+)$", line.strip())
        if m:
            found[Path(m[2]).name] = m[1]
    return found


def rewrite_sums(folder: Path) -> None:
    """Rewrite `SHA256SUMS` so that it matches the files that it lists (after a test has changed
    one of them on purpose)."""
    lines = [f"{sha256_of(folder / name)}  {name}" for name in sums(folder)]
    (folder / "SHA256SUMS").write_text("\n".join(lines) + "\n", encoding="utf-8")


def live_counts(url: str) -> dict[str, int]:
    """`schema.table` -> `SELECT count(*)` of every base table of the database (not the system
    schemas), with the test's own SQL."""
    with psycopg.connect(url, autocommit=True) as conn:
        tables = conn.execute(
            "SELECT table_schema, table_name FROM information_schema.tables "
            "WHERE table_type = 'BASE TABLE' "
            "AND table_schema NOT IN ('pg_catalog', 'information_schema') ORDER BY 1, 2"
        ).fetchall()
        found: dict[str, int] = {}
        for schema, table in tables:
            query = sql.SQL("SELECT count(*) FROM {}.{}").format(
                sql.Identifier(schema), sql.Identifier(table)
            )
            row = conn.execute(query).fetchone()
            assert row is not None
            found[f"{schema}.{table}"] = int(row[0])
    return found


def events(work_url: str, action: str) -> list[tuple[int, Any]]:
    """(event_id, payload) of every event of `action`, in ID order."""
    found = rows(
        work_url,
        "SELECT event_id, payload FROM work.decision_event WHERE action = %s ORDER BY event_id",
        (action,),
    )
    return [(int(r[0]), r[1]) for r in found]


# --------------------------------------------------------------------------- reading MANIFEST.json


def _leaves(
    node: Any, ctx: frozenset[str] = frozenset()
) -> Iterator[tuple[Any, Any, int, set[str]]]:
    """(container, key, value, names) of every integer leaf. `names` are the strings on its way: the
    keys above it and the string values next to it (the list-of-objects form)."""
    if isinstance(node, dict):
        siblings = {v for v in node.values() if isinstance(v, str)}
        for key, value in node.items():
            names = {*ctx, *siblings, str(key)}
            if isinstance(value, int) and not isinstance(value, bool):
                yield node, key, value, names
            else:
                yield from _leaves(value, frozenset(names))
    elif isinstance(node, list):
        for index, value in enumerate(node):
            if isinstance(value, int) and not isinstance(value, bool):
                yield node, index, value, set(ctx)
            else:
                yield from _leaves(value, ctx)


def manifest_hits(manifest: Any, qname: str, bare_ok: bool) -> list[tuple[Any, Any, int]]:
    """(container, key, value) of the integers that the manifest gives for table `qname`
    (`schema.table`). `bare_ok`: the bare table name alone names it (it is unique in both
    databases)."""
    schema, _, table = qname.partition(".")
    hits = []
    for container, key, value, names in _leaves(manifest):
        if qname in names or (schema in names and table in names) or (bare_ok and table in names):
            hits.append((container, key, value))
    return hits


def bare_unique(counts: dict[str, dict[str, int]]) -> dict[str, bool]:
    """qname -> True when the bare table name is the name of one table in all the databases."""
    bare = Counter(q.partition(".")[2] for tables in counts.values() for q in tables)
    return {q: bare[q.partition(".")[2]] == 1 for tables in counts.values() for q in tables}


def manifest_misses(manifest: Any, counts: dict[str, dict[str, int]]) -> list[str]:
    """The tables whose count is not in the manifest. A qualified name that is in both databases
    needs both counts there. An empty list is a manifest that holds the count of every table."""
    unique = bare_unique(counts)
    expected: dict[str, Counter[int]] = {}
    for tables in counts.values():
        for qname, n in tables.items():
            expected.setdefault(qname, Counter())[n] += 1
    missing = []
    for qname, need in sorted(expected.items()):
        got = Counter(v for _, _, v in manifest_hits(manifest, qname, unique[qname]))
        if need - got:
            missing.append(f"{qname}: expected {dict(need)}, manifest has {dict(got)}")
    return missing


def bump(manifest: Any, qname: str, unique: bool) -> None:
    """Add 1 to the first count that the manifest gives for `qname` (a count that no longer
    matches the database)."""
    hits = manifest_hits(manifest, qname, unique)
    assert hits, f"no count for {qname} in the manifest: {json.dumps(manifest)[:500]}"
    container, key, value = hits[0]
    container[key] = value + 1


# --------------------------------------------------------------------------- the throwaway


def container_ids() -> set[str]:
    r = subprocess.run(
        ["docker", "ps", "-a", "-q", "--no-trunc", "--filter", f"label={LABEL}"],
        capture_output=True,
        text=True,
        check=True,
    )
    return set(r.stdout.split())


def label_actions(since: int) -> set[str]:
    """The docker events (create, start, die, destroy, ...) of containers that carry the label of
    the throwaway container, from `since` (a Unix time) until now."""
    until = int(time.time()) + 1
    r = subprocess.run(
        [
            "docker",
            "events",
            "--since",
            str(since),
            "--until",
            str(until),
            "--filter",
            f"label={LABEL}",
            "--filter",
            "type=container",
            "--format",
            "{{.Action}}",
        ],  # fmt: skip
        capture_output=True,
        text=True,
        check=True,
        timeout=120,
    )
    return set(r.stdout.split())


def remove_containers(ids: set[str]) -> None:
    """Remove the given containers (with their anonymous volumes): the ones that a test of this
    step made with the label, after the test has looked at them."""
    if ids:
        subprocess.run(["docker", "rm", "-f", "-v", *sorted(ids)], capture_output=True, check=False)
