"""Shared helpers of the P1-S07 contract tests (20-phase-1.md P1-S07, recovery suggestions from
libpostal for invalid and unresolved values).

Every test drives `std run --binding ID` as a user does (the plan names no other command;
progress.md choice 1) and reads `work.*` with its own SQL as `std_admin` (D1). The world of a test:

- a source table `public.t (id, v, addr)` in a fresh database of the session's `src_pg`; `v` holds
  the values, `addr` the address of the row;
- a confirmed binding of `t.v` of the given entity type (`location` by default) written with SQL,
  as P1-S06 does. Its context is `CONTEXT` below (the plan's "Binding context"), or none;
- reference data planted with the test's own SQL in the session's plain `refdb` (committed, because
  the CLI is another process; removed again at the end).

`World`, the source database and the readers are those of the P1-S06 tests (`p1_s06_world`,
imported through this folder's conftest; F5). Expected values come from the plan and from the test's
own construction (L2). Nothing here imports `standard.*` (03 §2).
"""

from __future__ import annotations

import contextlib
import json
import re
import subprocess
import urllib.request
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import psycopg
from p1_s06_world import World, out, source_database
from support.containers import (
    DOCKER_IP,
    LIBPOSTAL_IMAGE,
    SRC_PG_NAME,
    HttpService,
    PgServer,
    WorkDb,
    write_env,
)

# The plan's real example of a description in a name column (ground-truth-guide §6.2) and its
# address (20-phase-1.md P1-S07 T01).
EXAMPLE_VALUE = "Country located primarily in North America"
EXAMPLE_ADDRESS = "1 Main St, Toronto, ON, Canada"
# The same text made longer than 12 tokens (P1-S05 flags more than 12 tokens, #121): 15 tokens.
LONG_VALUE = (
    "Country located primarily in North America and the Caribbean and also Central America "
    "plus Greenland"
)
BATCH = 500  # the plan: "in batches of 500"
PARSE_CALL = re.compile(r"POST\b.*?/parse")  # one request line of std, or of the libpostal server
CONTEXT = {"columns": {"full_address": 's."addr"'}}

SUGGESTION_SQL = (
    "SELECT v.norm_value, s.component, s.recovered_value, s.source, s.tier0_result, s.event_id "
    "FROM work.recovery_suggestion s JOIN work.observed_value v USING (value_id) "
    "WHERE v.binding_id = %s ORDER BY v.norm_value, s.component"
)


def norm(value: str) -> str:
    """The plan's norm_value of an ASCII text: lower case, single-spaced."""
    return " ".join(value.lower().split())


# --------------------------------------------------------------------------- the world


def build_binding(work_db: WorkDb, entity_type: str, context: dict[str, Any]) -> int:
    """A source_db row as `std profile run` writes it and a confirmed atomic binding of
    `public.t.v` with the given context, written with std_admin (as P1-S06 does)."""
    name = SRC_PG_NAME.lower()  # the `.env` block write_env gives the source
    with psycopg.connect(work_db.admin_url(), autocommit=True) as conn:
        ev = conn.execute(
            "INSERT INTO work.decision_event (actor, actor_type, action, subject_kind, subject_id) "
            "VALUES ('p1-s07', 'system', 'binding.confirm', 'binding', 'p1-s07') RETURNING event_id"
        ).fetchone()
        db = conn.execute(
            "INSERT INTO work.source_db (name, kind, env_prefix) VALUES (%s, 'postgres', %s) "
            "RETURNING db_id",
            [name, f"SRC_{name.upper()}_"],
        ).fetchone()
        assert ev is not None and db is not None
        row = conn.execute(
            "INSERT INTO work.source_binding (db_id, schema_name, table_name, column_name, "
            "data_type, entity_type, value_format, context, status, event_id) "
            "VALUES (%s, 'public', 't', 'v', 'text', %s, 'atomic', %s::jsonb, 'confirmed', %s) "
            "RETURNING binding_id",
            [db[0], entity_type, json.dumps(context), ev[0]],
        ).fetchone()
    assert row is not None
    return int(row[0])


def plant(w: World, entity_type: str, names: list[str]) -> int:
    """An active entity of the type with these trusted global names (name text = norm name)."""
    with w.ref() as conn:
        row = conn.execute("SELECT nextval('ref.entity_id_seq')").fetchone()
        assert row is not None
        entity_id = int(row[0])
        conn.execute(
            "INSERT INTO ref.entity (entity_id, entity_type, status, version, created_event_id)"
            " VALUES (%s, %s, 'active', 1, 0)",
            [entity_id, entity_type],
        )
        for n in names:
            conn.execute(
                "INSERT INTO ref.entity_name (entity_id, entity_type, name, norm_name, name_type, "
                "source_kind, trusted) VALUES (%s, %s, %s, %s, 'alias', 'p1s07', true)",
                [entity_id, entity_type, n, n],
            )
    w.planted_entities.append(entity_id)
    return entity_id


