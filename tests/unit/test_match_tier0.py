"""Unit tests of standard.match.tier0 (20-phase-1.md P1-S05) against a real Postgres.

The rules the contract tests cannot reach on the loaded data: every branch of the organization and
location rules, the order of the steps, the scope of names and rejections, and the pause. Rows are
planted in rolled-back transactions on a fresh migrated refdb (`contract.p1_s05.p1_s05_world`).
Expected values come from the plan's text, not from the code.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
from typing import Any

from contract.p1_s05.p1_s05_world import Sandbox, binding, policy_of, sandbox
from support.containers import PgServer, write_env

from standard.match.tier0 import context_hash, decide

B1, B2 = 11, 12


def run(
    box: Sandbox,
    entity_type: str,
    norm: str,
    *,
    context: dict[str, Any] | None = None,
    display: str | None = None,
    binding_id: int = B1,
    policy: dict[str, Any] | None = None,
) -> Any:
    return decide(
        box.ref,
        box.work,
        binding=binding(binding_id, entity_type),
        norm_value=norm,
        display_value=norm if display is None else display,
        context=context or {},
        policy=policy or policy_of(box.work, entity_type),
    )


def test_context_hash_is_the_sha256_of_the_canonical_json() -> None:
    text = '{"a":1,"b":"é","c":null}'
    assert context_hash({"c": None, "b": "é", "a": 1}) == hashlib.sha256(text.encode()).hexdigest()
    assert context_hash({}) == hashlib.sha256(b"{}").hexdigest()


def test_unresolved_and_ambiguous_results_carry_the_found_candidates(refdb: PgServer) -> None:
    with sandbox(refdb) as box:
        name = box.unique()
        a = box.entity("skill", [(name, "alias", True), (name + "x", "common", True)])
        b = box.entity("skill", [(name, "common", True)])
        none = run(box, "skill", box.unique())
        two = run(box, "skill", name)
        first_name = box.ref.execute(
            "SELECT min(name_id) FROM ref.entity_name WHERE entity_id = %s AND norm_name = %s",
            [a, name],
        ).fetchone()

    assert (none.state, none.entity_id, none.method, none.candidates, none.reason) == (
        "unresolved",
        None,
        "tier0.none",
        [],
        None,
    )
    assert (two.state, two.entity_id, two.method, two.reason) == (
        "ambiguous",
        None,
        "tier0.none",
        None,
    )
    assert [c.entity_id for c in two.candidates] == sorted([a, b]), "ordered by entity ID"
    assert all(c.reason == "exact_name" for c in two.candidates)
    assert first_name is not None
    assert {c.name_id for c in two.candidates if c.entity_id == a} == {first_name[0]}


def test_a_single_candidate_resolves_by_alias_or_code(refdb: PgServer) -> None:
    with sandbox(refdb) as box:
        alias, code, both = box.unique(), box.unique(), box.unique()
        a = box.entity("industry", [(alias, "common", True)])
        c = box.entity("industry", [(code, "code", True)])
        d = box.entity("industry", [(both, "alias", True), (both, "code", True)])
        ra, rc, rd = (run(box, "industry", n) for n in (alias, code, both))
        row = box.ref.execute(
            "SELECT min(name_id) FROM ref.entity_name WHERE entity_id = %s", [d]
        ).fetchone()
        assert row is not None
        lowest = row[0]

    assert (ra.state, ra.entity_id, ra.method, ra.reason) == ("resolved", a, "tier0.alias", None)
    assert (rc.entity_id, rc.method) == (c, "tier0.code")
    assert (rd.entity_id, rd.method) == (d, "tier0.code")
    assert rd.candidates[0].name_id == lowest, "the lowest matching name ID"
    assert [x.entity_id for x in ra.candidates] == [a]


def test_scoped_names_count_only_in_their_binding(refdb: PgServer) -> None:
    with sandbox(refdb) as box:
        name = box.unique()
        a = box.entity("skill", [(name, "alias", True, B1)])
        in_b1 = run(box, "skill", name, binding_id=B1)
        in_b2 = run(box, "skill", name, binding_id=B2)

    assert (in_b1.state, in_b1.entity_id) == ("resolved", a)
    assert in_b2.state == "unresolved"


def test_rejections_apply_by_value_type_binding_context_and_version(refdb: PgServer) -> None:
    ctx = {"country": "DE"}
    with sandbox(refdb) as box:
        name = box.unique()
        e = box.entity("skill", [(name, "common", True)], version=2)
        box.reject(name, "skill", e, 2, binding_id=B2, context_hash=context_hash(ctx))
        box.reject(name, "language", e, 2)  # another type
        box.reject(name + "x", "skill", e, 2)  # another value
        box.reject(name, "skill", e, 1)  # another version
        box.reject(name, "skill", e + 1, 2)  # another entity
        box.reject(name, "skill", e, 2, binding_id=B2)  # another binding
        box.reject(name, "skill", e, 2, context_hash=context_hash({"country": "FR"}))
        still = run(box, "skill", name, binding_id=B1, context=ctx)
        hit = run(box, "skill", name, binding_id=B2, context=ctx)
        box.reject(name, "skill", e, 2)  # global, any context
        global_hit = run(box, "skill", name, binding_id=B1)

    assert (still.state, still.entity_id) == ("resolved", e)
    assert hit.state == "unresolved"
    assert global_hit.state == "unresolved"


def test_organization_needs_a_context_that_agrees(refdb: PgServer) -> None:
    with sandbox(refdb) as box:
        name = box.unique()
        us = box.entity("organization", [(name, "legal", True)], attributes={"country": "US"})
        de = box.entity("organization", [(name, "legal", True)], attributes={"country": "de"})
        for blank in ({}, {"country": None, "lei": ""}, {"domain": "  ", "ror": None}):
            r = run(box, "organization", name, context=blank)
            assert (r.state, r.entity_id, r.reason) == ("needs_review", None, "org_context_missing")
            assert {c.entity_id for c in r.candidates} == {us, de}
        one = run(box, "organization", name, context={"country": " us "})
        lower = run(box, "organization", name, context={"country": "DE"})
        none = run(box, "organization", name, context={"country": "FR"})
        unknown_key = run(box, "organization", name, context={"city": "Berlin"})

    assert (one.state, one.entity_id, one.method) == ("resolved", us, "tier0.org_rule")
    assert (lower.entity_id, lower.method) == (de, "tier0.org_rule")
    assert (none.state, none.entity_id, none.reason) == (
        "needs_review",
        None,
        "org_context_disagrees",
    )
    assert {c.entity_id for c in none.candidates} == {us, de}
    assert unknown_key.reason == "org_context_missing", "only country, domain, lei, ror count"


def test_organization_lei_ror_and_ambiguity(refdb: PgServer) -> None:
    with sandbox(refdb) as box:
        name = box.unique()
        a = box.entity(
            "organization",
            [(name, "legal", True)],
            attributes={"country": "US", "lei": "LEI-A", "ror": "https://ror.org/a"},
        )
        b = box.entity(
            "organization", [(name, "legal", True)], attributes={"country": "US", "lei": "LEI-B"}
        )
        both = run(box, "organization", name, context={"country": "US"})
        by_lei = run(box, "organization", name, context={"lei": "LEI-B"})
        by_ror = run(box, "organization", name, context={"ror": "https://ror.org/a"})
        any_key = run(box, "organization", name, context={"country": "FR", "lei": "LEI-A"})
        wrong_lei = run(box, "organization", name, context={"lei": "lei-a"})

    assert (both.state, both.entity_id, both.method) == ("ambiguous", None, "tier0.none")
    assert {c.entity_id for c in both.candidates} == {a, b}
    assert (by_lei.entity_id, by_lei.method) == (b, "tier0.org_rule")
    assert by_ror.entity_id == a
    assert any_key.entity_id == a, "one agreeing key is enough"
    assert wrong_lei.reason == "org_context_disagrees", "a LEI compares as written"


def test_organization_domain_is_compared_by_registered_domain(
    refdb: PgServer, tmp_path: Path
) -> None:
    env = write_env(tmp_path, refdb=refdb)
    old = Path.cwd()
    os.chdir(env.parent)  # registered_domain reads STD_DATA_DIR from the .env of the working dir
    try:
        with sandbox(refdb) as box:
            name = box.unique()
            a = box.entity(
                "organization", [(name, "legal", True)], attributes={"domain": "example.co.uk"}
            )
            b = box.entity(
                "organization", [(name, "legal", True)], attributes={"domain": "other.org"}
            )
            hit = run(
                box, "organization", name, context={"domain": "https://www.example.co.uk/careers"}
            )
            miss = run(box, "organization", name, context={"domain": "https://third.com"})
            no_suffix = run(box, "organization", name, context={"domain": "localhost"})
    finally:
        os.chdir(old)

    assert (hit.state, hit.entity_id) == ("resolved", a)
    assert (miss.state, miss.reason) == ("needs_review", "org_context_disagrees")
    assert no_suffix.reason == "org_context_disagrees", b


def test_location_with_one_candidate_needs_no_context(refdb: PgServer) -> None:
    with sandbox(refdb) as box:
        name = box.unique()
        a = box.entity("location", [(name, "common", True)], attributes={"country": "FR"})
        r = run(box, "location", name, context={"country": "US"})

    assert (r.state, r.entity_id, r.method) == ("resolved", a, "tier0.alias")


def test_location_with_several_candidates_is_narrowed_by_country_and_admin1(
    refdb: PgServer,
) -> None:
    with sandbox(refdb) as box:
        name = box.unique()
        attrs = [
            {"country": "FR", "admin1": "11"},
            {"country": "FR", "admin1": "22"},
            {"country": ["US", "CA"], "admin1": "tx"},
            {"admin1": "11"},
        ]
        e = [box.entity("location", [(name, "common", True)], attributes=a) for a in attrs]
        plain = run(box, "location", name)
        fr = run(box, "location", name, context={"country": "FR"})
        fr_lower = run(box, "location", name, context={"country": "fr "})
        fr11 = run(box, "location", name, context={"country": "FR", "admin1": "11"})
        us = run(box, "location", name, context={"country": "us"})
        ca_tx = run(box, "location", name, context={"country": "CA", "admin1": "TX"})
        only_admin = run(box, "location", name, context={"admin1": "11"})
        nowhere = run(box, "location", name, context={"country": "DE"})
        city_only = run(box, "location", name, context={"city": "Paris"})

    ids = lambda r: {c.entity_id for c in r.candidates}  # noqa: E731
    assert (plain.state, ids(plain)) == ("ambiguous", set(e))
    assert (fr.state, fr.entity_id, ids(fr)) == ("ambiguous", None, {e[0], e[1]})
    assert ids(fr_lower) == {e[0], e[1]}
    assert (fr11.state, fr11.entity_id, fr11.method) == ("resolved", e[0], "tier0.loc_rule")
    assert (us.entity_id, us.method) == (e[2], "tier0.loc_rule")
    assert ca_tx.entity_id == e[2]
    assert ids(only_admin) == {e[0], e[3]}
    assert (nowhere.state, ids(nowhere)) == ("ambiguous", set(e)), "no match: all of C"
    assert ids(city_only) == set(e)


def test_pause_turns_only_an_approval_into_a_review(refdb: PgServer) -> None:
    with sandbox(refdb) as box:
        name, other = box.unique(), box.unique()
        a = box.entity("skill", [(name, "common", True)])
        box.entity("skill", [(other, "common", True)])
        box.entity("skill", [(other, "common", True)])
        paused = box.pause("skill")
        approval = run(box, "skill", name, policy=paused)
        ambiguous = run(box, "skill", other, policy=paused)
        unresolved = run(box, "skill", box.unique(), policy=paused)

    assert (approval.state, approval.entity_id, approval.reason) == (
        "needs_review",
        None,
        "tier0_paused",
    )
    assert [c.entity_id for c in approval.candidates] == [a]
    assert ambiguous.state == "ambiguous" and unresolved.state == "unresolved"


def test_a_review_keeps_its_reason_when_the_value_looks_invalid(refdb: PgServer) -> None:
    long_name = "zz " + "a" * 130
    with sandbox(refdb) as box:
        org = box.unique() + " " + "b" * 130
        box.entity("organization", [(org, "legal", True)])
        box.entity("occupation", [(long_name, "common", True)])
        box.entity("occupation", [(long_name, "common", True)])
        kept = run(box, "organization", org)
        ambiguous = run(box, "occupation", long_name)

    assert kept.reason == "org_context_missing", "only unresolved and ambiguous values are flagged"
    assert (ambiguous.state, ambiguous.reason) == ("needs_review", "suspected_invalid")
    assert len(ambiguous.candidates) == 2, "the candidates stay for the reviewer"


def test_blank_values_are_invalid_whatever_the_type(refdb: PgServer) -> None:
    with sandbox(refdb) as box:
        results = [run(box, t, "", display=d) for t in ("skill", "organization") for d in ("", " ")]

    assert [(r.state, r.method, r.reason) for r in results] == [
        ("invalid", "tier0.blank", "blank")
    ] * 4
