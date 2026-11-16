"""P2-S03-FIX1 contract tests: `std refdata seed` refreshes the planner statistics.

Why (measured by the lead's diagnosis on the 38 GB reference volume): the statistics of the
permanent `ref.*` tables were stale after earlier releases were loaded (n_distinct of
`external_concept_version.release_id` was 5 while 15 releases existed), the planner estimated one
row for a release of 144,717 rows and chose a nested loop: one release took 54 minutes instead of
seconds. Required behaviour (general, not tuned to a dataset): before a seed run applies releases,
and again before each release apply (the earlier applies change the tables), `std refdata seed`
runs ANALYZE on the permanent tables its statements read. The test names no more of them than
`external_concept_version` and `entity_name`; the implementer picks the rest.

The world is small and generated (three releases: geonames, gleif, cpe) in a fresh stdref and
stdwork of the empty `refdb`; never `refdb_loaded`. Autovacuum is turned off on every `ref` table before the
load, so no statistic can come from autovacuum, only from an ANALYZE of the seed (L2: the oracle is
Postgres's own statistics views and the test's own counts, never the seed's output).
`t0` is the server's `clock_timestamp()` taken after the load and before the first seed run.
"""

from __future__ import annotations

import contextlib
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from subprocess import CompletedProcess
from typing import Any

import psycopg
import pytest
from contract.p0_s07.p0_s07_refdata import fresh_stdref, load_first, out
from contract.p0_s09.p0_s09_refdata import gleif_records, gleif_relationships, write_gleif_release
from contract.p0_s10.p0_s10_refdata import write_geonames_release
from contract.p0_s11.p0_s11_refdata import write_cpe_release
from contract.p0_s13.p0_s13_refdata import seed, seed_events, work_database
from psycopg import sql
from support import gen
from support.containers import PgServer, WorkDb

REQUIRED = ("external_concept_version", "entity_name")  # the two the diagnosis measured
VERSION = "2026-11-16-fix1"
SOURCES = ("geonames", "gleif", "cpe")
TABLES_SQL = (
    "SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
    "WHERE n.nspname = 'ref' AND c.relkind = 'r'"
)
STATS_SQL = (
    "SELECT relname, GREATEST(last_analyze, last_autoanalyze), analyze_count "
    "FROM pg_stat_user_tables WHERE schemaname = 'ref' AND relname = ANY(%s)"
)
NDISTINCT_SQL = (
    "SELECT n_distinct FROM pg_stats WHERE schemaname = 'ref' "
    "AND tablename = 'external_concept_version' AND attname = 'release_id' AND NOT inherited"
)


@dataclass
class Fix1World:
    env: Path
    ref_url: str
    work: WorkDb
    t0: datetime  # server clock after the load, before the first seed run
    first: CompletedProcess[str]


@pytest.fixture(scope="module")
def fix1(refdb: PgServer, tmp_path_factory: pytest.TempPathFactory) -> Iterator[Fix1World]:
    folder = tmp_path_factory.mktemp("p2s03-fix1")
    data_dir = folder / "data"
    r = gen.rng("P2-S03-FIX1")
    write_geonames_release(data_dir, VERSION, r)
    records = gleif_records(r, 16)
    write_gleif_release(data_dir, VERSION, records, gleif_relationships(r, records))
    write_cpe_release(data_dir, VERSION, r)
    with (
        work_database(refdb, folder) as work,
        fresh_stdref(refdb, work, folder / "env", data_dir) as (env, ref_url),
        contextlib.closing(psycopg.connect(ref_url, autocommit=True)) as admin,
    ):
        for (table,) in admin.execute(TABLES_SQL).fetchall():
            # autovacuum would analyze by itself in a long test run: off, so only the seed can
            admin.execute(
                sql.SQL("ALTER TABLE ref.{} SET (autovacuum_enabled = false)").format(
                    sql.Identifier(table)
                )
            )
        for source in SOURCES:
            load_first(env, ref_url, source, VERSION)
        t0 = admin.execute("SELECT clock_timestamp()").fetchone()[0]  # type: ignore[index]
        yield Fix1World(env, ref_url, work, t0, seed(env))


def query(w: Fix1World, text: str, params: list[Any] | None = None) -> list[tuple[Any, ...]]:
    with psycopg.connect(w.ref_url, autocommit=True) as conn:
        return conn.execute(text, params).fetchall()


def assert_seeded(w: Fix1World) -> None:
    assert w.first.returncode == 0, (
        f"`std refdata seed` exited {w.first.returncode}:\n{out(w.first)[-3000:]}"
    )


