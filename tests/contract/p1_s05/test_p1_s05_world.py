"""P1-S05 contract tests T01-T05, T11 and T12 on the seeded world (20-phase-1.md P1-S05).

All run on `refdb_loaded` with every entity type seeded (`p1_s05_world.world_for`). Every test
calls `standard.match.tier0.decide` as `std_app`, the role the app runs as (stdref/0008 gives it
the right on `public_api.resolve`), and compares the result with the test's own SQL over stdref
(`p1_s05_world`). The plan's examples name a few entities; the sets of candidates and their sizes
always come from the oracle, never from an assumption about the data (T02-T04, T11).
"""

from __future__ import annotations

from typing import Any

import pytest
from p1_s05_world import (
    CODE_621,
    ESCO_SOFTWARE_DEVELOPER,
    GEONAMES_PARIS_FR,
    GEONAMES_PARIS_TX,
    MICROSOFT_LEI,
    NAME_TYPES_SQL,
    ONET_SOFTWARE_DEVELOPERS,
    ORACLE_COUNTS_SQL,
    World,
    binding,
    entity_of,
    oracle_set,
    policy_of,
    suspected,
    with_attribute,
    world_for,
)
from support import gen
from support.containers import PgServer
from support.evidence import save_json, save_sql

BINDING_ID = 7001  # no scoped name or rejection exists for it: only global names count


@pytest.fixture(scope="module")
def world(refdb_loaded: PgServer, tmp_path_factory: pytest.TempPathFactory) -> World:
    return world_for(refdb_loaded, tmp_path_factory)


def run(
    world: World,
    entity_type: str,
    norm: str,
    display: str | None = None,
    context: dict[str, Any] | None = None,
) -> Any:
    """`decide` as std_app on the world, for a global binding of the type."""
    from standard.match.tier0 import decide

    with world.ref() as ref, world.work() as work:
        return decide(
            ref,
            work,
            binding=binding(BINDING_ID, entity_type),
            norm_value=norm,
            display_value=display if display is not None else norm,
            context=context or {},
            policy=policy_of(work, entity_type),
        )


def cand_ids(result: Any) -> set[int]:
    return {c.entity_id for c in result.candidates}


# --------------------------------------------------------------------------- T01


def test_P1_S05_T01_software_developer_resolves_to_the_esco_entity_by_alias(world: World) -> None:
    # P1S05-Q (1a): the plan's example "software developer" is a trusted name of three occupation
    # entities in the loaded data (two ESCO, one O*NET), so the test uses an ESCO alt label that
    # only the ESCO software-developer entity carries; the oracle proves that first.
    alias = "battery software developer"
    with world.ref() as ref:
        esco = entity_of(ref, "esco", ESCO_SOFTWARE_DEVELOPER)
        found = oracle_set(ref, "occupation", alias)
    # Precondition: exactly one trusted occupation entity has this name, and it is the ESCO one.
    assert found == [esco], f"occupation entities with the trusted name: {found}, ESCO: {esco}"

    r = run(world, "occupation", alias, "Battery Software Developer")

    assert (r.state, r.entity_id, r.method) == ("resolved", esco, "tier0.alias"), r


# --------------------------------------------------------------------------- T02


def test_P1_S05_T02_software_engineer_is_ambiguous_between_esco_and_onet(world: World) -> None:
    with world.ref() as ref:
        esco = entity_of(ref, "esco", ESCO_SOFTWARE_DEVELOPER)
        onet = entity_of(ref, "onet", ONET_SOFTWARE_DEVELOPERS)
        expected = oracle_set(ref, "occupation", "software engineer")
    save_sql("T02_oracle", "ORACLE_SET_SQL occupation 'software engineer'", [[len(expected)]])
    # #123: the two canonical entities are different, and both carry the name.
    assert esco != onet
    assert {esco, onet} <= set(expected), f"oracle {expected}, ESCO {esco}, O*NET {onet}"

    r = run(world, "occupation", "software engineer", "Software Engineer")

    assert r.state == "ambiguous" and r.entity_id is None, r
    assert cand_ids(r) == set(expected), f"candidates {sorted(cand_ids(r))}, oracle {expected}"


# --------------------------------------------------------------------------- T03


