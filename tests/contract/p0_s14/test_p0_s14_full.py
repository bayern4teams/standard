"""P0-S14 contract tests T01 and T03-T06 on the full data (10-phase-0.md P0-S14).

All run on `refdb_loaded` (03 §3, §9: every active release loaded; linguist, CPE, O*NET, ESCO,
CIP 2020 and ISCED-F 2013 among them). The module fixture migrates stdwork (the cached volume may
predate the migration of this step), seeds the entity types the rules read (`technology`,
`skill`, `field_of_study`; the seed is idempotent, P0-S13-T07), then runs `std refdata suggest`
twice. T02 (location and organization) is in `test_p0_s14_planted.py`: the full data seeds neither.

Expected values come from the plan's text and from the test's own SQL over the loaded rows (L2).
Where the plan is silent, the test says so and asserts nothing beyond the plan.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pytest
from contract.p0_s13.p0_s13_refdata import seed_ok
from p0_s14_refdata import (
    dump,
    merge_rows,
    ref_rows,
    relation_rows,
    suggest_events,
    suggest_ok,
    suggestion_counts,
)
from support.cli import run_std
from support.containers import PgServer, WorkDb, write_env

ESCO_PYTHON_UUID = "ccd0a1d9"  # 10-phase-0.md P0-S14 T06, the start of the ESCO skill's UUID
SCORE_TOLERANCE = 1e-5  # similarity() is a float4; the score column is numeric

ENTITY_OF_SQL = (
    "SELECT e.entity_id FROM ref.entity e JOIN ref.external_concept c ON c.concept_id = "
    "e.seed_concept_id JOIN ref.authority a ON a.authority_id = c.authority_id "
    "JOIN ref.entity_name n ON n.entity_id = e.entity_id "
    "WHERE e.entity_type = 'technology' AND a.code = %s AND n.norm_name = 'python' "
    "AND n.trusted AND n.valid_to IS NULL GROUP BY e.entity_id ORDER BY e.entity_id"
)


@dataclass
class Full:
    ref_url: str
    work: WorkDb
    first: Any
    second: Any
    counts_before: dict[str, int]
    counts_first: dict[str, int]
    counts_second: dict[str, int]
    events_before: int
    events_first: int
    events_second: int


@pytest.fixture(scope="module")
def full(refdb_loaded: PgServer, tmp_path_factory: pytest.TempPathFactory) -> Full:
    env = write_env(tmp_path_factory.mktemp("s14-full"), refdb=refdb_loaded)
    migrated = run_std(["db", "migrate", "--target", "stdwork"], env)
    assert migrated.returncode == 0, (
        f"`std db migrate --target stdwork`:\n{migrated.stderr[-2000:]}"
    )
    for entity_type in ("technology", "skill", "field_of_study"):
        seed_ok(env, "--type", entity_type)
    work = WorkDb("stdwork", refdb_loaded)
    ref_url = refdb_loaded.admin_url("stdref")
    before, events0 = suggestion_counts(work), len(suggest_events(work))
    first = suggest_ok(env)
    after_first, events1 = suggestion_counts(work), len(suggest_events(work))
    second = suggest_ok(env)
    after_second, events2 = suggestion_counts(work), len(suggest_events(work))
    return Full(
        ref_url, work, first, second, before, after_first, after_second, events0, events1, events2
    )


# --------------------------------------------------------------------------- T01


def test_P0_S14_T01_python_of_linguist_and_onet_are_suggested_and_cpe_is_not(full: Full) -> None:
    linguist = [r[0] for r in ref_rows(full.ref_url, ENTITY_OF_SQL, ["linguist"])]
    onet = [r[0] for r in ref_rows(full.ref_url, ENTITY_OF_SQL, ["onet"])]
    assert len(linguist) == 1, f"linguist entities named Python (trusted): {linguist}"
    assert len(onet) == 1, f"O*NET software entities named Python (trusted): {onet}"
    pair = (min(linguist[0], onet[0]), max(linguist[0], onet[0]))
    rows = merge_rows(full.work)
    found = [r for r in rows if (r[1], r[2]) == pair and r[3] == "identical_trusted_name"]
    assert len(found) == 1, f"suggestions for {pair}: {dump([r[1:] for r in rows if r[1] in pair])}"

    # CPE names are all untrusted (#125): no CPE entity is in any identical-name suggestion, and
    # in particular not the entity of `python:python`.
    cpe_entities = {
        r[0]
        for r in ref_rows(
            full.ref_url,
            "SELECT e.entity_id FROM ref.entity e JOIN ref.external_concept c ON c.concept_id = "
            "e.seed_concept_id JOIN ref.authority a ON a.authority_id = c.authority_id "
            "WHERE a.code = 'cpe'",
        )
    }
    python_cpe = ref_rows(
        full.ref_url,
        "SELECT e.entity_id FROM ref.entity e JOIN ref.external_concept c ON c.concept_id = "
        "e.seed_concept_id WHERE c.external_id = 'python:python'",
    )
    assert len(python_cpe) == 1 and python_cpe[0][0] in cpe_entities, "no CPE entity python:python"
    named = {r[1] for r in rows if r[3] == "identical_trusted_name"} | {
        r[2] for r in rows if r[3] == "identical_trusted_name"
    }
    assert not named & cpe_entities, (
        f"CPE entities in identical-name suggestions: {sorted(named & cpe_entities)[:5]}"
    )


# --------------------------------------------------------------------------- T03


def test_P0_S14_T03_no_redirect_row_exists(full: Full) -> None:
    assert full.first.returncode == 0
    rows = ref_rows(full.ref_url, "SELECT count(*) FROM ref.entity_redirect")
    assert rows[0][0] == 0, f"{rows[0][0]} rows in ref.entity_redirect"


# --------------------------------------------------------------------------- T04


def test_P0_S14_T04_a_second_run_adds_no_suggestion(full: Full) -> None:
    assert full.counts_second == full.counts_first, (
        f"first run {full.counts_first}, second run {full.counts_second}"
    )
    assert sum(full.counts_first.values()) > 0, "the first run made no suggestion at all"
    # One merge.suggest event per run, with the counts of what the run added (the plan names the
    # event, not the payload; this suite reads `payload.counts` as {reason: new rows}, like the
    # `counts` of `entity.seed`).
    assert full.events_first == full.events_before + 1
    assert full.events_second == full.events_first + 1
    events = suggest_events(full.work)
    first_counts, second_counts = events[-2][1]["counts"], events[-1][1]["counts"]
    added = {k: full.counts_first[k] - full.counts_before[k] for k in full.counts_first}
    assert {k: first_counts.get(k, 0) for k in added} == added
    assert not any(second_counts.values()), f"second run counts: {second_counts}"


# --------------------------------------------------------------------------- T05

CIP_ISCEDF_SQL = """
WITH cip AS (SELECT e.entity_id FROM ref.entity e WHERE e.subtype = 'cip'),
detailed AS (
  SELECT e.entity_id FROM ref.entity e
  JOIN ref.external_concept c ON c.concept_id = e.seed_concept_id
  WHERE e.subtype = 'iscedf' AND c.external_id ~ '^F[0-9]{4}$'),
