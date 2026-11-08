"""P0-S14 contract test T02, and the rules the plan states that the full data cannot show
(10-phase-0.md P0-S14).

A fresh migrated stdref and stdwork get concepts, entities and names planted by the test's own SQL
(`p0_s14_refdata.Planter`), then `std refdata suggest` runs once. T02 is the only test here with a
number of the plan's table; the others carry no test ID (they cover the plan's rules: authorities,
trust, the Wikidata link, D7, the event) and are named for what they check.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
from contract.p0_s07.p0_s07_refdata import fresh_stdref
from contract.p0_s13.p0_s13_refdata import work_database
from p0_s14_refdata import (
    Planter,
    merge_rows,
    ref_rows,
    relation_rows,
    suggest_events,
    suggest_ok,
    suggestion_counts,
)
from support.containers import PgServer, WorkDb

EN = "en"


@dataclass
class Planted:
    ref_url: str
    work: WorkDb
    env: Path
    ids: dict[str, int] = field(default_factory=dict)
    counts: dict[str, int] = field(default_factory=dict)
    counts_second: dict[str, int] = field(default_factory=dict)
    events: list[tuple[int, dict[str, Any]]] = field(default_factory=list)


def plant(p: Planter) -> dict[str, int]:
    """Entities by role. Names are lower-case ASCII. The plan's rules distinguish: entity type,
    seed authority, trust of the name, a Wikidata item's links, D7."""
    t = lambda name, kind="common", trusted=True, lang=None: (name, kind, trusted, lang)  # noqa: E731
    ids: dict[str, int] = {}
    # industry: same name, different authorities -> suggested (the control that the run does work)
    ids["isic"] = p.entity("industry", "isic4", "9999", "isic4_code", [t("wood furniture")])
    ids["naics"] = p.entity(
        "industry", "naics2022", "999999", "naics2022_code", [t("wood furniture")]
    )
    # T02: organization and location with identical trusted names from different authorities
    ids["org_gleif"] = p.entity(
        "organization", "gleif", "L0ACME", "gleif_lei", [t("acme labs", "legal")]
    )
    ids["org_ror"] = p.entity(
        "organization", "ror", "https://ror.org/0acme00", "ror_org", [t("acme labs")]
    )
    ids["loc_a"] = p.entity("location", "geonames", "111", "geonames_feature", [t("springfield")])
    ids["loc_b"] = p.entity("location", "gleif", "L0SPRING", "gleif_lei", [t("springfield")])
    # technology: trusted/trusted (suggested), untrusted CPE (not), same authority twice (not)
    ids["py_linguist"] = p.entity(
        "technology", "linguist", "Zlang", "linguist_language", [t("zlang")]
    )
    ids["py_onet"] = p.entity(
        "technology", "onet", "zlang", "onet_software", [t("zlang", "common")]
    )
    ids["py_cpe"] = p.entity(
        "technology", "cpe", "zlang:zlang", "cpe_product", [t("zlang", "alias", False)]
    )
    ids["same_1"] = p.entity("technology", "onet", "kt1", "onet_software", [t("kotlinx")])
    ids["same_2"] = p.entity("technology", "onet", "kt2", "onet_software", [t("kotlinx")])
    # the name of type `code` is not a name; an untrusted one does not count either
    ids["code_a"] = p.entity("industry", "isic4", "62", "isic4_code", [t("62", "code")])
    ids["code_b"] = p.entity("industry", "naics2022", "62x", "naics2022_code", [t("62", "code")])
    # D7: skills and technologies
    ids["rust_tech"] = p.entity(
        "technology", "linguist", "Rustx", "linguist_language", [t("rustx")]
    )
    ids["rust_skill"] = p.entity(
        "skill",
        "esco",
        "http://esco/skill/rust",
        "esco_skill",
        [t("rustx (programming language)", "common", True, EN)],
    )
    ids["go_tech_1"] = p.entity("technology", "linguist", "Gox", "linguist_language", [t("gox")])
    ids["go_tech_2"] = p.entity("technology", "onet", "gox", "onet_software", [t("gox")])
    ids["go_skill"] = p.entity(
        "skill",
        "esco",
        "http://esco/skill/go",
        "esco_skill",
        [t("gox (computer programming)", "common", True, EN)],
    )
    ids["de_skill"] = p.entity(
        "skill",
        "esco",
        "http://esco/skill/de",
        "esco_skill",
        [t("rustx (programmiersprache)", "common", True, "de")],
    )
    ids["hidden_skill"] = p.entity(
        "skill",
        "esco",
        "http://esco/skill/hid",
        "esco_skill",
        [t("zlang (hidden)", "alias", False, EN)],
    )
    # Wikidata: item links
    p.attached_concept("naics2022", "999998", "naics2022_code", ids["isic"])  # same entity
    p.wikidata_release(
        {
            "Q1": {"lei": ["L0ACME"], "ror": ["0acme00"]},  # two organizations
            "Q2": {"lei": ["L0ACME"]},  # one link only
            "Q3": {"lei": ["L0ACME"], "isco": ["2512"]},  # isco not in ref
            "Q4": {"isic4": ["9999"], "naics": ["999998"]},  # both the same entity
            "Q5": {"isic4": ["9999"], "naics": ["999999"]},  # two industries
        }
    )
    return ids