def test_P1_S05_T03_paris_needs_the_country_and_never_the_population(world: World) -> None:
    with world.ref() as ref:
        fr_paris = entity_of(ref, "geonames", GEONAMES_PARIS_FR)
        tx_paris = entity_of(ref, "geonames", GEONAMES_PARIS_TX)
        everywhere = oracle_set(ref, "location", "paris")
        in_france = with_attribute(ref, everywhere, "country", "FR")
    save_sql("T03_oracle", "ORACLE_SET_SQL location 'paris'", [[len(everywhere), len(in_france)]])
    assert {fr_paris, tx_paris} <= set(everywhere), f"oracle {len(everywhere)} entities"
    assert fr_paris in in_france and tx_paris not in in_france

    without = run(world, "location", "paris", "Paris")
    assert without.state == "ambiguous" and without.entity_id is None, without
    assert cand_ids(without) == set(everywhere)
    assert {fr_paris, tx_paris} <= cand_ids(without)

    with_fr = run(world, "location", "paris", "Paris", {"country": "FR"})
    if len(in_france) == 1:
        assert (with_fr.state, with_fr.entity_id) == ("resolved", fr_paris), with_fr
        assert with_fr.method == "tier0.loc_rule"
    else:
        assert with_fr.state == "ambiguous" and with_fr.entity_id is None, with_fr
        assert cand_ids(with_fr) == set(in_france), (
            f"candidates {sorted(cand_ids(with_fr))}, oracle FR set {in_france}"
        )
    # The context is compared in upper case (the plan: country = upper(context.country)).
    lower = run(world, "location", "paris", "Paris", {"country": "fr"})
    assert (lower.state, lower.entity_id, cand_ids(lower)) == (
        with_fr.state,
        with_fr.entity_id,
        cand_ids(with_fr),
    )


# --------------------------------------------------------------------------- T04


def test_P1_S05_T04_microsoft_corporation_needs_a_context_that_agrees(world: World) -> None:
    norm = "microsoft corporation"
    with world.ref() as ref:
        lei_entity = entity_of(ref, "gleif", MICROSOFT_LEI)
        everywhere = oracle_set(ref, "organization", norm)
        in_us = with_attribute(ref, everywhere, "country", "US")
        in_de = with_attribute(ref, everywhere, "country", "DE")
    save_sql(
        "T04_oracle", "ORACLE_SET_SQL organization", [[len(everywhere), len(in_us), len(in_de)]]
    )
    assert lei_entity in everywhere and lei_entity in in_us, (
        f"oracle {len(everywhere)} entities, US {len(in_us)}, LEI entity {lei_entity}"
    )

    no_context = run(world, "organization", norm, "MICROSOFT CORPORATION")
    assert (no_context.state, no_context.reason) == ("needs_review", "org_context_missing")
    assert no_context.entity_id is None and cand_ids(no_context) == set(everywhere)

    us = run(world, "organization", norm, "MICROSOFT CORPORATION", {"country": "US"})
    if len(in_us) == 1:
        assert (us.state, us.entity_id, us.method) == ("resolved", lei_entity, "tier0.org_rule")
    else:
        assert us.state == "ambiguous" and us.entity_id is None, us
        assert cand_ids(us) == set(in_us)

    de = run(world, "organization", norm, "MICROSOFT CORPORATION", {"country": "DE"})
    if not in_de:
        assert (de.state, de.reason) == ("needs_review", "org_context_disagrees"), de
        assert de.entity_id is None and cand_ids(de) == set(everywhere)
    else:  # the plan's DE example needs an empty DE set; with one, the rule is the same as for US
        assert de.state in ("resolved", "ambiguous"), de
        assert (de.entity_id is not None) == (len(in_de) == 1)


# --------------------------------------------------------------------------- T05


def test_P1_S05_T05_untrusted_only_values_are_unresolved(world: World) -> None:
    hidden_sql = (
        "SELECT DISTINCT n.entity_type, n.norm_name, n.name FROM ref.entity_name n "
        "WHERE n.source_kind = 'esco_hidden' AND NOT n.trusted AND n.valid_to IS NULL "
        "AND NOT EXISTS (SELECT 1 FROM ref.entity_name t WHERE t.entity_type = n.entity_type "
        "AND t.norm_name = n.norm_name AND t.valid_to IS NULL AND t.trusted) "
        "ORDER BY n.norm_name LIMIT 400"
    )
    with world.ref() as ref:
        rows = ref.execute(hidden_sql).fetchall()
    picked = [r for r in rows if not suspected(r[2], r[0])][:25]
    save_sql("T05_hidden_labels", hidden_sql, [[len(rows), len(picked)]])
    assert len(picked) == 25, f"{len(picked)} untrusted-only esco_hidden labels found"

    wrong = []
    for entity_type, norm, name in picked:
        r = run(world, entity_type, norm, name)
        if (r.state, r.entity_id, r.candidates) != ("unresolved", None, []):
            wrong.append((entity_type, norm, r.state))
    assert not wrong, f"not unresolved: {wrong}"


# --------------------------------------------------------------------------- T11