named AS (SELECT n.entity_id, n.norm_name FROM ref.entity_name n
  WHERE n.trusted AND n.valid_to IS NULL AND n.scope_binding_id IS NULL AND n.name_type <> 'code')
SELECT c.entity_id, d.entity_id, max(similarity(cn.norm_name, dn.norm_name)) AS sim
FROM cip c JOIN named cn ON cn.entity_id = c.entity_id
CROSS JOIN detailed d JOIN named dn ON dn.entity_id = d.entity_id
GROUP BY c.entity_id, d.entity_id
HAVING max(similarity(cn.norm_name, dn.norm_name)) > 0
"""


def test_P0_S14_T05_cip_proposals_trace_to_statcan_or_are_the_top_name_similarity(
    full: Full,
) -> None:
    rows = relation_rows(full.work)
    cip_ids = {
        r[0]
        for r in ref_rows(full.ref_url, "SELECT entity_id FROM ref.entity WHERE subtype = 'cip'")
    }
    detailed_ids = {
        r[0]
        for r in ref_rows(
            full.ref_url,
            "SELECT e.entity_id FROM ref.entity e JOIN ref.external_concept c ON c.concept_id = "
            "e.seed_concept_id WHERE e.subtype = 'iscedf' AND c.external_id ~ '^F[0-9]{4}$'",
        )
    }
    assert cip_ids and detailed_ids, "the full data has no CIP or no ISCED-F detailed entity"

    # (a) A StatCan proposal names its StatCan row (the concordance row in `ref.concept_crosswalk`)
    # and the `partial` flag in its evidence (#129).
    statcan = [r for r in rows if r[4] == "statcan_cip_iscedf"]
    for r in statcan:
        assert r[3] == "parent" and r[1] in cip_ids, f"statcan proposal {dump(r)}"
        assert {"statcan_row", "partial"} <= set(r[6]), f"statcan proposal evidence: {dump(r[6])}"
        found = ref_rows(
            full.ref_url,
            "SELECT 1 FROM ref.concept_crosswalk WHERE crosswalk_id = %s",
            [r[6]["statcan_row"]],
        )
        assert found, f"statcan_row {r[6]['statcan_row']} is not a row of ref.concept_crosswalk"

    # (b) A CIP 2020 code without a StatCan proposal gets one name proposal: the detailed field
    # with the highest similarity (the test's own query), none when the best score is 0.
    best: dict[int, tuple[float, set[int]]] = {}
    for cip, field_, sim in ref_rows(full.ref_url, CIP_ISCEDF_SQL):
        score = float(sim)
        if score > best.get(cip, (0.0, set()))[0] + SCORE_TOLERANCE:
            best[cip] = (score, {field_})
        elif cip in best and abs(score - best[cip][0]) <= SCORE_TOLERANCE:
            best[cip][1].add(field_)
    by_cip: dict[int, list[tuple[Any, ...]]] = {}
    for r in rows:
        if r[4] == "name_similarity":
            by_cip.setdefault(r[1], []).append(r)
    with_statcan = {r[1] for r in statcan}
    for cip in cip_ids - with_statcan:
        got = by_cip.get(cip, [])
        assert len(got) <= 1, f"CIP entity {cip} has {len(got)} name proposals"
        if cip in best:
            assert len(got) == 1, f"CIP entity {cip} has best score {best[cip][0]} but no proposal"
            _, _, obj, relation_type, _, score, _, status, _ = got[0]
            assert (relation_type, status) == ("parent", "open")
            assert obj in best[cip][1] and obj in detailed_ids, (
                f"CIP {cip}: top {best[cip][1]}, got {obj}"
            )
            assert abs(float(score) - best[cip][0]) <= SCORE_TOLERANCE
        else:
            assert not got, f"CIP entity {cip} has no similar field, yet a proposal: {dump(got)}"
    assert by_cip, "no name_similarity proposal at all"
    # Only CIP entities get proposals, and a score of 0 never.
    assert set(by_cip) <= cip_ids
    assert all(float(r[5]) > 0 for rs in by_cip.values() for r in rs)

    # (c) Nothing is linked: no `parent` relation between a CIP and an ISCED-F entity.
    linked = ref_rows(
        full.ref_url,
        "SELECT count(*) FROM ref.entity_relation r "
        "JOIN ref.entity a ON a.entity_id = r.subject_id "
        "JOIN ref.entity b ON b.entity_id = r.object_id "
        "WHERE r.relation_type = 'parent' AND ((a.subtype = 'cip' AND b.subtype = 'iscedf') "
        "OR (a.subtype = 'iscedf' AND b.subtype = 'cip'))",
    )
    assert linked[0][0] == 0, f"{linked[0][0]} parent relations between CIP and ISCED-F entities"


# --------------------------------------------------------------------------- T06

SKILL_TECH_SQL = r"""
WITH sk AS MATERIALIZED (
  SELECT DISTINCT n.entity_id AS skill,
    btrim(regexp_replace(lower(regexp_replace(n.name, '\s*\([^()]*\)\s*$', '')),
                         '\s+', ' ', 'g')) AS key
  FROM ref.entity_name n
  WHERE n.entity_type = 'skill' AND n.trusted AND n.lang = 'en' AND n.valid_to IS NULL
    AND n.scope_binding_id IS NULL AND n.name ~ '^[ -~]*$'),
