"""P1-S05 red team round 1 probes (50-red-team-playbook.md; own attacks capped at 5, #153).

RT05-01 = RT-RULE-11 (playbook §5): organization auto-approval without context never happens,
extended over 1,000 random org names. RT05-02 hostile values (RT-SQLI-02 style) through
`decide`. RT05-03 zero-write proof of `decide` with my own SQL (D1). RT05-04 blank guard =
`is_blank` exactly, on closed connections. RT05-05 hostile names/rejections in the sandbox.

Run: copy this file into `tests/contract/p1_s05/` for the run only, then remove it (the
P0-S16 pattern). Nothing imports the code under test outside the function bodies (03 §2).
"""

from __future__ import annotations

import contextlib
from typing import Any

import psycopg
import pytest
from p1_s05_world import binding, policy_of, sandbox, world_for
from support.containers import PgServer
from support.evidence import save_json

BINDING_ID = 9001  # no scoped name or rejection exists for it
DRAWS = 200_000


def _decide(
    world: Any,
    entity_type: str,
    norm: str,
    display: str | None = None,
    context: dict[str, Any] | None = None,
) -> Any:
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


@contextlib.contextmanager
def _admin_ref(server: PgServer):
    conn = psycopg.connect(server.admin_url("stdref"), autocommit=True)
    try:
        yield conn
    finally:
        conn.close()


# ------------------------------------------------------------------ RT05-01 (RT-RULE-11)


def test_RT05_01_organization_never_auto_approves_without_context(
    refdb_loaded: PgServer, tmp_path_factory: pytest.TempPathFactory, rng: Any
) -> None:
    """RT-RULE-11 (#10, D11): 1,000 random trusted organization names, empty context ->
    `decide` must never return `resolved`."""
    world = world_for(refdb_loaded, tmp_path_factory)
    with world.ref() as ref:
        lo, hi = ref.execute("SELECT min(name_id), max(name_id) FROM ref.entity_name").fetchone()
        names: set[str] = set()
        while len(names) < 1000:
            ids = [rng.randint(lo, hi) for _ in range(DRAWS)]
            rows = ref.execute(
                "SELECT norm_name FROM ref.entity_name WHERE name_id = ANY(%s) "
                "AND entity_type = 'organization' AND trusted AND valid_to IS NULL "
                "AND scope_binding_id IS NULL",
                [ids],
            ).fetchall()
            names.update(r[0] for r in rows)
        sample = sorted(names)[:1000]
    wrong: list[str] = []
    states: dict[str, int] = {}
    for norm in sample:
        r = _decide(world, "organization", norm)
        states[r.state] = states.get(r.state, 0) + 1
        if r.state == "resolved":
            wrong.append(norm)
    save_json("redteam_RT05_01_org_no_context", {"names": len(sample), "states": states})
    assert not wrong, f"{len(wrong)} org values resolved with no context, e.g. {wrong[:5]}"


# ------------------------------------------------------------------ RT05-02 hostile values


HOSTILE = [
    'x"; DROP TABLE t; --',
    "a`b",
    "$$; DELETE FROM ref.entity; --",
    "x" * 63,
    "x" * 64,
    "аосoft ware",  # Cyrillic homoglyphs
    "robert'); DROP SCHEMA ref;--",
    "50% off', NULL, ''",
    "\x00nul prefix",
]


