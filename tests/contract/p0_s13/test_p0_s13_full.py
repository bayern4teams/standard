"""P0-S13 contract tests T02 and T03: O*NET occupations on the full data (10-phase-0.md P0-S13,
#123).

Both run on `refdb_loaded` (03 §3, §9: every active release loaded; ESCO, ISCO-08 and O*NET among
them) after `std refdata seed --type occupation`, which seeds the entity type `occupation` only
(`std refdata seed [--type T]`, 02 §4). The seed is idempotent (T07), so the cached volume can be
seeded in place and reused.

T02 counts the 1:1 pairs of `ESCO_to_ONET-SOC.xlsx` with its own code: the ESCO-coded rows (the
ESCO/ISCO column holds an ESCO occupation code with a dot, or an ISCO-08 code without one, which
is the `isco08_onet` crosswalk, 10-phase-0.md P0-S08), degree one on both sides.
"""

from __future__ import annotations

from collections import Counter
from typing import Any

import pytest
from contract.p0_s08.p0_s08_refdata import XWALK_ISCO_CODE, onet_crosswalk
from p0_s13_refdata import concept_id, query, seed_ok
from support.containers import PgServer, release_dir, write_env

ONET_VERSION = "31.0"  # reference-data-setup.md §4.2

ATTACHED_SQL = (
    "SELECT c.external_id, m.via, ev.content->'attributes'->>'esco_code' "
    "FROM ref.external_concept c "
    "JOIN ref.entity_external_map m ON m.concept_id = c.concept_id "
    "JOIN ref.entity e ON e.entity_id = m.entity_id "
    "JOIN ref.external_concept_version ev ON ev.concept_id = e.seed_concept_id "
    "WHERE c.concept_type = 'onet_occupation' AND m.valid_to IS NULL "
    "AND m.match_type = 'exact' AND m.via <> 'seed'"
)
OWN_SQL = (
    "SELECT c.concept_id, e.entity_type, e.subtype, e.seed_concept_id "
    "FROM ref.external_concept c "
    "JOIN ref.entity_external_map m ON m.concept_id = c.concept_id "
    "JOIN ref.entity e ON e.entity_id = m.entity_id "
    "WHERE c.concept_type = 'onet_occupation' AND m.valid_to IS NULL "
    "AND m.match_type = 'exact' AND m.via = 'seed'"
)
# Both directions of every crosswalk pair of an O*NET occupation with its own entity, as
# (subject entity, object entity, source_code) (Attach algorithm, step 5).
EXPECTED_RELATIONS_SQL = """
WITH pairs AS (
  SELECT from_concept AS a, to_concept AS b, source_code FROM ref.concept_crosswalk
  UNION ALL
  SELECT to_concept, from_concept, source_code FROM ref.concept_crosswalk
)
SELECT DISTINCT m.entity_id, mb.entity_id, p.source_code
FROM pairs p
JOIN ref.external_concept ca ON ca.concept_id = p.a AND ca.concept_type = 'onet_occupation'
JOIN ref.entity_external_map m ON m.concept_id = p.a AND m.valid_to IS NULL
  AND m.match_type = 'exact' AND m.via = 'seed'
JOIN ref.entity_external_map mb ON mb.concept_id = p.b AND mb.valid_to IS NULL
  AND mb.match_type = 'exact'
WHERE m.entity_id <> mb.entity_id
"""
RELATIONS_SQL = (
    "SELECT subject_id, object_id, source_code FROM ref.entity_relation "
    "WHERE relation_type = 'crosswalk' AND match_type IS NULL AND valid_to IS NULL"
)


@pytest.fixture(scope="module")
def occupations(refdb_loaded: PgServer, tmp_path_factory: pytest.TempPathFactory) -> str:
    env = write_env(tmp_path_factory.mktemp("s13-full"), refdb=refdb_loaded)
    seed_ok(env, "--type", "occupation")
    return refdb_loaded.admin_url("stdref")


def _esco_pairs() -> set[tuple[str, str]]:
    """(ESCO occupation code, O*NET-SOC code) of the ESCO-coded rows of the crosswalk file."""
    rows = onet_crosswalk(release_dir("onet", ONET_VERSION))
    return {(e, s) for e, s in rows if e and s and not XWALK_ISCO_CODE.match(e)}