tech AS MATERIALIZED (
  SELECT n.norm_name AS key, min(n.entity_id) AS tech FROM ref.entity_name n
  WHERE n.entity_type = 'technology' AND n.trusted AND n.valid_to IS NULL
    AND n.scope_binding_id IS NULL
  GROUP BY n.norm_name HAVING count(DISTINCT n.entity_id) = 1)
SELECT sk.skill, tech.tech FROM sk JOIN tech USING (key) WHERE sk.key <> ''
"""
NON_ASCII_SKILLS_SQL = (
    "SELECT DISTINCT entity_id FROM ref.entity_name WHERE entity_type = 'skill' AND trusted "
    "AND lang = 'en' AND valid_to IS NULL AND scope_binding_id IS NULL AND name !~ '^[ -~]*$'"
)


def test_P0_S14_T06_esco_python_skill_is_proposed_iff_one_technology_is_named_python(
    full: Full,
) -> None:
    skill = ref_rows(
        full.ref_url,
        "SELECT e.entity_id FROM ref.entity e JOIN ref.external_concept c ON c.concept_id = "
        "e.seed_concept_id JOIN ref.authority a ON a.authority_id = c.authority_id "
        "WHERE a.code = 'esco' AND c.external_id LIKE %s",
        [f"%/skill/{ESCO_PYTHON_UUID}-%"],
    )
    assert len(skill) == 1, f"ESCO skill {ESCO_PYTHON_UUID}...: {len(skill)} entities"
    skill_id = skill[0][0]
    names = {
        r[0]
        for r in ref_rows(
            full.ref_url,
            "SELECT name FROM ref.entity_name WHERE entity_id = %s AND trusted AND lang = 'en'",
            [skill_id],
        )
    }
    assert "Python (computer programming)" in names, f"names of the skill: {sorted(names)[:8]}"

    # The oracle: the technology entities with the trusted name "python" (norm_name).
    techs = [
        r[0]
        for r in ref_rows(
            full.ref_url,
            "SELECT DISTINCT entity_id FROM ref.entity_name WHERE entity_type = 'technology' "
            "AND trusted AND valid_to IS NULL AND scope_binding_id IS NULL "
            "AND norm_name = 'python'",
        )
    ]
    proposals = [
        r
        for r in relation_rows(full.work)
        if r[4] == "skill_technology_name" and r[1] == skill_id and r[2] in techs
    ]
    if len(techs) == 1:
        assert [(p[2], p[3]) for p in proposals] == [(techs[0], "skill_technology")], dump(
            proposals
        )
    else:
        assert not proposals, (
            f"{len(techs)} technology entities are named python, yet a proposal: {dump(proposals)}"
        )

    # In general: every ASCII skill whose name (trailing parenthetical removed) is the trusted name
    # of exactly one technology has that proposal, and nothing else is proposed for such skills.
    expected = {(int(s), int(t)) for s, t in ref_rows(full.ref_url, SKILL_TECH_SQL)}
    non_ascii = {r[0] for r in ref_rows(full.ref_url, NON_ASCII_SKILLS_SQL)}
    stored = {
        (int(r[1]), int(r[2]))
        for r in relation_rows(full.work)
        if r[4] == "skill_technology_name" and r[3] == "skill_technology"
    }
    assert expected <= stored, f"missing proposals: {sorted(expected - stored)[:5]}"
    extra = {p for p in stored - expected if p[0] not in non_ascii}
    assert not extra, f"proposals the oracle does not give: {sorted(extra)[:5]}"


# --------------------------------------------------------------------------- the whole rule

IDENTICAL_SQL = """
SELECT DISTINCT a.entity_id, b.entity_id
FROM ref.entity_name a JOIN ref.entity_name b
  ON a.entity_type = b.entity_type AND a.norm_name = b.norm_name AND a.entity_id < b.entity_id
