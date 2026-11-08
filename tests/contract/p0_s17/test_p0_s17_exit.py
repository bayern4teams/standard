"""P0-S17 contract tests T01 and T02: the phase-0 exit criteria X0.1 and X0.3 (10-phase-0.md
P0-S17; reference-data-setup.md §1).

Both run on `refdb_loaded` (03 §3, §9: every active release of STD_DATA_DIR loaded by `std refdata
load`). T01 compares each source's active release with its SHA256SUMS file, hashed by the test. T02
seeds every entity type with `std refdata seed`, runs `std refdata status --report`, and compares
every number of the report with the test's own SQL.

The expected values come from reference-data-setup §1 (the source list), the files themselves, and
the test's SQL. Nothing here imports `standard.*` (03 §2).
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import psycopg
import pytest
from support.cli import run_std
from support.containers import PgServer, release_dir, std_data_dir, write_env
from support.evidence import save_json, save_sql

# reference-data-setup §1: the authority of every source the project uses, in the table's order.
# The table's crosswalks have no authority of their own in ref.authority (0002_authorities.sql),
# so they have no entry.
SOURCES = (
    "esco",
    "isco08",
    "onet",
    "cip2020",
    "iscedf2013",
    "isced2011",
    "isic5",
    "isic4",
    "nace2",
    "nace21",
    "naics2022",
    "gleif",
    "gleif_elf",
    "ror",
    "cpe",
    "linguist",
    "geonames",
    "iso639_3",
    "psl",
    "wikidata",
)
# 10-phase-0.md P0-S17 T01: a source behind a gate is "gated" while its release is not on disk.
# G-ESCO is met once the owner has registered ESCO 1.2.1 (90-owner-actions.md §2); the entry stays
# so that the test lists the gate again if the release folder is ever missing.
GATES = {
    "esco": "G-ESCO",
    "nace2": "G-NACE",
    "nace21": "G-NACE",
    "wikidata": "handoff-02 terms (#214)",
}

ACTIVE_SQL = (
    "SELECT a.code, r.version, r.sha256 FROM ref.authority_release r "
    "JOIN ref.authority a ON a.authority_id = r.authority_id WHERE r.status = 'active' "
    "ORDER BY a.code"
)


def _has_release(data_dir: Path, source: str) -> bool:
    return any((data_dir / "releases" / source).glob("*/MANIFEST.json"))


def test_P0_S17_T01_every_source_has_an_active_release_with_the_sha256_of_its_sums(
    refdb_loaded: PgServer,
) -> None:
    data_dir = std_data_dir()
    assert data_dir is not None, "STD_DATA_DIR is not set"
    with psycopg.connect(refdb_loaded.admin_url("stdref")) as conn:
        rows = conn.execute(ACTIVE_SQL).fetchall()
    active = {code: (version, sha256) for code, version, sha256 in rows}

    problems: list[str] = []
    status: dict[str, dict[str, str]] = {}
    for source in SOURCES:
        if source in GATES and not _has_release(data_dir, source):
            status[source] = {"status": "gated", "gate": GATES[source]}
            continue
        if source not in active:
            status[source] = {"status": "no active release"}
            problems.append(f"{source}: no active release (a release is on disk)")
            continue
        version, recorded = active[source]
        # release_dir fails with `release <source>/<version> missing` when the folder is gone
        sums = (release_dir(source, version) / "SHA256SUMS").read_bytes()
        expected = hashlib.sha256(sums).hexdigest()
        status[source] = {"status": "ok", "version": version}
        if recorded != expected:
            status[source]["status"] = "sha256 differs"
            problems.append(
                f"{source}/{version}: ref.authority_release.sha256 {recorded} != "
                f"sha256(SHA256SUMS) {expected}"
            )
    save_sql("T01_active_releases", ACTIVE_SQL, [list(r) for r in rows])
    save_json("t01_sources", status)

    assert not problems, "X0.1 failed:\n" + "\n".join(problems)
    open_gates = {s: g for s, g in GATES.items() if status[s]["status"] == "gated"}
    if open_gates:
        listing = "; ".join(f"{gate}: {s}" for s, gate in sorted(open_gates.items()))
        pytest.fail(
            f"phase 0 cannot exit while a gate is open. Open gates: {listing}. Fix: the owner "
            "downloads or approves the release (90-owner-actions.md §1-§2), registers it, and "
            "reruns verify.sh",
            pytrace=False,
        )


# --------------------------------------------------------------------------- T02

REPORT_KEYS = {"authorities", "entity_types", "database_bytes", "top_relations"}
ENTITY_KEYS = {"entities", "current_names", "trusted_names", "vector_candidate_names"}
TYPES_SQL = "SELECT code, uses_vectors FROM ref.entity_type ORDER BY code"
ENTITIES_SQL = "SELECT entity_type, count(*) FROM ref.entity GROUP BY entity_type"
# `valid_to IS NULL` marks a current name (ref.entity_name indexes); #125: trusted is a column.
NAMES_SQL = (
    "SELECT n.entity_type, count(*), count(*) FILTER (WHERE n.trusted), "
    "count(*) FILTER (WHERE t.uses_vectors) FROM ref.entity_name n "
    "JOIN ref.entity_type t ON t.code = n.entity_type WHERE n.valid_to IS NULL "
    "GROUP BY n.entity_type"
)
AUTHORITY_SQL = (
    "SELECT a.code, r.version, r.sha256, r.counts FROM ref.authority_release r "
    "JOIN ref.authority a ON a.authority_id = r.authority_id WHERE r.status = 'active'"
)
DB_SIZE_SQL = "SELECT pg_database_size('stdref'), pg_database_size('stdwork')"
# The report's reading of "relations": tables, partitioned tables and materialized views of stdref
# (an index is counted inside its table by pg_total_relation_size), system schemas left out.
RELATION_SQL = (
    "SELECT n.nspname || '.' || c.relname, pg_total_relation_size(c.oid) FROM pg_class c "
    "JOIN pg_namespace n ON n.oid = c.relnamespace WHERE c.relkind IN ('r', 'p', 'm') "
    "AND n.nspname NOT IN ('pg_catalog', 'information_schema', 'pg_toast') "
    "ORDER BY 2 DESC, 1 LIMIT 10"
)
SEED_TIMEOUT_S = 6 * 3600  # a first seed of every type is long (support.cli.TIMEOUT_S is 1 h)
ALL_RELATION_SQL = RELATION_SQL.replace(" LIMIT 10", "")


def _sizes(url: str) -> Sizes:
    """(stdref bytes, stdwork bytes) and the size of every relation of stdref, in one connection."""
    with psycopg.connect(url) as conn:
        dbs = conn.execute(DB_SIZE_SQL).fetchone()
        rels = conn.execute(ALL_RELATION_SQL).fetchall()
    assert dbs is not None
    return (dbs[0], dbs[1]), {name: size for name, size in rels}


Sizes = tuple[tuple[int, int], dict[str, int]]


@dataclass
class Report:
    data: dict[str, Any]  # refdata.json
    ref_url: str
    before: Sizes  # the test's own size readings just before and after the command
    after: Sizes


@pytest.fixture(scope="module")
def report(refdb_loaded: PgServer, tmp_path_factory: pytest.TempPathFactory) -> Report:
    env = write_env(tmp_path_factory.mktemp("s17-report"), refdb=refdb_loaded)
    ref_url = refdb_loaded.admin_url("stdref")
    for cmd in (["db", "migrate", "--target", "stdwork"], ["refdata", "seed"]):
        done = run_std(cmd, env, timeout=SEED_TIMEOUT_S)
        assert done.returncode == 0, (
            f"`std {' '.join(cmd)}`:\n{(done.stdout + done.stderr)[-2000:]}"
        )
    before = _sizes(ref_url)
    done = run_std(["refdata", "status", "--report"], env)
    after = _sizes(ref_url)
    assert done.returncode == 0, (
        f"`std refdata status --report` exited {done.returncode}:\n"
        f"{(done.stdout + done.stderr)[-2000:]}"
    )
    # the command runs in the .env folder, so its relative path lands there
    path = env.parent / "evidence" / "P0-S17" / "refdata.json"
    assert path.is_file(), f"`std refdata status --report` wrote no {path.relative_to(env.parent)}"
    data = json.loads(path.read_text(encoding="utf-8"))
    save_json("refdata", data)
    return Report(data, ref_url, before, after)


def test_P0_S17_T02_refdata_json_equals_the_tests_own_sql(report: Report) -> None:
    data, ref_url, before, after = report.data, report.ref_url, report.before, report.after
    assert set(data) == REPORT_KEYS, f"keys of refdata.json: {sorted(data)}"

    with psycopg.connect(ref_url) as conn:
        types = conn.execute(TYPES_SQL).fetchall()
        entities = dict(conn.execute(ENTITIES_SQL).fetchall())
        names = {t: (n, tr, v) for t, n, tr, v in conn.execute(NAMES_SQL).fetchall()}
        authorities = conn.execute(AUTHORITY_SQL).fetchall()
    save_sql(
        "T02_entity_types",
        f"{TYPES_SQL};\n{ENTITIES_SQL};\n{NAMES_SQL}",
        [[t, entities.get(t, 0), *names.get(t, (0, 0, 0))] for t, _ in types],
    )

    # per authority: the active version, its sha256 and its counts
    assert set(data["authorities"]) == {a[0] for a in authorities}, sorted(data["authorities"])
    for code, version, sha256, counts in authorities:
        assert data["authorities"][code] == {
            "version": version,
            "sha256": sha256,
            "counts": counts,
        }, f"authority {code}"

    # per entity type (every type of ref.entity_type): the four counts. The vector-candidate count
    # is the current-name count of a type with uses_vectors = true and 0 for every other type.
    assert set(data["entity_types"]) == {t for t, _ in types}, sorted(data["entity_types"])
    for code, uses_vectors in types:
        count, trusted, vector = names.get(code, (0, 0, 0))
        assert data["entity_types"][code] == {
            "entities": entities.get(code, 0),
            "current_names": count,
            "trusted_names": trusted,
            "vector_candidate_names": vector,
        }, f"entity type {code}"
        assert vector == (count if uses_vectors else 0), f"{code}: own SQL is inconsistent"
    # the load and the seed ran: the report is not a table of zeros
    assert (
        names.get("skill", (0, 0, 0))[0] > 0
        and data["entity_types"]["skill"]["vector_candidate_names"] > 0
    ), "no current skill names: `std refdata seed` did not seed the ESCO skills"

    # sizes. The database may change a little between the commands (autovacuum), so a number must
    # lie between the test's readings from before and after the command; both readings are equal
    # when the database is quiet.
    for i, name in enumerate(("stdref", "stdwork")):
        low, high = sorted((before[0][i], after[0][i]))
        got = data["database_bytes"][name]
        assert low <= got <= high, f"pg_database_size('{name}'): {got} not in [{low}, {high}]"
    assert set(data["database_bytes"]) == {"stdref", "stdwork"}
    top = data["top_relations"]
    assert len(top) == 10, f"top_relations has {len(top)} entries"
    assert [t["bytes"] for t in top] == sorted((t["bytes"] for t in top), reverse=True)
    top_names = {t["relation"] for t in top}
    expected = [
        {n for n, _ in sorted(rels.items(), key=lambda kv: (-kv[1], kv[0]))[:10]}
        for _, rels in (before[1], after[1])
    ]
    assert top_names in expected, f"top relations {sorted(top_names)} != {expected}"
    for entry in top:
        low, high = sorted((before[1][entry["relation"]], after[1][entry["relation"]]))
        assert low <= entry["bytes"] <= high, f"{entry['relation']}: {entry['bytes']} not in range"
    save_sql(
        "T02_sizes",
        f"{DB_SIZE_SQL};\n{RELATION_SQL}",
        [list(after[0]), *sorted(after[1].items(), key=lambda kv: -kv[1])[:10]],
    )