def statistics(w: Fix1World) -> dict[str, tuple[datetime | None, int]]:
    """{table: (newest last_analyze or last_autoanalyze, analyze_count)} of the required tables."""
    rows = query(w, STATS_SQL, [list(REQUIRED)])
    assert {r[0] for r in rows} == set(REQUIRED), f"pg_stat_user_tables rows: {rows}"
    return {name: (last, count) for name, last, count in rows}


def n_releases_with_versions(w: Fix1World) -> int:
    return int(
        query(w, "SELECT count(DISTINCT release_id) FROM ref.external_concept_version")[0][0]
    )


def assert_world_is_real(w: Fix1World) -> None:
    """The loads put one release of each source in; without them the checks below prove nothing."""
    assert n_releases_with_versions(w) == len(SOURCES), (
        f"{n_releases_with_versions(w)} releases have concept versions, loaded {len(SOURCES)}"
    )
    assert len(seed_events(w.work)) >= 2, "the seed applied fewer than two releases"


# --------------------------------------------------------------------------- X05


def test_P2_S03_X05_seed_runs_analyze_on_the_tables_its_statements_read(fix1: Fix1World) -> None:
    assert_seeded(fix1)
    assert_world_is_real(fix1)
    stale = {
        table: last
        for table, (last, _) in statistics(fix1).items()
        if last is None or last <= fix1.t0
    }
    assert not stale, (
        f"after `std refdata seed` these tables were not analyzed after the load (t0 "
        f"{fix1.t0}; autovacuum is off on them): {stale}. Fix: run ANALYZE on the permanent "
        "tables the seed statements read before the seed applies releases"
    )


# --------------------------------------------------------------------------- X06


def test_P2_S03_X06_seed_analyzes_again_before_each_release_apply(fix1: Fix1World) -> None:
    assert_seeded(fix1)
    assert_world_is_real(fix1)
    applied = len(seed_events(fix1.work))  # the test's own count of `entity.seed` events
    low = {t: n for t, (_, n) in statistics(fix1).items() if n < applied}
    assert not low, (
        f"the seed applied {applied} releases; analyze_count per table must reach {applied} "
        f"(autovacuum is off, so only the seed's own ANALYZE counts): {low}. Fix: run ANALYZE "
        "before each release apply, because the earlier applies change the tables"
    )


# --------------------------------------------------------------------------- X07


def test_P2_S03_X07_release_id_statistics_cover_every_loaded_release(fix1: Fix1World) -> None:
    assert_seeded(fix1)
    assert_world_is_real(fix1)
    loaded = n_releases_with_versions(fix1)  # the test's own count, not the seed's
    rows = query(fix1, NDISTINCT_SQL)
    assert rows, (
        "pg_stats has no row for ref.external_concept_version.release_id: the table was never "
        "analyzed (autovacuum is off). Fix: run ANALYZE on it in `std refdata seed`"
    )
    n_distinct = float(rows[0][0])
    # Postgres stores a negative n_distinct as a fraction of the row count
    rowcount = int(query(fix1, "SELECT count(*) FROM ref.external_concept_version")[0][0])
    estimated = n_distinct if n_distinct > 0 else -n_distinct * rowcount
    assert estimated >= loaded, (
        f"n_distinct of release_id is {n_distinct} (about {estimated:.1f} releases) but "
        f"{loaded} releases are loaded: the statistics are stale, the planner would estimate "
        "one row for a whole release"
    )


# --------------------------------------------------------------------------- X08


def test_P2_S03_X08_seed_stays_idempotent_with_the_statistics_refresh(fix1: Fix1World) -> None:
    assert_seeded(fix1)
    assert_world_is_real(fix1)
    # the first run must already have refreshed the statistics, or this proves nothing new
    assert all(last is not None and last > fix1.t0 for last, _ in statistics(fix1).values()), (
        "the first run did not refresh the statistics (see X05)"
    )
    entities = query(fix1, "SELECT count(*) FROM ref.entity")[0][0]
    events = len(seed_events(fix1.work))
    assert entities > 0, "the first run seeded no entity"
    again = seed(fix1.env)
    assert again.returncode == 0, (
        f"the second `std refdata seed` exited {again.returncode}:\n{out(again)[-3000:]}"
    )
    assert query(fix1, "SELECT count(*) FROM ref.entity")[0][0] == entities, (
        "the second run changed the entity count"
    )
    assert len(seed_events(fix1.work)) == events, "the second run wrote new entity.seed events"