@contextlib.contextmanager
def world(
    refdb: PgServer,
    src_pg: PgServer,
    work_db: WorkDb,
    tmp_path: Path,
    rows: list[tuple[str, str]],
    *,
    libpostal: HttpService | None = None,
    entity_type: str = "location",
    full_address: bool = True,
) -> Iterator[World]:
    """The world of one test. `rows` are the (value, address) pairs of the source table. `libpostal`
    is the service the `.env` points at (none: the key is empty)."""
    with source_database(src_pg) as db:
        env = write_env(
            tmp_path / "env", refdb=refdb, work_db=work_db.name, src_pg=db, libpostal=libpostal
        )
        context = CONTEXT if full_address else {}
        w = World(refdb, db, work_db, env, build_binding(work_db, entity_type, context), "p1s07")
        try:
            with w.source() as conn:
                conn.execute("CREATE TABLE public.t (id serial PRIMARY KEY, v text, addr text)")
                with conn.cursor() as cur:
                    cur.executemany("INSERT INTO public.t (v, addr) VALUES (%s, %s)", rows)
            yield w
        finally:
            with w.ref() as ref:
                ref.execute(
                    "DELETE FROM ref.entity_name WHERE entity_id = ANY(%s)", [w.planted_entities]
                )
                ref.execute(
                    "DELETE FROM ref.entity WHERE entity_id = ANY(%s)", [w.planted_entities]
                )


def unique_rows(n: int, tag: str) -> list[tuple[str, str]]:
    """`n` distinct values that no entity has, each with its own (distinct) address."""
    return [(f"zz p1s07 {tag} {i}", f"{i + 1} Main St, Toronto, ON, Canada") for i in range(n)]


# --------------------------------------------------------------------------- readers


def suggestions(w: World) -> list[dict[str, Any]]:
    """Every recovery suggestion of the binding (the table of the plan)."""
    return w.rows(SUGGESTION_SQL, [w.binding_id])


def recovered(w: World) -> dict[str, dict[str, str]]:
    """norm value -> {component: recovered_value} of the binding's suggestions."""
    result: dict[str, dict[str, str]] = {}
    for s in suggestions(w):
        result.setdefault(s["norm_value"], {})[s["component"]] = s["recovered_value"]
    return result


def states(w: World) -> dict[str, str]:
    """norm value -> state of its current mapping."""
    return {n: m["state"] for n, m in w.current().items()}


def flags_of(w: World, value: str) -> list[str]:
    return list(
        w.scalar(
            "SELECT flags FROM work.observed_value WHERE binding_id = %s AND norm_value = %s",
            [w.binding_id, norm(value)],
        )
    )


def parse_lines(text: str) -> int:
    """The number of lines of a log that are a `POST ... /parse` request."""
    return sum(1 for line in text.splitlines() if PARSE_CALL.search(line))


# ----------------------------------------------------------------- the libpostal container


def _docker(*args: str) -> str:
    r = subprocess.run(["docker", *args], capture_output=True, text=True, timeout=120, check=False)
    assert r.returncode == 0, f"docker {' '.join(args)} exited {r.returncode}: {r.stderr[-500:]}"
    return r.stdout


def _container_of(service: HttpService) -> str:
    port = service.url.rsplit(":", 1)[1]
    ids = _docker("ps", "-q", "--filter", f"publish={port}", "--filter", "label=std.test=1").split()
    assert len(ids) == 1, f"expected one std.test container publishing port {port}, got {ids}"
    return ids[0]


def server_parse_calls(service: HttpService) -> int:
    """`POST /parse` requests the running libpostal container has served since it started, read from
    the container's own access log: a count that does not depend on `std`'s log."""
    r = subprocess.run(
        ["docker", "logs", _container_of(service)],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    return parse_lines(r.stdout + r.stderr)


def model_sha256(service: HttpService) -> str:
    """The service's own `/health.model_sha256`."""
    with urllib.request.urlopen(f"{service.url}/health", timeout=30) as resp:  # noqa: S310
        value = json.load(resp)["model_sha256"]
    assert isinstance(value, str) and value, value
    return value


@contextlib.contextmanager
def stopped_libpostal() -> Iterator[HttpService]:
    """A libpostal container (the image of the fixture, label `std.test=1`, bound to the test
    address) that is stopped: its URL has no server behind it. Removed at the end."""
    name = f"std-test-libpostal-stopped-{uuid.uuid4().hex[:8]}"
    _docker(
        "run", "-d", "--name", name, "--label", "std.test=1",
        "-p", f"{DOCKER_IP}::8081", "--memory", "3g", LIBPOSTAL_IMAGE,
    )  # fmt: skip
    try:
        port = _docker("port", name, "8081/tcp").splitlines()[0].rsplit(":", 1)[1]
        _docker("stop", "-t", "2", name)
        state = _docker("inspect", "-f", "{{.State.Running}}", name).strip()
        assert state == "false", f"the container is still running: {state}"
        yield HttpService(url=f"http://{DOCKER_IP}:{port}")
    finally:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True, timeout=120, check=False)


def run_text(r: subprocess.CompletedProcess[str]) -> str:
    """All of a run's output (stdout and stderr), not cut."""
    return (r.stdout or "") + (r.stderr or "")


def run_checked(w: World) -> subprocess.CompletedProcess[str]:
    """`std run --binding ID`: must exit 0 and leave one `done` run row; returns the process."""
    before = w.scalar("SELECT coalesce(max(run_id), 0) AS n FROM work.run")
    r = w.std_run()
    assert r.returncode == 0, f"`std run` exited {r.returncode}:\n{out(r)}"
    runs = w.rows("SELECT status FROM work.run WHERE run_id > %s", [before])
    assert [x["status"] for x in runs] == ["done"], runs
    return r
