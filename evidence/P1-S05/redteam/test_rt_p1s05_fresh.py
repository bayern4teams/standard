"""P1-S05 red team round 1 — fresh-refdb variant of the five probes (runs today).

The cached `refdb_loaded` volume std-test-refdb-357229ba is corrupted (red team's own
concurrency incident, see REDTEAM.md OWNER rows), so the five probes run against the fresh
migrated `refdb` fixture with sandbox-planted data. This loses only the parts that need the
loaded world (1,000 org names are planted instead of sampled; the battery resolves planted
entities). The world-based file `test_rt_p1s05.py` re-runs unchanged once the volume is
rebuilt. Run: copy into tests/contract/p1_s05/ for the run only, then remove.
"""

from __future__ import annotations

import contextlib
import random
from typing import Any

import psycopg
import pytest
from p1_s05_world import binding, policy_of, sandbox
from support.containers import PgServer
from support.evidence import save_json

B1, B2 = 9101, 9102
HOSTILE = [
    'x"; DROP TABLE t; --',
    "a`b",
    "$$; DELETE FROM ref.entity; --",
    "x" * 63,
    "x" * 64,
    "аосoft ware",
    "robert'); DROP SCHEMA ref;--",
    "50% off', NULL, ''",
    "\x00nul prefix",
]
BLANKS_PROBE = [
    "", "   ", "\u200b", "\ufeff", "\u00a0", "\u2028", "\u2029",
    "\u200b\u200c\u200d\ufeff \t\n\r\u000b\u000c", "\u2060", "x", " x",
]
HOSTILE_NAME = 'zz rt05 a"; DROP TABLE t; --$$'
OTHER_NAME = "zz rt05 'or 1=1--"


def _make_run(box: Any):
    from standard.match.tier0 import decide

    def run(
        entity_type: str,
        norm: str,
        *,
        binding_id: int = B1,
        display: str | None = None,
        context: dict[str, Any] | None = None,
        policy: dict[str, Any] | None = None,
    ) -> Any:
        return decide(
            box.ref,
            box.work,
            binding=binding(binding_id, entity_type),
            norm_value=norm,
            display_value=display if display is not None else norm,
            context=context or {},
            policy=policy or policy_of(box.work, entity_type),
        )

    return run


@contextlib.contextmanager
def _admin_ref(server: PgServer):
    conn = psycopg.connect(server.admin_url("stdref"), autocommit=True)
    try:
        yield conn
    finally:
        conn.close()


# ------------------------------------------------------------------ RT05-01 (RT-RULE-11)


def test_RT05_01_org_never_auto_approves_without_context(refdb: PgServer) -> None:
    """RT-RULE-11 (planted variant): 1,000 organization names (900 singletons, 100 shared
    pairs, random country attributes), empty context -> never `resolved`."""
    run = None
    with sandbox(refdb) as box:
        run = _make_run(box)
        rnd = random.Random(20261207)
        countries = ["US", "DE", "FR", "GB", "JP", "BR", "CA", "IN"]
        for i in range(900):
            box.entity(
                "organization",
                [(box.unique(f"rt01 single {i}"), "legal", True)],
                attributes={"country": rnd.choice(countries)},
            )
        for i in range(100):
            shared = box.unique(f"rt01 shared {i}")
            for c in rnd.sample(countries, 2):
                box.entity(
                    "organization", [(shared, "legal", True)], attributes={"country": c}
                )
        names = box.ref.execute(
            "SELECT DISTINCT norm_name FROM ref.entity_name WHERE entity_type = 'organization'"
        ).fetchall()
        states: dict[str, int] = {}
        wrong: list[str] = []
        for (norm,) in names:
            r = run("organization", norm)
            states[r.state] = states.get(r.state, 0) + 1
            if r.state == "resolved":
                wrong.append(norm)
    save_json(
        "redteam_RT05_01_org_no_context_planted",
        {"names": len(names), "states": states},
    )
    assert len(names) == 1000, len(names)
    assert not wrong, f"org values resolved with no context: {wrong[:5]}"


# ------------------------------------------------------------------ RT05-02 hostile values