def test_P1_S05_T11_industry_code_621_resolves_by_code_or_is_ambiguous(world: World) -> None:
    with world.ref() as ref:
        isic5 = entity_of(ref, "isic5", CODE_621)
        found = oracle_set(ref, "industry", CODE_621)
        types = {
            e: [r[0] for r in ref.execute(NAME_TYPES_SQL, [e, "industry", CODE_621]).fetchall()]
            for e in found
        }
    save_sql("T11_oracle", "ORACLE_SET_SQL industry '621'", [[len(found)]])
    assert isic5 in found, f"oracle {found}, ISIC Rev.5 621 entity {isic5}"

    r = run(world, "industry", CODE_621)

    if len(found) == 1:
        assert (r.state, r.entity_id, r.method) == ("resolved", isic5, "tier0.code"), r
        assert types[isic5] == ["code"], f"name types of the matched names: {types[isic5]}"
    else:
        assert r.state == "ambiguous" and r.entity_id is None, r
        assert cand_ids(r) == set(found)


# --------------------------------------------------------------------------- T12

SAMPLE = 2000
DRAWS = 200_000  # random name_ids per round; most ids belong to organizations and locations


def test_P1_S05_T12_resolved_iff_exactly_one_active_entity_has_the_trusted_name(
    world: World, rng: Any
) -> None:
    """Property over 2,000 random trusted names of types other than organization and location.
    The sample is drawn with the run seed (L6): rerun with STD_TEST_SEED=<seed>."""
    print(f"T12 sample seed: STD_TEST_SEED={gen.SEED}")
    pick_sql = (
        "SELECT n.entity_type, n.norm_name, n.name FROM ref.entity_name n "
        "WHERE n.name_id = ANY(%s) AND n.trusted AND n.valid_to IS NULL "
        "AND n.scope_binding_id IS NULL AND n.entity_type NOT IN ('organization', 'location') "
        "ORDER BY n.name_id"
    )
    with world.ref() as ref:
        lo, hi = ref.execute("SELECT min(name_id), max(name_id) FROM ref.entity_name").fetchone()
        sample: dict[tuple[str, str], str] = {}
        while len(sample) < SAMPLE:
            ids = [rng.randint(lo, hi) for _ in range(DRAWS)]
            for t, v, name in ref.execute(pick_sql, [ids]).fetchall():
                sample.setdefault((t, v), name)
        pairs = list(sample.items())[:SAMPLE]
        counts = dict(
            ref.execute(
                ORACLE_COUNTS_SQL, [[p[0][0] for p in pairs], [p[0][1] for p in pairs]]
            ).fetchall()
        )
    by_count: dict[int, int] = {}
    wrong: list[str] = []
    for i, ((entity_type, norm), name) in enumerate(pairs, start=1):
        n = counts.get(i, 0)
        by_count[n] = by_count.get(n, 0) + 1
        r = run(world, entity_type, norm, name)
        flagged = suspected(name, entity_type)
        if n == 1:
            ok = r.state == "resolved" and r.entity_id is not None
        elif flagged:  # #121: a flagged value that tier 0 does not resolve goes to review
            ok = r.state == "needs_review" and r.reason == "suspected_invalid"
        else:
            ok = r.state == ("unresolved" if n == 0 else "ambiguous") and r.entity_id is None
        if not ok:
            wrong.append(f"{entity_type}/{norm!r}: oracle {n}, got {r.state}")
    save_json(
        "t12_sample",
        {"seed": gen.SEED, "names": len(pairs), "by_oracle_count": dict(sorted(by_count.items()))},
    )
    assert not wrong, (
        f"{len(wrong)} of {len(pairs)} differ from the oracle (seed {gen.SEED}):\n"
        + ("\n".join(wrong[:20]))
    )
    assert by_count.get(1, 0) > 0, f"no sampled name has exactly one entity: {by_count}"


# --------------------------------------------------------------------------- suspected values


def test_P1_S05_a_flagged_value_that_matches_nothing_goes_to_review(world: World) -> None:
    """20-phase-1.md P1-S05, "Suspicious values" (#121): over 120 characters or over 12 tokens
    (not for field_of_study and skill) and not resolved by tier 0 -> needs_review with the flag."""
    long_text = "zz p1s05 " + "a" * 130
    many_tokens = " ".join(f"zz{i}" for i in range(13))
    for entity_type, value, state, reason in [
        ("occupation", long_text, "needs_review", "suspected_invalid"),
        ("occupation", many_tokens, "needs_review", "suspected_invalid"),
        ("occupation", " ".join(f"zz{i}" for i in range(12)), "unresolved", None),
        ("skill", many_tokens, "unresolved", None),
        ("field_of_study", long_text, "unresolved", None),
    ]:
        r = run(world, entity_type, value)
        assert (r.state, r.reason, r.entity_id) == (state, reason, None), (entity_type, value, r)
