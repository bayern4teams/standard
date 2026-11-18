"""Helpers of the P3-S10 contract tests (40-phase-3.md P3-S10, the phase-3 exit; X3.1, D33, D35).

Scope (owner, 2026-11-15): the embedder, the reranker and the decision model are not available. No
test of T01 to T03 needs one: values are mapped by tier 0 (`std run --binding`, lexical) or by the
test's own SQL as a reviewer leaves them, so none is blocked-owner and nothing is skipped. T04 runs
`verify.sh --acceptance`, which runs the whole suite and the owner's databases: it is owner-gate-
blocked (G-SRC, the mechanism of P0-S17 T04, see `test_p3_s10_verify.py`) and cannot pass while the
models are unavailable (gpu tests fail, never skip). C5: reason: T04 needs the input databases (gate
G-SRC) and the models. Approval: owner 2026-11-15: embedding/reranker/decision model not available
for now. Review date: 2026-11-30.

The plan names `std release daily`, the P3-S04 T01 assertion, `std entity merge|split|at`, the
tables `decision_event`, `write_history`, `value_mapping`, `suggestion` and `match_policy_version`,
and the roles `std_app` and `std_admin`. It names no way to force `daily` and no JSON key of
`entity at`. The surface the tests use is the smallest one; every choice is an owner item in
evidence/P3-S10/progress.md:

- T01 forces `daily` the way P3-S01 X09 does: a release folder of the source is on disk and not
  loaded, and the probe says "unchanged" (the MANIFEST.json of the generated folder records the
  `Last-Modified` that a local `http.server` answers for the registry's first file, reached through
  the seam `STD_TEST_SOURCE_URL_CIP2020`, the network boundary, L5). The job then loads the folder
  (status `validated`: a second release of an authority waits for apply) and downloads nothing.
- T01 then runs `std release diff`, `impact` and `apply` through the CLI ("then a full impact and
  apply"), as P3-S04 does, and decides the impact items through the Argilla REST API. The world is
  the TOUCHING case of P3-S04 (a generated CIP release in the real file format): the plan says
  "on the full `refdb_loaded`", but a test must not change that cached volume (it is reused across
  sessions, and P0-S17 T01 reads its active releases).
- T02 is the sequence of P3-S07 T04 (run, review, merge), then a split (P3-S06) and the
  point-in-time answers at four dates. The answers are read key-agnostic (the integers and the
  name texts that appear anywhere in the JSON). Entity IDs are made at 5,000,001 and up and event
  IDs at 7,000,001 and up (the test moves both sequences before the seed), so no other number is
  taken for one.
- T03 plants one row in each of the five tables and tries `UPDATE`, `DELETE` and `TRUNCATE` as
  `std_app` and as `std_admin` (the superuser, as P0-S04 T04 reads it). The error text is checked
  (a typo or a missing column must not pass). Closing the current `value_mapping` row by setting
  `valid_to` is the one `UPDATE` the system itself makes (merge, split, review): the test tries
  every other `UPDATE` of that table.

Nothing here imports `standard.*` (03 §2). Expected values are the test's own calculation from its
planted input (L2).
"""

from __future__ import annotations

import contextlib
import json
import threading
from collections.abc import Iterator
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import psycopg
from contract.p0_s07.p0_s07_refdata import (
    CIP_FILE,
    fresh_stdref,
    load_first,
    out,
    write_cip_release,
)
from contract.p1_s13.p1_s13_world import Rest
from contract.p3_s01.p3_s01_world import seed_all_but, work_conn
from contract.p3_s02.p3_s02_world import CIP
from contract.p3_s03.p3_s03_world import (
    CIP_TITLE,
    CIP_V1,
    CIP_V2,
    Outcome,
    cip_rows,
    entity_of,
    plant_values,
)
from contract.p3_s04.p3_s04_world import (
    TOUCHING,
    drop_dataset,
    source_with_values,
)
from contract.p3_s05.p3_s05_world import MWorld
from contract.p3_s07.p3_s07_world import prepare_ids
from psycopg import sql
from support.cli import run_std
from support.containers import HttpService, PgServer, WorkDb

