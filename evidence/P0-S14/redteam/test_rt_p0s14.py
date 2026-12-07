"""RED TEAM probes, P0-S14 round 1 (evidence/P0-S14/REDTEAM.md). TEMPORARY COPY.

Run pattern (P0-S16): `cp evidence/P0-S14/redteam/test_rt_p0s14.py
tests/contract/p0_s14/ && pytest tests/contract/p0_s14/test_rt_p0s14.py -q -s`
then remove the copy. Nothing here imports `standard.*` (D1: outcomes read with own SQL).

RT14-01 schema constraints and grants of the two step tables (as designed in the plan SQL).
RT14-02 hostile Wikidata content: an attribute value that is not a JSON array.
RT14-03 D7 name rule at the edges: nested parenthetical; quotes/backslash in the evidence JSON.
RT14-04 CIP top-1 with an exact similarity tie: exactly one proposal, idempotent rerun.
RT14-05 D1: the full data re-checked with this file's own SQL (counts, redirect zero,
      one event per run with the counts it added, no location/organization identical-name row).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import psycopg
import pytest
from contract.p0_s07.p0_s07_refdata import fresh_stdref, out
from contract.p0_s13.p0_s13_refdata import seed_ok, work_database
from p0_s14_refdata import (
    Planter,
    merge_rows,
    ref_rows,
    relation_rows,
    suggest,
    suggest_events,
    suggest_ok,
    suggestion_counts,
    work_rows,
)
from support.cli import run_std
from support.containers import PgServer, WorkDb, write_env

EN = "en"


# ------------------------------------------------------------------ the planted rt world
@dataclass
class World:
    ref_url: str
    work: WorkDb
    ids: dict[str, int] = field(default_factory=dict)
    counts: dict[str, int] = field(default_factory=dict)
    counts_second: dict[str, int] = field(default_factory=dict)


@pytest.fixture(scope="module")
def rt_world(refdb: PgServer, tmp_path_factory: pytest.TempPathFactory) -> World:
    folder = tmp_path_factory.mktemp("s14-rt")
    data_dir = folder / "data"
    data_dir.mkdir()
    with (
        work_database(refdb, folder) as work,
        fresh_stdref(refdb, work, folder / "env", data_dir) as (env, ref_url),
    ):
        ids: dict[str, int] = {}
        with Planter(ref_url) as p:
            t = lambda n, k="common", tr=True, la=None: (n, k, tr, la)  # noqa: E731
            # control skill/technology pair with quotes and a backslash in the stored name
            ids["pyq_tech"] = p.entity("technology", "linguist", "RtPyq", "linguist_language", [t('pyq"z')])
            ids["pyq_skill"] = p.entity(
                "skill", "esco", "http://esco/skill/pyq", "esco_skill",
                [t('pyq"z (a "quoted" \\ thing)', "common", True, EN)],
            )
            # nested parenthetical: the code's regex does not strip `(a (b))` -> no match
            ids["q_tech"] = p.entity("technology", "linguist", "RtQ", "linguist_language", [t("rtqlang")])
            ids["q_skill"] = p.entity(
                "skill", "esco", "http://esco/skill/q", "esco_skill",
                [t("rtqlang (a (b))", "common", True, EN)],
            )
            # CIP tie: one cip entity, two detailed iscedf entities with the same trusted name
            ids["cip"] = p.entity(
                "field_of_study", "cip2020", "60.9999", "cip2020_code",
                [t("quantum studies")], subtype="cip",
            )
            ids["is_a"] = p.entity(
                "field_of_study", "iscedf2013", "F1111", "iscedf2013_field",
                [t("quantum studies")], subtype="iscedf",
            )
            ids["is_b"] = p.entity(
                "field_of_study", "iscedf2013", "F2222", "iscedf2013_field",
                [t("quantum studies")], subtype="iscedf",
            )
        suggest_ok(env)
        counts = suggestion_counts(work)
        suggest_ok(env)
        yield World(ref_url, work, ids, counts, suggestion_counts(work))


def _rel(w: World, reason: str) -> list[Any]:
    return [r for r in relation_rows(w.work) if r[4] == reason]


def test_RT14_03_nested_parenthetical_and_json_hostile_name(rt_world: World) -> None:
    w = rt_world
    stored = {(r[1], r[2]): r for r in _rel(w, "skill_technology_name")}
    # control: quotes/backslash round-trip byte-exact through the jsonb evidence
    ctrl = stored.get((w.ids["pyq_skill"], w.ids["pyq_tech"]))
    assert ctrl is not None, f"control pair missing: {sorted(stored)}"
    ev = ctrl[6]
    assert ev["skill_name"] == 'pyq"z (a "quoted" \\ thing)', dump(ev)
    # nested parenthetical: documented behavior (not stripped -> no proposal). Observation F-N1.
    assert (w.ids["q_skill"], w.ids["q_tech"]) not in stored
    assert all(r[1] != w.ids["q_skill"] for r in stored), "nested-parenthetical skill was proposed"


def dump(obj: Any) -> str:
    return json.dumps(obj, default=str)[:800]


def test_RT14_04_cip_tie_gives_exactly_one_proposal_and_rerun_adds_none(rt_world: World) -> None:
    w = rt_world
    cip_rows = [r for r in _rel(w, "name_similarity")]
    assert [(r[1], r[3], r[7]) for r in cip_rows] == [
        (w.ids["cip"], "parent", "open")
    ], f"cip proposals: {dump(cip_rows)}"
    obj, score = cip_rows[0][2], float(cip_rows[0][5])
    assert obj in {w.ids["is_a"], w.ids["is_b"]} and score == pytest.approx(1.0), dump(cip_rows[0])
    assert w.counts_second == w.counts, f"second run: {w.counts} -> {w.counts_second}"


def test_RT14_01_constraints_and_grants_of_the_step_tables(rt_world: World) -> None:
    w = rt_world
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        with psycopg.connect(w.work.app_url(), autocommit=True) as c:
            c.execute("DELETE FROM work.merge_suggestion")
    with pytest.raises(psycopg.errors.CheckViolation):  # a > b violates CHECK (entity_a < entity_b)
        with psycopg.connect(w.work.admin_url(), autocommit=True) as c:
            c.execute(
                "INSERT INTO work.merge_suggestion (entity_a, entity_b, reason, evidence, event_id)"
                " VALUES (9, 5, 'identical_trusted_name', '{}', 1)"
            )
    with pytest.raises(psycopg.errors.CheckViolation):  # reason locked by the plan
        with psycopg.connect(w.work.admin_url(), autocommit=True) as c:
            c.execute(
                "INSERT INTO work.merge_suggestion (entity_a, entity_b, reason, evidence, event_id)"
                " VALUES (5, 9, 'identical_name', '{}', 1)"
            )
    with pytest.raises(psycopg.errors.CheckViolation):  # relation_type locked by the plan
        with psycopg.connect(w.work.admin_url(), autocommit=True) as c:
            c.execute(
                "INSERT INTO work.relation_suggestion"
                " (subject_id, object_id, relation_type, reason, evidence, event_id)"
                " VALUES (5, 9, 'sibling', 'name_similarity', '{}', 1)"
            )
    # by design (0003 grants UPDATE for the P2-S07 reviewer): std_app may set status, not DELETE;
    # the SELECT grant of std_app is exercised by the DELETE refusal above and merge_rows here.
    assert merge_rows(w.work), "no merge suggestions planted for the grant check"


@pytest.fixture(scope="module")
def bad_wiki(refdb: PgServer, tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, WorkDb]:
    folder = tmp_path_factory.mktemp("s14-badwiki")
    data_dir = folder / "data"
    data_dir.mkdir()
    with (
        work_database(refdb, folder) as work,
        fresh_stdref(refdb, work, folder / "env", data_dir) as (env, ref_url),
    ):
        with Planter(ref_url) as p:
            ids = {}
            ids["a"] = p.entity("organization", "gleif", "RTL0A", "gleif_lei", [("acme rt", "legal", True, None)])
            ids["b"] = p.entity("organization", "ror", "https://ror.org/0qrt", "ror_org", [("acme rt2", "common", True, None)])
            # a deliberately malformed attribute: a scalar where the loader writes an array
            row = p.conn.execute(
                "INSERT INTO ref.authority_release (authority_id, version, retrieved_at,"
                " local_path, sha256, status) SELECT authority_id, 'rt', now(), '/rt', 'x',"
                " 'active' FROM ref.authority WHERE code = 'wikidata' RETURNING release_id"
            ).fetchone()
            cid = p.concept("wikidata", "QRT6", "wikidata_item")
            p.conn.execute(
                "INSERT INTO ref.external_concept_version (concept_id, release_id, content,"
                " content_hash) VALUES (%s, %s, %s, 'rtQ6')",
                [cid, int(row[0]), '{"attributes": {"lei": "RTL0A"}, "names": []}'],
            )
        yield env, work


def test_RT14_02_scalar_wikidata_attribute_fails_closed_without_partial_state(
    bad_wiki: tuple[Path, WorkDb],
) -> None:
    env, work = bad_wiki
    r = suggest(env)
    err = out(r)
    assert r.returncode != 0, f"command accepted malformed wikidata content: {err[-500:]}"
    assert "jsonb" in err.lower() or "element" in err.lower(), err[-600:]
    # fail-closed: nothing committed by the aborted run
    assert work_rows(work, "SELECT count(*) FROM work.merge_suggestion")[0][0] == 0
    assert work_rows(work, "SELECT count(*) FROM work.relation_suggestion")[0][0] == 0
    assert suggest_events(work) == []


# ------------------------------------------------------------------ D1: full-data claim check
@dataclass
class Full2:
    ref_url: str
    work: WorkDb
    added_first: dict[str, int]
    added_second: dict[str, int]
    counts: dict[str, int]


@pytest.fixture(scope="module")
def full2(refdb_loaded: PgServer, tmp_path_factory: pytest.TempPathFactory) -> Full2:
    env = write_env(tmp_path_factory.mktemp("s14-rt-full"), refdb=refdb_loaded)
    migrated = run_std(["db", "migrate", "--target", "stdwork"], env)
    assert migrated.returncode == 0
    for entity_type in ("technology", "skill", "field_of_study"):
        seed_ok(env, "--type", entity_type)
    work = WorkDb("stdwork", refdb_loaded)
    ref_url = refdb_loaded.admin_url("stdref")
    c0, e0 = suggestion_counts(work), len(suggest_events(work))
    suggest_ok(env)
    c1, e1 = suggestion_counts(work), len(suggest_events(work))
    suggest_ok(env)
    c2 = suggestion_counts(work)
    assert e1 == e0 + 1  # one merge.suggest event per run
    return Full2(ref_url, work, {k: c1[k] - c0[k] for k in c0}, {k: c2[k] - c1[k] for k in c1}, c2)


def test_RT14_05_full_data_claims_with_own_sql(full2: Full2) -> None:
    w = full2
    # claim (progress.md T04): a second run adds 0 suggestions -- my own runs on the volume
    assert sum(w.added_second.values()) == 0, f"second run added: {w.added_second}"
    # claim: one merge.suggest event per run with the counts of the rows it added
    events = suggest_events(w.work)
    assert {k: events[-2][1]["counts"].get(k, 0) for k in w.added_first} == w.added_first
    assert not any(events[-1][1]["counts"].values())
    # claim (plan T03): no redirect exists -- my own SQL
    assert ref_rows(w.ref_url, "SELECT count(*) FROM ref.entity_redirect")[0][0] == 0
    # claim: every suggestion's event_id is a merge.suggest event of a run
    orphan = work_rows(
        w.work,
        "SELECT count(*) FROM work.merge_suggestion s LEFT JOIN work.decision_event e"
        " ON e.event_id = s.event_id WHERE e.event_id IS NULL OR e.action <> 'merge.suggest'",
    )
    assert orphan[0][0] == 0
    # claim (plan T02 on full data): no identical-name suggestion for location/organization
    # (ref.* and work.* are separate databases: the join is done in python)
    pairs = {
        (r[1], r[2])
        for r in merge_rows(w.work)
        if r[3] == "identical_trusted_name"
    }
    banned = {
        r[0]
        for r in ref_rows(
            w.ref_url,
            "SELECT entity_id FROM ref.entity WHERE entity_type IN ('location','organization')",
        )
    }
    assert not {p for pr in pairs for p in pr if p in banned}, "loc/org in identical-name rows"