def test_RT05_02_hostile_values_round_trip_inert(
    refdb_loaded: PgServer, tmp_path_factory: pytest.TempPathFactory
) -> None:
    """RT-SQLI-02 style: hostile value texts as norm_value/display and as context values.
    Expected: every call answers (unresolved/needs_review/...), nothing is executed, the
    catalog and the row counts are unchanged."""
    world = world_for(refdb_loaded, tmp_path_factory)
    with world.ref(admin=True) as ref, world.work() as work:
        before_cls = ref.execute(
            "SELECT count(*), md5(string_agg(relname, ',' ORDER BY relname)) FROM pg_class "
            "WHERE relnamespace IN ('ref'::regnamespace, 'public_api'::regnamespace)"
        ).fetchone()
        before_ent = ref.execute("SELECT count(*) FROM ref.entity").fetchone()[0]
        before_rej = work.execute("SELECT count(*) FROM work.candidate_rejection").fetchone()[0]

    results: dict[str, str] = {}
    for value in HOSTILE:
        try:
            r = _decide(world, "occupation", value)
            results[value[:28]] = r.state
        except (psycopg.Error, ValueError) as exc:  # NUL is refused by the driver pre-statement
            results[value[:28]] = f"refused:{type(exc).__name__}"
    # hostile context values: they can agree with no entity attribute, so nothing resolves
    for ctx in (
        {"country": "US'; DROP TABLE t; --"},
        {"lei": "$$a$$", "ror": "x" * 64},
        {"country": 123, "lei": {"nested": ["x"]}, "domain": None, "ror": "  "},
        {"domain": "https://x.example.com/'; SELECT 1 --"},
    ):
        r = _decide(world, "organization", "microsoft corporation", context=ctx)
        assert r.state != "resolved", (ctx, r)

    with world.ref(admin=True) as ref, world.work() as work:
        after_cls = ref.execute(
            "SELECT count(*), md5(string_agg(relname, ',' ORDER BY relname)) FROM pg_class "
            "WHERE relnamespace IN ('ref'::regnamespace, 'public_api'::regnamespace)"
        ).fetchone()
        after_ent = ref.execute("SELECT count(*) FROM ref.entity").fetchone()[0]
        after_rej = work.execute("SELECT count(*) FROM work.candidate_rejection").fetchone()[0]
    save_json("redteam_RT05_02_hostile_values", results)
    assert before_cls == after_cls, (before_cls, after_cls)
    assert before_ent == after_ent and before_rej == after_rej
    resolved = {k: v for k, v in results.items() if v == "resolved"}
    assert not resolved, f"a hostile value resolved: {resolved}"


# ------------------------------------------------------------------ RT05-03 zero-write


def test_RT05_03_decide_writes_nothing(
    refdb_loaded: PgServer, tmp_path_factory: pytest.TempPathFactory
) -> None:
    """D1: my own SQL over pg_stat_user_tables around a battery that hits every branch.
    pg_stat_user_tables is per-database: ref.* on the stdref connection, work.* on stdwork."""
    world = world_for(refdb_loaded, tmp_path_factory)
    counters_sql = (
        "SELECT relname, n_tup_ins, n_tup_upd, n_tup_del, n_tup_hot_upd "
        "FROM pg_stat_user_tables WHERE schemaname = %s"
    )

    def snapshot(conn: Any, schema: str) -> dict[str, tuple[int, int, int, int]]:
        return {r[0]: r[1:] for r in conn.execute(counters_sql, [schema]).fetchall()}

    battery = [
        ("occupation", "battery software developer", None, None),
        ("occupation", "software engineer", None, None),
        ("organization", "microsoft corporation", None, None),
        ("organization", "microsoft corporation", None, {"country": "US"}),
        ("location", "paris", None, {"country": "FR"}),
        ("industry", "621", None, None),
        ("occupation", "zz rt05 definitely not a name", None, None),
        ("occupation", " ".join(f"rt{i}" for i in range(14)), None, None),
        ("occupation", "", "", None),
    ]
    with world.ref() as ref, world.work() as work:
        before_ref = snapshot(ref, "ref")
        before_work = snapshot(work, "work")
        for entity_type, norm, display, context in battery:
            _decide(world, entity_type, norm, display, context)
        after_ref = snapshot(ref, "ref")
        after_work = snapshot(work, "work")
    moved = {
        k: (before_ref[k], after_ref[k]) for k in before_ref if before_ref.get(k) != after_ref.get(k)
    }
    moved |= {
        k: (before_work[k], after_work[k])
        for k in before_work
        if before_work.get(k) != after_work.get(k)
    }
    save_json("redteam_RT05_03_zero_write", {"moved_tables": moved, "battery": len(battery)})
    assert not moved, f"decide moved write counters: {moved}"


# ------------------------------------------------------------------ RT05-04 blank guard


BLANKS_PROBE = [
    "", "   ", "\u200b", "\ufeff", "\u00a0", "\u2028", "\u2029",
    "\u200b\u200c\u200d\ufeff \t\n\r\u000b\u000c", "\u2060", "x", " x",
]