SEAM = "STD_TEST_SOURCE_URL_CIP2020"  # the registry seam of cip2020 (refdata/fetch.py)
PATH = "/CIPCode2020.csv"
MODIFIED = "Wed, 11 Nov 2026 10:00:00 GMT"  # 11 November 2026 is a Wednesday


# --------------------------------------------------------------------------- T01: the daily world


class Remote:
    """A local `http.server` thread, the network boundary (L5): it answers HEAD and GET of `PATH`
    with a `Last-Modified` and keeps every request as (method, path)."""

    def __init__(self) -> None:
        self.hits: list[tuple[str, str]] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def _answer(self) -> None:
                outer.hits.append((self.command, self.path))
                found = self.path == PATH
                self.send_response(200 if found else 404)
                if found:
                    self.send_header("Last-Modified", MODIFIED)
                self.send_header("Content-Length", "0")
                self.end_headers()

            do_GET = do_HEAD = _answer

            def log_message(self, *args: object) -> None:
                pass

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    def __enter__(self) -> Remote:
        self._thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self._server.shutdown()
        self._server.server_close()

    def url(self) -> str:
        return f"http://127.0.0.1:{self._server.server_address[1]}{PATH}"

    def count(self, method: str) -> int:
        return sum(1 for m, _ in self.hits if m == method)


def point_manifest_at(folder: Path, url: str) -> None:
    """The MANIFEST.json of a generated release as a fetch would have written it from `url`: the
    file CIPCode2020.csv records that URL and its `Last-Modified`, so that the probe of the daily
    job finds the remote unchanged."""
    path = folder / "MANIFEST.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    for entry in manifest["files"]:
        if entry["name"] == CIP_FILE:
            entry["url"], entry["last_modified"] = url, MODIFIED
    path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")


@dataclass
class DailyWorld:
    env: Path
    data_dir: Path
    ref_url: str
    work_db: WorkDb
    remote: Remote
    ids: dict[str, int]  # plant label -> value_id
    values_of: dict[int, int]  # value_id -> binding_id

    def outcome(
        self, release_id: int, items: dict[str, dict[str, Any]], diff: dict[str, str]
    ) -> Outcome:
        """The P3-S03 outcome record of this world (what `Applied` reads)."""
        expected = {
            e: None if labels is None else sorted(self.ids[k] for k in labels)
            for e, labels in TOUCHING.touching.items()
        }
        return Outcome(
            self.env, CIP, CIP_V2, release_id, self.ids, self.values_of, expected, items, [],
            None, None, diff, self.work_db, self.ref_url,
        )  # fmt: skip


