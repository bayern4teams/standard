"""P1-S05 contract tests T06-T10 and the rules the plan states that the full data cannot show
(20-phase-1.md P1-S05).

T06-T08, T10 and the extra tests plant their rows with the test's own SQL in rolled-back
transactions on the locked `refdb_loaded` (`p1_s05_world.sandbox`), so the cached volume never
changes. T09 needs no database: it hands `decide` closed connections.

T09 deviation, reported to the lead: the plan counts queries with `pg_stat_statements` in the test
container, but the `refdb` image does not preload it (no `shared_preload_libraries` in
`tests/support/containers.py` or `docker/refdb`), and enabling it would change a locked file.
Closed connections prove the same thing more strictly: any query on one raises
`psycopg.OperationalError`, so a result means zero queries. A control with a non-blank value on the
same closed connections shows that the instrument does catch a query.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

import psycopg
import pytest
from p1_s05_world import Sandbox, binding, policy_of, sandbox
from support.containers import PgServer

B1, B2 = 7101, 7102  # binding IDs; stdwork has no row for them (no FK on the scope columns)


def run(
    box: Sandbox,
    entity_type: str,
    norm: str,
    *,
    binding_id: int = B1,
    display: str | None = None,
    context: dict[str, Any] | None = None,
    policy: dict[str, Any] | None = None,
) -> Any:
    from standard.match.tier0 import decide

    return decide(
        box.ref,
        box.work,
        binding=binding(binding_id, entity_type),
        norm_value=norm,
        display_value=display if display is not None else norm,
        context=context or {},
        policy=policy or policy_of(box.work, entity_type),
    )


def ids(result: Any) -> set[int]:
    return {c.entity_id for c in result.candidates}


# --------------------------------------------------------------------------- T06


def test_P1_S05_T06_a_scoped_alias_resolves_only_in_its_binding(refdb_loaded: PgServer) -> None:
    with sandbox(refdb_loaded) as box:
        scoped_name, global_name = box.unique(), box.unique()
        e = box.entity(
            "occupation", [(scoped_name, "alias", True, B1), (global_name, "alias", True)]
        )

        r1 = run(box, "occupation", scoped_name, binding_id=B1)
        r2 = run(box, "occupation", scoped_name, binding_id=B2)
        control = run(box, "occupation", global_name, binding_id=B2)

    assert (r1.state, r1.entity_id, r1.method) == ("resolved", e, "tier0.alias"), r1
    assert (r2.state, r2.entity_id, r2.candidates) == ("unresolved", None, []), r2
    assert (control.state, control.entity_id) == ("resolved", e), (
        "a global name resolves everywhere"
    )


# --------------------------------------------------------------------------- T07


def test_P1_S05_T07_a_rejection_hides_the_entity_until_its_version_changes(
    refdb_loaded: PgServer,
) -> None:
    with sandbox(refdb_loaded) as box:
        name = box.unique()
        e = box.entity("occupation", [(name, "common", True)], version=3)
        box.reject(name, "occupation", e, 3, binding_id=B1)

        in_b1 = run(box, "occupation", name, binding_id=B1)
        in_b2 = run(box, "occupation", name, binding_id=B2)
        box.ref.execute("UPDATE ref.entity SET version = 4 WHERE entity_id = %s", [e])
        after_change = run(box, "occupation", name, binding_id=B1)

    # The only candidate is rejected, so the oracle (C minus the rejected entities) is empty.
    assert (in_b1.state, in_b1.entity_id, in_b1.candidates) == ("unresolved", None, []), in_b1
    assert (in_b2.state, in_b2.entity_id) == ("resolved", e), "the rejection is scoped to B1"
    assert (after_change.state, after_change.entity_id) == ("resolved", e), (
        "a rejection of version 3 does not apply to version 4"
    )


def test_P1_S05_a_rejection_of_one_of_two_entities_leaves_the_other(refdb_loaded: PgServer) -> None:
    with sandbox(refdb_loaded) as box:
        name = box.unique()
        e1 = box.entity("occupation", [(name, "common", True)])
        e2 = box.entity("occupation", [(name, "common", True)])
        both = run(box, "occupation", name)
        box.reject(name, "occupation", e1, 1)  # global: no binding, no context
        rest = run(box, "occupation", name, binding_id=B2)

    assert both.state == "ambiguous" and ids(both) == {e1, e2}, both
    assert (rest.state, rest.entity_id) == ("resolved", e2), rest


def test_P1_S05_a_rejection_with_a_context_applies_only_to_that_context(
    refdb_loaded: PgServer,
) -> None:
    def digest(ctx: dict[str, Any]) -> str:  # 20-phase-1.md P1-S04: context_hash
        text = json.dumps(ctx, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        return hashlib.sha256(text.encode()).hexdigest()

    de, fr = {"country": "DE"}, {"country": "FR"}
    with sandbox(refdb_loaded) as box:
        name = box.unique()
        e = box.entity("occupation", [(name, "common", True)])
        box.reject(name, "occupation", e, 1, context_hash=digest(de))

        same = run(box, "occupation", name, context=de)
        other = run(box, "occupation", name, context=fr)
        none = run(box, "occupation", name, context={})

    assert same.state == "unresolved", same
    assert other.state == "resolved" and none.state == "resolved"


# --------------------------------------------------------------------------- T08


def test_P1_S05_T08_a_name_of_a_merged_entity_resolves_to_the_survivor(
    refdb_loaded: PgServer,
) -> None:
    with sandbox(refdb_loaded) as box:
        name = box.unique()
        a = box.entity("occupation", [(name, "common", True)])
        b = box.entity("occupation")
        c = box.entity("occupation")
        before = run(box, "occupation", name)
        box.merge(a, b)
        merged = run(box, "occupation", name)
        box.merge(b, c)  # a chain: a -> b -> c
        chained = run(box, "occupation", name)

    assert (before.state, before.entity_id) == ("resolved", a), before
    assert (merged.state, merged.entity_id) == ("resolved", b), merged
    assert (chained.state, chained.entity_id) == ("resolved", c), chained


def test_P1_S05_a_survivor_that_is_not_active_is_dropped(refdb_loaded: PgServer) -> None:
    with sandbox(refdb_loaded) as box:
        merged_name, proposed_name = box.unique(), box.unique()
        a = box.entity("occupation", [(merged_name, "common", True)], status="merged")
        b = box.entity("occupation", status="deprecated")
        box.merge(a, b)
        box.entity("occupation", [(proposed_name, "common", True)], status="proposed")
        into_deprecated = run(box, "occupation", merged_name)
        proposed = run(box, "occupation", proposed_name)

    assert (into_deprecated.state, into_deprecated.candidates) == ("unresolved", []), (
        into_deprecated
    )
    assert (proposed.state, proposed.candidates) == ("unresolved", []), proposed


def test_P1_S05_only_trusted_current_names_count(refdb_loaded: PgServer) -> None:
    with sandbox(refdb_loaded) as box:
        name = box.unique()
        e = box.entity("occupation", [(name, "alias", False)])
        untrusted = run(box, "occupation", name)
        box.ref.execute("UPDATE ref.entity_name SET trusted = true WHERE entity_id = %s", [e])
        trusted = run(box, "occupation", name)
        box.ref.execute(
            "UPDATE ref.entity_name SET valid_from = now() - interval '2 days', "
            "valid_to = now() - interval '1 day' WHERE entity_id = %s",
            [e],
        )
        retired = run(box, "occupation", name)
        wrong_type = run(box, "skill", name)

    assert untrusted.state == "unresolved" and retired.state == "unresolved"
    assert (trusted.state, trusted.entity_id) == ("resolved", e)
    assert wrong_type.state == "unresolved", "a name of another entity type is not a candidate"


# --------------------------------------------------------------------------- T09

BLANKS = ["", "   ", "​", "​ \t‌‍﻿\n"]


def test_P1_S05_T09_blank_values_are_invalid_without_a_query(refdb_loaded: PgServer) -> None:
    from standard.match.tier0 import decide

    url = refdb_loaded.admin_url("stdref")
    ref, work = psycopg.connect(url), psycopg.connect(refdb_loaded.admin_url("stdwork"))
    ref.close()
    work.close()
    policy = {"entity_type": "occupation", "tier0_paused": False}

    def call(display: str) -> Any:
        return decide(
            ref,
            work,
            binding=binding(B1, "occupation"),
            norm_value=display.strip(),
            display_value=display,
            context={},
            policy=policy,
        )

    for value in BLANKS:
        r = call(value)
        assert (r.state, r.entity_id, r.method, r.candidates) == (
            "invalid",
            None,
            "tier0.blank",
            [],
        ), (value, r)
    # The control: the closed connections do refuse a query, so the results above made none.
    with pytest.raises(psycopg.OperationalError):
        call("software developer")


# --------------------------------------------------------------------------- T10


def test_P1_S05_T10_a_paused_type_sends_a_would_be_approval_to_review(
    refdb_loaded: PgServer,
) -> None:
    with sandbox(refdb_loaded) as box:
        name = box.unique()
        e = box.entity("occupation", [(name, "common", True)])
        live = run(box, "occupation", name)
        paused_policy = box.pause("occupation")
        paused = run(box, "occupation", name, policy=paused_policy)
        unmatched = run(box, "occupation", box.unique(), policy=paused_policy)

    assert paused_policy["tier0_paused"] is True and paused_policy["version"] >= 2
    assert (live.state, live.entity_id) == ("resolved", e)
    assert (paused.state, paused.reason, paused.entity_id) == ("needs_review", "tier0_paused", None)
    assert ids(paused) == {e}, "the candidate is stored"
    assert unmatched.state == "unresolved", "a pause does not turn a non-approval into a review"


def test_P1_S05_a_pause_also_holds_back_a_rule_approval(refdb_loaded: PgServer) -> None:
    with sandbox(refdb_loaded) as box:
        name = box.unique()
        org = box.entity("organization", [(name, "legal", True)], attributes={"country": "US"})
        ctx = {"country": "US"}
        live = run(box, "organization", name, context=ctx)
        paused = run(box, "organization", name, context=ctx, policy=box.pause("organization"))

    assert (live.state, live.entity_id, live.method) == ("resolved", org, "tier0.org_rule")
    assert (paused.state, paused.reason) == ("needs_review", "tier0_paused")
    assert ids(paused) == {org}


# --------------------------------------------------------------------------- suspected values


def test_P1_S05_a_flagged_value_that_tier_zero_resolves_exactly_stays_resolved(
    refdb_loaded: PgServer,
) -> None:
    with sandbox(refdb_loaded) as box:
        long_name = box.unique() + " " + "a" * 130
        e = box.entity("occupation", [(long_name, "alias", True)])
        r = run(box, "occupation", long_name)

    assert (r.state, r.entity_id) == ("resolved", e), "an exact trusted name is not invalid (#121)"