JOIN ref.entity ea ON ea.entity_id = a.entity_id
JOIN ref.entity eb ON eb.entity_id = b.entity_id
JOIN ref.external_concept ca ON ca.concept_id = ea.seed_concept_id
JOIN ref.external_concept cb ON cb.concept_id = eb.seed_concept_id
WHERE a.trusted AND b.trusted AND a.valid_to IS NULL AND b.valid_to IS NULL
  AND a.scope_binding_id IS NULL AND b.scope_binding_id IS NULL
  AND a.name_type <> 'code' AND b.name_type <> 'code'
  AND a.entity_type NOT IN ('location', 'organization')
  AND ca.authority_id <> cb.authority_id
"""


def test_identical_trusted_name_suggestions_equal_the_independent_pair_query(full: Full) -> None:
    """The rule of the plan as one query: same type (not location, not organization), the same
    trusted `norm_name`, seeded by different authorities. Names of type `code` are not names (the
    plan is silent; recorded in evidence/P0-S14/progress.md)."""
    expected = {(int(a), int(b)) for a, b in ref_rows(full.ref_url, IDENTICAL_SQL)}
    stored = {
        (int(r[1]), int(r[2])) for r in merge_rows(full.work) if r[3] == "identical_trusted_name"
    }
    assert stored == expected, (
        f"{len(stored - expected)} suggestions the query does not give, "
        f"{len(expected - stored)} it gives that are missing"
    )