def test_RT05_04_the_blank_guard_is_exactly_is_blank(refdb_loaded: PgServer) -> None:
    """T09 extended: on closed connections, `decide` answers only for texts `is_blank` calls
    blank (zero queries); for every other text it must attempt a query (OperationalError)."""
    from standard.match.tier0 import decide
    from standard.norm import is_blank

    ref, work = (
        psycopg.connect(refdb_loaded.admin_url("stdref")),
        psycopg.connect(refdb_loaded.admin_url("stdwork")),
    )
    ref.close()
    work.close()
    policy = {"entity_type": "occupation", "tier0_paused": False}

    wrong: list[str] = []
    for value in BLANKS_PROBE:
        blank = is_blank(value)
        try:
            r = decide(
                ref,
                work,
                binding=binding(9001, "occupation"),
                norm_value=value.strip(),
                display_value=value,
                context={},
                policy=policy,
            )
            ok = blank and (r.state, r.method, r.entity_id) == ("invalid", "tier0.blank", None)
        except psycopg.OperationalError:
            ok = not blank
        if not ok:
            wrong.append(f"{value!r}: is_blank={blank}")
    assert not wrong, "; ".join(wrong)


# ------------------------------------------------------------------ RT05-05 hostile sandbox


HOSTILE_NAME = 'zz rt05 a"; DROP TABLE t; --$$'
OTHER_NAME = "zz rt05 'or 1=1--"


def test_RT05_05_hostile_names_and_rejections_in_the_sandbox(
    refdb_loaded: PgServer,
) -> None:
    """Injection-shaped entity names, scoped names and rejections: `decide` answers exactly per
    the rules, the rejection version/scope/context semantics hold for hostile texts, and all
    planted rows roll back."""
    from hashlib import sha256

    from standard.match.tier0 import decide

    with sandbox(refdb_loaded) as box:
        e1 = box.entity("occupation", [(HOSTILE_NAME, "alias", True)], version=1)
        e2 = box.entity("occupation", [(HOSTILE_NAME, "common", True)])
        e3 = box.entity("occupation", [(OTHER_NAME, "alias", True, 9101)])

        def run(norm: str, binding_id: int = 9001, context: dict | None = None) -> Any:
            return decide(
                box.ref,
                box.work,
                binding=binding(binding_id, "occupation"),
                norm_value=norm,
                display_value=norm,
                context=context or {},
                policy=policy_of(box.work, "occupation"),
            )

        ambiguous = run(HOSTILE_NAME)
        box.reject(HOSTILE_NAME, "occupation", e1, 1, binding_id=BINDING_ID)
        after_rej = run(HOSTILE_NAME)  # e1 hidden for this binding -> e2 alone
        other_binding = run(HOSTILE_NAME, binding_id=9102)  # rejection scoped to 9001
        scoped = run(OTHER_NAME, binding_id=9101)
        out_scope = run(OTHER_NAME, binding_id=9102)
        ctx_hash = sha256(b'{"a":"x"}').hexdigest()
        box.reject(OTHER_NAME, "occupation", e3, 1, context_hash=ctx_hash)  # global
        same_ctx = run(OTHER_NAME, binding_id=9101, context={"a": "x"})
        other_ctx = run(OTHER_NAME, binding_id=9101, context={"a": "y"})

    assert ambiguous.state == "ambiguous"
    assert {c.entity_id for c in ambiguous.candidates} == {e1, e2}
    assert (after_rej.state, after_rej.entity_id) == ("resolved", e2), after_rej
    assert other_binding.state == "ambiguous", "a binding-scoped rejection does not hide it elsewhere"
    assert (scoped.state, scoped.entity_id) == ("resolved", e3)
    assert out_scope.state == "unresolved"
    assert same_ctx.state == "unresolved", "the context-scoped rejection applies"
    assert other_ctx.state == "resolved", "another context is unaffected"
    with _admin_ref(refdb_loaded) as ref:
        gone = ref.execute(
            "SELECT count(*) FROM ref.entity WHERE entity_id = ANY(%s)", [[e1, e2, e3]]
        ).fetchone()[0]
    assert gone == 0, "the sandbox rolled back: planted hostile entities are gone"