@contextlib.contextmanager
def daily_world(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> Iterator[DailyWorld]:
    """CIP v1 loaded (`active`) and seeded, the values and mappings of the TOUCHING case planted,
    and CIP v2 (the TOUCHING changes) as a generated folder on disk that is not loaded. Only
    cip2020 is due: every other source was checked a minute ago."""
    data_dir = tmp_path / "data"
    write_cip_release(data_dir, CIP_V1, cip_rows({}, {}, []))
    with (
        Remote() as remote,
        fresh_stdref(refdb, work_db, tmp_path / "env", data_dir) as (env, ref_url),
    ):
        load_first(env, ref_url, CIP, CIP_V1)
        seeded = run_std(["refdata", "seed"], env)
        assert seeded.returncode == 0, (
            f"`std refdata seed` exited {seeded.returncode}:\n{out(seeded)[-2000:]}"
        )
        ids, values_of = plant_values(work_db, ref_url, CIP, TOUCHING)
        folder = write_cip_release(
            data_dir, CIP_V2, cip_rows(TOUCHING.add, TOUCHING.rename, list(TOUCHING.remove))
        )
        point_manifest_at(folder, remote.url())
        with work_conn(work_db) as conn:
            seed_all_but(conn, {"cip2020"})
        yield DailyWorld(env, data_dir, ref_url, work_db, remote, ids, values_of)


def argilla_ready(request: Any) -> HttpService:
    """The session's Argilla stack, ready, with the dataset of the touching items removed (its name
    is fixed by the type: the dataset of an earlier test is its own data)."""
    svc: HttpService = request.getfixturevalue("argilla")
    rest = Rest(svc)
    rest.wait_ready()
    drop_dataset(rest)
    return svc


# --------------------------------------------------------------------------- T02: the lifecycle

CODE = "01.0102"  # the value: a CIP code, which tier 0 resolves to the entity of its concept
CODE_FROM, CODE_TO, CODE_SPLIT = CODE, "02.0101", "03.0101"  # E1, E2 (merged into E3), E3
EXTRA_NAMES = ("delta craft studio", "delta craft atelier")  # two names of E3 to choose from
NAME_OF = {c: CIP_TITLE[c] for c in (CODE_FROM, CODE_TO, CODE_SPLIT)}


@dataclass
class Life:
    w: MWorld
    binding_id: int
    e1: int
    e2: int
    e3: int

    @property
    def work_url(self) -> str:
        return self.w.work_url


@contextlib.contextmanager
def lifecycle_world(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path
) -> Iterator[Life]:
    """CIP v1 loaded and seeded on a fresh stdref (entity IDs from 5,000,001, event IDs from
    7,000,001), E3 with two more names to choose from in a split, and a PostgreSQL source `public.t
    (v)` with the one value `CODE` under a confirmed binding of `field_of_study`."""
    data_dir = tmp_path / "data"
    write_cip_release(data_dir, CIP_V1, cip_rows({}, {}, []))
    with fresh_stdref(refdb, work_db, tmp_path / "env", data_dir) as (env, ref_url):
        prepare_ids(ref_url, work_db.admin_url())
        load_first(env, ref_url, CIP, CIP_V1)
        seeded = run_std(["refdata", "seed"], env)
        assert seeded.returncode == 0, (
            f"`std refdata seed` exited {seeded.returncode}:\n{out(seeded)[-2000:]}"
        )
        e1, e2, e3 = (entity_of(ref_url, CIP, c) for c in (CODE_FROM, CODE_TO, CODE_SPLIT))
        with psycopg.connect(ref_url, autocommit=True) as conn:
            for text in EXTRA_NAMES:
                conn.execute(
                    "INSERT INTO ref.entity_name (entity_id, entity_type, name, norm_name, "
                    "name_type, source_kind, trusted, event_id) "
                    "VALUES (%s, 'field_of_study', %s, %s, 'alias', 'p3s10', true, 0)",
                    (e3, text, text),
                )
        w = MWorld(env, ref_url, work_db, {"E1": e1, "E2": e2, "E3": e3}, {})
        with source_with_values(w, refdb, src_pg, tmp_path, [CODE]) as binding_id:  # type: ignore[arg-type]
            yield Life(w, binding_id, e1, e2, e3)


# --------------------------------------------------------------------------- T03: records forever

# table -> the statements that must fail (the first of each list is the plain `UPDATE`)
TABLES = ("decision_event", "write_history", "value_mapping", "suggestion", "match_policy_version")
UPDATES: dict[str, tuple[str, ...]] = {
    "decision_event": ("UPDATE work.decision_event SET reason = 'changed'",),
    "write_history": ("UPDATE work.write_history SET new_value = 'changed'",),
    "value_mapping": (
        "UPDATE work.value_mapping SET reason = 'changed' WHERE valid_to IS NULL",
        "UPDATE work.value_mapping SET entity_id = entity_id + 1 WHERE valid_to IS NULL",
        "UPDATE work.value_mapping SET valid_to = valid_to + interval '1 day' "
        "WHERE valid_to IS NOT NULL",
        "UPDATE work.value_mapping SET valid_to = NULL WHERE valid_to IS NOT NULL",
    ),
    "suggestion": ("UPDATE work.suggestion SET probability = 0.01",),
    "match_policy_version": ("UPDATE work.match_policy_version SET error_target = 0.5",),
}
FINGERPRINT = sql.SQL(
    "SELECT count(*), md5(coalesce(string_agg(t::text, '|' ORDER BY t::text), '')) "
    "FROM work.{} AS t"
)


def fingerprint(work_db: WorkDb, table: str) -> tuple[int, str]:
    """(row count, hash of every row) of a table, read as the superuser."""
    with psycopg.connect(work_db.admin_url(), autocommit=True) as conn:
        row = conn.execute(FINGERPRINT.format(sql.Identifier(table))).fetchone()
    assert row is not None
    return int(row[0]), str(row[1])


def plant_records(work_db: WorkDb) -> None:
    """One or more rows in each of the five tables, written as the superuser: an event, a source
    database with a confirmed binding and a value, a closed and a current mapping of it, a write
    batch with one history row, a model with one suggestion. `match_policy_version` has its seed
    rows (one per entity type) from the migration."""
    with psycopg.connect(work_db.admin_url(), autocommit=True) as conn:

        def event(action: str, kind: str, subject: str) -> int:
            row = conn.execute(
                "INSERT INTO work.decision_event (actor, actor_type, action, subject_kind, "
                "subject_id) VALUES ('p3-s10', 'system', %s, %s, %s) RETURNING event_id",
                (action, kind, subject),
            ).fetchone()
            assert row is not None
            return int(row[0])

        confirm = event("binding.confirm", "binding", "p3-s10")
        row = conn.execute(
            "INSERT INTO work.source_db (name, kind, env_prefix) VALUES ('p3s10', 'postgres', "
            "'P3S10') RETURNING db_id"
        ).fetchone()
        assert row is not None
        binding = conn.execute(
            "INSERT INTO work.source_binding (db_id, schema_name, table_name, column_name, "
            "data_type, entity_type, status, event_id) VALUES (%s, 'public', 't', 'v', 'text', "
            "'skill', 'confirmed', %s) RETURNING binding_id",
            (row[0], confirm),
        ).fetchone()
        assert binding is not None
        value = conn.execute(
            "INSERT INTO work.observed_value (binding_id, norm_value, context_hash, "
            "display_value, occurrences) VALUES (%s, 'python', 'h', 'Python', 3) "
            "RETURNING value_id",
            (binding[0],),
        ).fetchone()
        assert value is not None
        mapped = event("mapping.auto_approve", "value", str(value[0]))
        conn.execute(
            "INSERT INTO work.value_mapping (value_id, state, entity_id, match_type, method, "
            "tier, ref_fingerprint, event_id, valid_from, valid_to) VALUES (%s, 'resolved', 1, "
            "'exact', 'tier0.alias', 0, 'fp', %s, '2026-01-01', '2026-01-02')",
            (value[0], mapped),
        )
        conn.execute(
            "INSERT INTO work.value_mapping (value_id, state, entity_id, match_type, method, "
            "tier, ref_fingerprint, event_id, valid_from) VALUES (%s, 'resolved', 2, 'exact', "
            "'review', 0, 'fp', %s, '2026-01-02')",
            (value[0], mapped),
        )
        batch = conn.execute(
            "INSERT INTO work.write_batch (binding_id, kind, event_id, chunk_rows, status) "
            "VALUES (%s, 'in_place', %s, 1, 'done') RETURNING batch_id",
            (binding[0], confirm),
        ).fetchone()
        assert batch is not None
        conn.execute(
            "INSERT INTO work.write_history (batch_id, row_key, column_name, old_value, "
            "new_value) VALUES (%s, '{\"id\": 1}'::jsonb, 'c', 'pyton', 'Python')",
            (batch[0],),
        )
        registered = event("model.register", "model", "p3-s10-model")
        suggested = event("suggestion.record", "value", str(value[0]))
        conn.execute(
            "INSERT INTO work.model (model_key, role, family, served_name, licence, event_id) "
            "VALUES ('p3-s10-model', 'reranker', 'p3-s10', 'p3-s10', 'MIT', %s)",
            (registered,),
        )
        conn.execute(
            "INSERT INTO work.suggestion (value_id, tier, model_key, entity_id, probability, "
            "rank, ref_fingerprint, event_id) VALUES (%s, 1, 'p3-s10-model', 1, 0.9, 1, 'fp', %s)",
            (value[0], suggested),
        )