def test_RT05_02_hostile_values_inert(refdb: PgServer) -> None:
    """Hostile value texts as norm_value/display and as context values: every call answers,
    nothing executes, the catalog and row counts are unchanged."""
    with _admin_ref(refdb) as ref, psycopg.connect(
        refdb.app_url("stdwork"), autocommit=True
    ) as work:
        before_cls = ref.execute(
            "SELECT count(*), md5(string_agg(relname, ',' ORDER BY relname)) FROM pg_class "
            "WHERE relnamespace IN ('ref'::regnamespace, 'public_api'::regnamespace)"
        ).fetchone()
        before_ent = ref.execute("SELECT count(*) FROM ref.entity").fetchone()[0]
        before_rej = work.execute("SELECT count(*) FROM work.candidate_rejection").fetchone()[0]

    from standard.match.tier0 import decide

    results: dict[str, str] = {}
    with _admin_ref(refdb) as ref:
        with psycopg.connect(refdb.app_url("stdwork"), autocommit=True) as work:
            for value in HOSTILE:
                try:
                    r = decide(
                        ref, work,
                        binding=binding(B1, "occupation"),
                        norm_value=value, display_value=value,
                        context={}, policy=policy_of(work, "occupation"),
                    )
                    results[value[:28]] = r.state
                except (psycopg.Error, ValueError) as exc:
                    results[value[:28]] = f"refused:{type(exc).__name__}"
            for ctx in (
                {"country": "US'; DROP TABLE t; --"},
                {"lei": "$$a$$", "ror": "x" * 64},
                {"country": 123, "lei": {"nested": ["x"]}, "domain": None, "ror": "  "},
                {"domain": "https://x.example.com/'; SELECT 1 --"},
            ):
                r = decide(
                    ref, work,
                    binding=binding(B1, "organization"),
                    norm_value="zz rt02 microsoft", display_value="zz rt02 Microsoft",
                    context=ctx, policy=policy_of(work, "organization"),
                )
                assert r.state != "resolved", (ctx, r)

    with _admin_ref(refdb) as ref, psycopg.connect(
        refdb.app_url("stdwork"), autocommit=True
    ) as work:
        after_cls = ref.execute(
            "SELECT count(*), md5(string_agg(relname, ',' ORDER BY relname)) FROM pg_class "
            "WHERE relnamespace IN ('ref'::regnamespace, 'public_api'::regnamespace)"
        ).fetchone()
        after_ent = ref.execute("SELECT count(*) FROM ref.entity").fetchone()[0]
        after_rej = work.execute("SELECT count(*) FROM work.candidate_rejection").fetchone()[0]
    save_json("redteam_RT05_02_hostile_values", results)
    assert before_cls == after_cls, (before_cls, after_cls)
    assert before_ent == after_ent and before_rej == after_rej
    assert not any(v == "resolved" for v in results.values()), results


# ------------------------------------------------------------------ RT05-03 zero-write


def test_RT05_03_decide_writes_nothing(refdb: PgServer) -> None:
    """A battery hitting every branch (planted) around pg_stat_user_tables snapshots."""
    counters_sql = (
        "SELECT relname, n_tup_ins, n_tup_upd, n_tup_del, n_tup_hot_upd "
        "FROM pg_stat_user_tables WHERE schemaname = %s"
    )

    def snapshot(conn: Any, schema: str) -> dict[str, tuple[int, int, int, int]]:
        return {r[0]: r[1:] for r in conn.execute(counters_sql, [schema]).fetchall()}

    with sandbox(refdb) as box:
        run = _make_run(box)
        alias, code, pair, orgname, city, scoped, paused = (box.unique() for _ in range(7))
        a = box.entity("occupation", [(alias, "alias", True)])
        c = box.entity("industry", [(code, "code", True)])
        box.entity("occupation", [(pair, "common", True)])
        box.entity("occupation", [(pair, "common", True)])
        o_us = box.entity("organization", [(orgname, "legal", True)], attributes={"country": "US"})
        box.entity("organization", [(orgname, "legal", True)], attributes={"country": "DE"})
        p_fr = box.entity("location", [(city, "common", True)], attributes={"country": "FR"})
        box.entity("location", [(city, "common", True)], attributes={"country": "US"})
        s = box.entity("skill", [(scoped, "alias", True, B2)])
        sk = box.entity("skill", [(paused, "common", True)])
        live_skill = policy_of(box.work, "skill")  # BEFORE the pause
        paused_policy = box.pause("skill")

        # snapshot AFTER the plants and the pause (their counters are already in)
        before_ref = snapshot(box.ref, "ref")
        before_work = snapshot(box.work, "work")
        checks = [
            (run("occupation", alias), ("resolved", a)),
            (run("industry", code), ("resolved", c, "tier0.code")),
            (run("occupation", pair), ("ambiguous", None)),
            (run("organization", orgname), ("needs_review", "org_context_missing")),
            (
                run("organization", orgname, context={"country": "US"}),
                ("resolved", o_us, "tier0.org_rule"),
            ),
            (run("location", city, context={"country": "FR"}), ("resolved", p_fr)),
            (run("skill", scoped, binding_id=B2, policy=live_skill), ("resolved", s)),
            (run("skill", scoped, binding_id=B1, policy=live_skill), ("unresolved", None)),
            (
                run("skill", paused, policy=paused_policy),
                ("needs_review", "tier0_paused"),
            ),
            (
                run("occupation", " ".join(f"rt{i}" for i in range(14))),
                ("needs_review", "suspected_invalid"),
            ),
            (run("occupation", "", display=""), ("invalid", "tier0.blank")),
        ]
        after_ref = snapshot(box.ref, "ref")
        after_work = snapshot(box.work, "work")

    bad = [
        (r.state, getattr(r, "entity_id", None), r.reason)
        for r, exp in checks
        if r.state != exp[0]
    ]
    moved = {
        k: (before_ref[k], after_ref[k])
        for k in before_ref
        if before_ref.get(k) != after_ref.get(k)
    }
    moved |= {
        k: (before_work[k], after_work[k])
        for k in before_work
        if before_work.get(k) != after_work.get(k)
    }
    save_json(
        "redteam_RT05_03_zero_write",
        {"moved_tables": moved, "wrong_states": bad, "battery": len(checks)},
    )
    assert not bad, f"battery states wrong: {bad}"
    assert not moved, f"decide moved write counters: {moved}"