@pytest.fixture(scope="module")
def planted(refdb: PgServer, tmp_path_factory: pytest.TempPathFactory) -> Any:
    folder = tmp_path_factory.mktemp("s14-planted")
    data_dir = folder / "data"
    data_dir.mkdir()
    with (
        work_database(refdb, folder) as work,
        fresh_stdref(refdb, work, folder / "env", data_dir) as (env, ref_url),
    ):
        with Planter(ref_url) as p:
            ids = plant(p)
        suggest_ok(env)
        counts = suggestion_counts(work)
        events = suggest_events(work)
        suggest_ok(env)
        yield Planted(ref_url, work, env, ids, counts, suggestion_counts(work), events)


def _pairs(w: Planted, reason: str) -> set[tuple[int, int]]:
    return {(r[1], r[2]) for r in merge_rows(w.work) if r[3] == reason}


def _ordered(w: Planted, *roles: str) -> tuple[int, int]:
    a, b = sorted(w.ids[r] for r in roles)
    return (a, b)


# --------------------------------------------------------------------------- T02


def test_P0_S14_T02_no_identical_name_suggestion_for_location_or_organization(
    planted: Planted,
) -> None:
    w = planted
    # Both identical-name pairs exist in the data (the test's own query), so the zero is the rule.
    twins = ref_rows(
        w.ref_url,
        "SELECT a.entity_type, count(*) FROM ref.entity_name a JOIN ref.entity_name b "
        "ON a.entity_type = b.entity_type AND a.norm_name = b.norm_name "
        "AND a.entity_id < b.entity_id WHERE a.trusted AND b.trusted "
        "AND a.entity_type IN ('location', 'organization') GROUP BY a.entity_type",
    )
    assert {r[0] for r in twins} == {"location", "organization"}
    assert _pairs(w, "identical_trusted_name"), "the run made no identical-name suggestion at all"
    types = ref_rows(
        w.ref_url,
        "SELECT entity_id, entity_type FROM ref.entity "
        "WHERE entity_type IN ('location', 'organization')",
    )
    banned = {r[0] for r in types}
    bad = [
        r
        for r in merge_rows(w.work)
        if r[3] == "identical_trusted_name" and (r[1] in banned or r[2] in banned)
    ]
    assert not bad, f"{len(bad)} identical-name suggestions for a location or an organization"


# --------------------------------------------------------------------------- the plan's other rules


def test_identical_trusted_names_of_different_authorities_are_suggested_and_only_those(
    planted: Planted,
) -> None:
    w = planted
    assert _pairs(w, "identical_trusted_name") == {
        _ordered(w, "isic", "naics"),
        _ordered(w, "py_linguist", "py_onet"),
        _ordered(w, "go_tech_1", "go_tech_2"),  # also a pair of trusted names (D7's ambiguity)
    }, "untrusted, same-authority and code names must not be suggested"


def test_suggestions_are_open_ordered_and_carry_the_event_of_the_run(planted: Planted) -> None:
    w = planted
    rows = merge_rows(w.work)
    assert rows and all(r[1] < r[2] and r[5] == "open" for r in rows)
    assert len(w.events) == 1, "one merge.suggest event for the first run"
    assert {r[6] for r in rows} | {r[8] for r in relation_rows(w.work)} == {w.events[0][0]}


def test_the_event_counts_are_the_rows_the_run_added_and_a_second_run_adds_none(
    planted: Planted,
) -> None:
    w = planted
    counts = w.events[0][1]["counts"]
    assert {k: counts.get(k, 0) for k in w.counts} == w.counts
    assert w.counts_second == w.counts
    assert len(suggest_events(w.work)) == 2


def test_a_wikidata_item_linking_two_entities_of_one_type_is_a_merge_suggestion(
    planted: Planted,
) -> None:
    w = planted
    got = {(r[1], r[2]): r[4] for r in merge_rows(w.work) if r[3] == "wikidata_shared_item"}
    assert set(got) == {_ordered(w, "org_gleif", "org_ror"), _ordered(w, "isic", "naics")}
    assert "Q1" in str(got[_ordered(w, "org_gleif", "org_ror")])
    assert "Q5" in str(got[_ordered(w, "isic", "naics")])


def test_skill_technology_names_need_exactly_one_technology_with_the_stripped_name(
    planted: Planted,
) -> None:
    w = planted
    got = {(r[1], r[2], r[3]) for r in relation_rows(w.work) if r[4] == "skill_technology_name"}
    assert got == {(w.ids["rust_skill"], w.ids["rust_tech"], "skill_technology")}, (
        "go: two technologies; de: not English; hidden: untrusted"
    )


def test_no_cip_proposal_without_cip_entities_and_nothing_is_linked(planted: Planted) -> None:
    w = planted
    assert [
        r for r in relation_rows(w.work) if r[4] in ("statcan_cip_iscedf", "name_similarity")
    ] == []
    assert ref_rows(w.ref_url, "SELECT count(*) FROM ref.entity_relation")[0][0] == 0