def test_P0_S13_T02_onet_occupations_attach_exactly_on_one_to_one_esco_pairs(
    occupations: str,
) -> None:
    # Lead default P0-S13-T02 (a): a pair whose ESCO code is no loaded occupation has no ESCO
    # entity to attach to (the loader counts the row as unmatched), so it is not counted; each
    # dropped pair is named in the messages below.
    loaded = {
        r[0]
        for r in query(
            occupations,
            "SELECT v.content->'attributes'->>'esco_code' FROM ref.external_concept c "
            "JOIN ref.external_concept_version v USING (concept_id) "
            "WHERE c.concept_type = 'esco_occupation'",
        )
    }
    all_pairs = _esco_pairs()
    pairs = {p for p in all_pairs if p[0] in loaded}
    dropped = sorted(all_pairs - pairs)
    left, right = Counter(e for e, _ in pairs), Counter(s for _, s in pairs)
    want = {s: e for e, s in pairs if left[e] == 1 and right[s] == 1}
    assert want, "the crosswalk file has no 1:1 ESCO-O*NET pair (the plan says 16, #123)"

    attached = {s: (via, esco) for s, via, esco in query(occupations, ATTACHED_SQL)}
    assert {s: e for s, (_, e) in attached.items()} == want, (
        f"{len(attached)} O*NET occupations are attached to ESCO entities, the file has "
        f"{len(want)} 1:1 pairs; only attached {sorted(set(attached) - set(want))[:5]}, only in "
        f"the file {sorted(set(want) - set(attached))[:5]}; pairs dropped because the ESCO code is "
        f"not a loaded occupation: {dropped}"
    )
    assert {via for via, _ in attached.values()} == {"crosswalk:esco_onet"}, (
        f"via of the attached occupations: {sorted({v for v, _ in attached.values()})}"
    )

    # Every other O*NET occupation has its own occupation entity (subtype onet_occupation) ...
    (total,) = query(
        occupations,
        "SELECT count(*) FROM ref.external_concept WHERE concept_type = 'onet_occupation'",
    )[0]
    own = query(occupations, OWN_SQL)
    assert len(own) == total - len(attached), (
        f"{total} O*NET occupations, {len(attached)} attached, {len(own)} with their own entity"
    )
    for cid, entity_type, subtype, seed_cid in own:
        assert (entity_type, subtype, seed_cid) == ("occupation", "onet_occupation", cid)

    # ... and a crosswalk relation to the entity of each of its crosswalk partners, in both
    # directions.
    expected = {tuple(r) for r in query(occupations, EXPECTED_RELATIONS_SQL)}
    expected |= {(o, s, c) for s, o, c in expected}
    assert expected, "no crosswalk pair of an O*NET occupation with its own entity"
    actual = {tuple(r) for r in query(occupations, RELATIONS_SQL)}
    missing = expected - actual
    assert not missing, (
        f"{len(missing)} of {len(expected)} crosswalk relations missing, e.g. {sorted(missing)[:3]}"
    )


def test_P0_S13_T03_onet_15_1252_00_is_not_attached_and_links_to_software_developer(
    occupations: str,
) -> None:
    soc = "15-1252.00"
    partners = {e for e, s in _esco_pairs() if s == soc}
    assert len(partners) >= 2, (
        f"{soc} has {len(partners)} ESCO partners in the crosswalk file; the plan says several"
    )
    onet = concept_id(occupations, "onet", soc)
    ((onet_entity, via, entity_type, seed_cid),) = query(
        occupations,
        "SELECT m.entity_id, m.via, e.entity_type, e.seed_concept_id "
        "FROM ref.entity_external_map m JOIN ref.entity e USING (entity_id) "
        "WHERE m.concept_id = %s AND m.valid_to IS NULL AND m.match_type = 'exact'",
        [onet],
    )
    assert (via, entity_type, seed_cid) == ("seed", "occupation", onet), (
        f"{soc} is attached or has no entity of its own: via {via}, type {entity_type}, "
        f"seed concept {seed_cid}"
    )

    developers = {
        r[0]
        for r in query(
            occupations,
            "SELECT entity_id FROM ref.entity_name WHERE entity_type = 'occupation' "
            "AND norm_name = 'software developer' AND source_kind = 'esco_preferred' "
            "AND valid_to IS NULL",
        )
    }
    assert developers, "no ESCO occupation entity has the preferred name 'software developer'"
    linked = {
        r[0]
        for r in query(
            occupations,
            "SELECT object_id FROM ref.entity_relation WHERE subject_id = %s "
            "AND relation_type = 'crosswalk' AND valid_to IS NULL",
            [onet_entity],
        )
    }
    assert linked & developers, (
        f"{soc} (entity {onet_entity}) has no crosswalk relation to the ESCO 'software developer' "
        f"entity {sorted(developers)}; its crosswalk relations go to {sorted(linked)[:8]}"
    )

    # "ESCO occupations get a `parent` relation to their ISCO unit group's entity."
    for entity_id in sorted(linked & developers):
        group = _isco_group_of(occupations, entity_id)
        parents = {
            r[0]
            for r in query(
                occupations,
                "SELECT e.seed_concept_id FROM ref.entity_relation r JOIN ref.entity e "
                "ON e.entity_id = r.object_id WHERE r.subject_id = %s "
                "AND r.relation_type = 'parent' AND r.valid_to IS NULL",
                [entity_id],
            )
        }
        assert concept_id(occupations, "isco08", group) in parents, (
            f"ESCO entity {entity_id} has no parent relation to the ISCO-08 group {group}"
        )


def _isco_group_of(ref_url: str, entity_id: int) -> str:
    """The 4-digit ISCO-08 code in `attributes.isco_group` of an ESCO occupation's concept: the
    code itself, or `http://data.europa.eu/esco/isco/C` + the code (P0-S08)."""
    rows: list[tuple[Any, ...]] = query(
        ref_url,
        "SELECT v.content->'attributes'->>'isco_group' FROM ref.entity e "
        "JOIN ref.external_concept_version v ON v.concept_id = e.seed_concept_id "
        "WHERE e.entity_id = %s",
        [entity_id],
    )
    return str(rows[0][0])[-4:]