# ------------------------------------------------------------------ RT05-04 blank guard


def test_RT05_04_blank_guard_is_exactly_is_blank(refdb: PgServer) -> None:
    """Closed connections: a decision only for texts `is_blank` calls blank (zero queries);
    every other text must attempt a query (OperationalError)."""
    from standard.match.tier0 import decide
    from standard.norm import is_blank

    ref, work = (
        psycopg.connect(refdb.admin_url("stdref")),
        psycopg.connect(refdb.admin_url("stdwork")),
    )
    ref.close()
    work.close()
    policy = {"entity_type": "occupation", "tier0_paused": False}

    wrong: list[str] = []
    for value in BLANKS_PROBE:
        blank = is_blank(value)
        try:
            r = decide(
                ref, work,
                binding=binding(B1, "occupation"),
                norm_value=value.strip(), display_value=value,
                context={}, policy=policy,
            )
            ok = blank and (r.state, r.method, r.entity_id) == ("invalid", "tier0.blank", None)
        except psycopg.OperationalError:
            ok = not blank
        if not ok:
            wrong.append(f"{value!r}: is_blank={blank}")
    assert not wrong, "; ".join(wrong)


# ------------------------------------------------------------------ RT05-05 hostile sandbox


def test_RT05_05_hostile_names_and_rejections(refdb: PgServer) -> None:
    """Injection-shaped names, scoped names, version- and context-scoped rejections; the
    sandbox rolls every planted row back."""
    from hashlib import sha256

    with sandbox(refdb) as box:
        run = _make_run(box)
        e1 = box.entity("occupation", [(HOSTILE_NAME, "alias", True)], version=1)
        e2 = box.entity("occupation", [(HOSTILE_NAME, "common", True)])
        e3 = box.entity("occupation", [(OTHER_NAME, "alias", True, B1)])

        ambiguous = run("occupation", HOSTILE_NAME)
        box.reject(HOSTILE_NAME, "occupation", e1, 1, binding_id=B1)
        after_rej = run("occupation", HOSTILE_NAME)
        other_binding = run("occupation", HOSTILE_NAME, binding_id=B2)
        scoped = run("occupation", OTHER_NAME, binding_id=B1)
        ctx_hash = sha256(b'{"a":"x"}').hexdigest()
        box.reject(OTHER_NAME, "occupation", e3, 1, context_hash=ctx_hash)
        same_ctx = run("occupation", OTHER_NAME, binding_id=B1, context={"a": "x"})
        other_ctx = run("occupation", OTHER_NAME, binding_id=B1, context={"a": "y"})
        # e3 is scoped to B1; a context-scoped global rejection now also hides it:
        other_ctx_id = other_ctx.entity_id

    assert ambiguous.state == "ambiguous"
    assert {c.entity_id for c in ambiguous.candidates} == {e1, e2}
    assert (after_rej.state, after_rej.entity_id) == ("resolved", e2), after_rej
    assert other_binding.state == "ambiguous", "the rejection is scoped to B1"
    assert (scoped.state, scoped.entity_id) == ("resolved", e3)
    assert same_ctx.state == "unresolved", "the context-scoped rejection applies"
    assert (other_ctx.state, other_ctx_id) == ("resolved", e3)
    with _admin_ref(refdb) as ref:
        gone = ref.execute(
            "SELECT count(*) FROM ref.entity WHERE entity_id = ANY(%s)", [[e1, e2, e3]]
        ).fetchone()[0]
    assert gone == 0, "the sandbox rolled back: planted hostile entities are gone"
