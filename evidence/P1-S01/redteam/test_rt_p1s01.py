"""Red-team probes of P1-S01 (round 1). Not a contract test. Run by path on the server:
`pytest -q -p no:randomly -n 0 evidence/P1-S01/redteam/test_rt_p1s01.py -s`. Every probe prints
`RT <id> ...` lines; the verdict is read from those lines. Probes assert nothing about the
verdict, so that every probe runs and prints; they only fail on a probe error."""

from __future__ import annotations

import os
import sys
import threading
from pathlib import Path
from typing import Any

import psycopg
import pytest

os.environ["TESTCONTAINERS_RYUK_DISABLED"] = "true"  # as tests/conftest.py (not loaded here)
HERE = Path(__file__).resolve()
sys.path[:0] = [str(HERE.parents[3] / "tests")]

from support.containers import PgServer, WorkDb, refdb, work_db  # noqa: E402, F401

TABLES = (
    "source_binding",
    "column_action",
    "observed_value",
    "raw_variant",
    "raw_cell",
    "value_mapping",
    "candidate_rejection",
    "run",
    "match_policy_version",
    "match_policy",
)
PRIVS = ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE")


def attempt(url: str, text: str, args: list[Any] | None = None) -> str:
    try:
        with psycopg.connect(url, autocommit=True) as conn:
            cur = conn.execute(text, args)  # type: ignore[call-overload]
            return f"OK rowcount={cur.rowcount}"
    except psycopg.Error as exc:
        return f"ERR {type(exc).__name__}: {str(exc).splitlines()[0][:100]}"


def q(url: str, text: str, args: list[Any] | None = None) -> list[tuple[Any, ...]]:
    with psycopg.connect(url, autocommit=True) as conn:
        return conn.execute(text, args).fetchall()  # type: ignore[call-overload]


def event(conn: psycopg.Connection[Any], action: str = "binding.suggest") -> int:
    row = conn.execute(
        "INSERT INTO work.decision_event (actor, actor_type, action, subject_kind, subject_id) "
        "VALUES ('rt', 'system', %s, 'run', 'rt') RETURNING event_id",
        [action],
    ).fetchone()
    if row is None:
        raise RuntimeError("no row")
    return int(row[0])


def binding(conn: psycopg.Connection[Any], table: str = "t") -> int:
    ev = event(conn)
    row = conn.execute(
        "INSERT INTO work.source_db (name, kind, env_prefix) VALUES (%s, 'postgres', %s) "
        "ON CONFLICT (name) DO UPDATE SET name = EXCLUDED.name RETURNING db_id",
        ["rt" + table, "RT" + table.upper()],
    ).fetchone()
    if row is None:
        raise RuntimeError("no row")
    row = conn.execute(
        "INSERT INTO work.source_binding (db_id, schema_name, table_name, column_name, data_type, "
        "status, event_id) VALUES (%s, 'public', %s, 'c', 'text', 'suggested', %s) "
        "RETURNING binding_id",
        [row[0], table, ev],
    ).fetchone()
    if row is None:
        raise RuntimeError("no row")
    return int(row[0])


def value(conn: psycopg.Connection[Any], bid: int, norm: str = "acme") -> int:
    row = conn.execute(
        "INSERT INTO work.observed_value (binding_id, norm_value, context_hash, display_value, "
        "occurrences) VALUES (%s, %s, 'h', 'ACME', 1) RETURNING value_id",
        [bid, norm],
    ).fetchone()
    if row is None:
        raise RuntimeError("no row")
    return int(row[0])


def mapping(conn: psycopg.Connection[Any], vid: int) -> int:
    row = conn.execute(
        "INSERT INTO work.value_mapping (value_id, state, method, ref_fingerprint, event_id) "
        "VALUES (%s, 'needs_review', 'review', 'fp', %s) RETURNING mapping_id",
        [vid, event(conn, "mapping.auto_approve")],
    ).fetchone()
    if row is None:
        raise RuntimeError("no row")
    return int(row[0])


def counts(url: str) -> tuple[int, ...]:
    return tuple(
        q(url, f"SELECT count(*) FROM work.{t}")[0][0]  # noqa: S608 - constant table names, probe code
        for t in ("value_mapping", "observed_value", "source_binding", "match_policy_version")
    )


def test_rt_data03_append_only(request: pytest.FixtureRequest) -> None:
    work: WorkDb = request.getfixturevalue("work_db")
    admin, app = work.admin_url(), work.app_url()
    with psycopg.connect(admin, autocommit=True) as c:
        vid = value(c, binding(c))
        mapping(c, vid)
    stmts = [
        "UPDATE work.value_mapping SET reason = 'x'",
        "UPDATE work.value_mapping SET state = 'invalid', valid_to = now()",
        "DELETE FROM work.value_mapping",
        "DELETE FROM work.value_mapping WHERE false",
        "TRUNCATE work.value_mapping",
        "TRUNCATE work.observed_value CASCADE",
        "TRUNCATE work.source_binding CASCADE",
        "TRUNCATE work.source_db CASCADE",
        "UPDATE work.match_policy_version SET error_target = 0.5",
        "DELETE FROM work.match_policy_version",
        "TRUNCATE work.match_policy_version",
        "TRUNCATE work.match_policy_version CASCADE",
        "TRUNCATE work.decision_event CASCADE",
    ]
    for who, url in (("std_admin", admin), ("std_app", app)):
        for s in stmts:
            before = counts(admin)
            res = attempt(url, s)
            after = counts(admin)
            print(f"RT RT-DATA-03 {who} | {s} | {res} | rows_changed={before != after}")
    # LIMIT probe: a superuser can switch the triggers off for its session.
    with psycopg.connect(admin, autocommit=True) as c:
        c.execute("SET session_replication_role = replica")
        c.execute("DELETE FROM work.value_mapping")
    print(f"RT LIMIT-01 superuser session_replication_role=replica DELETE ok; {counts(admin)}")
    print(
        "RT LIMIT-01 std_app SET session_replication_role:",
        attempt(app, "SET session_replication_role = replica"),
    )


def test_rt_close_semantics(request: pytest.FixtureRequest) -> None:
    work: WorkDb = request.getfixturevalue("work_db")
    admin, app = work.admin_url(), work.app_url()
    with psycopg.connect(admin, autocommit=True) as c:
        bid = binding(c)
        ids = [mapping(c, value(c, bid, f"v{i}")) for i in range(4)]
    cases = [
        "valid_to = '1970-01-01'",
        "valid_to = valid_from - interval '1 day'",
        "valid_to = 'infinity'",
        "valid_to = now()",
    ]
    for mid, cond in zip(ids, cases, strict=True):
        url = app if cond.endswith("now()") and "from" not in cond else admin
        res = attempt(url, f"UPDATE work.value_mapping SET {cond} WHERE mapping_id = %s", [mid])  # noqa: S608 - constant clauses, probe code
        print(f"RT RT-CLOSE {cond} | {res}")
    print(
        "RT RT-CLOSE rows:",
        q(admin, "SELECT mapping_id, valid_from, valid_to FROM work.value_mapping ORDER BY 1"),
    )
    print(
        "RT RT-CLOSE has CHECK valid_to>=valid_from:",
        q(
            admin,
            "SELECT count(*) FROM pg_constraint WHERE conrelid = 'work.value_mapping'::regclass "
            "AND contype = 'c' AND pg_get_constraintdef(oid) ILIKE '%valid_to%'",
        ),
    )


def test_rt_priv_matrix(request: pytest.FixtureRequest) -> None:
    srv: PgServer = request.getfixturevalue("refdb")
    work: WorkDb = request.getfixturevalue("work_db")
    admin = work.admin_url()
    for t in TABLES:
        row = q(
            admin,
            "SELECT "
            + ", ".join(f"has_table_privilege('std_app', 'work.{t}', '{p}')" for p in PRIVS),
        )[0]
        print(f"RT RT-PRIV work.{t}: {dict(zip(PRIVS, row, strict=True))}")
    app = srv.app_url("stdref")
    adm = srv.admin_url("stdref")
    for s in (
        "SELECT count(*) FROM ref.entity_type",
        "SELECT count(*) FROM ref.entity",
        "SELECT count(*) FROM public_api.entity",
        "INSERT INTO public_api.entity SELECT * FROM public_api.entity LIMIT 0",
        "CREATE TABLE public_api.x (a int)",
        "CREATE TABLE ref.x (a int)",
        "SELECT public_api.resolve(1)",
    ):
        print(f"RT RT-PRIV std_app@stdref | {s} | {attempt(app, s)}")
    print(
        "RT RT-PRIV std_app grants on stdref (schema, privilege, count):",
        q(
            adm,
            "SELECT table_schema, privilege_type, count(*) "
            "FROM information_schema.role_table_grants "
            "WHERE grantee = 'std_app' GROUP BY 1, 2 ORDER BY 1, 2",
        ),
    )
    print(
        "RT RT-PRIV std_app EXECUTE on stdref functions of public_api/ref:",
        q(
            adm,
            "SELECT n.nspname, p.proname, p.prosecdef FROM pg_proc p JOIN pg_namespace n "
            "ON n.oid = p.pronamespace WHERE n.nspname IN ('public_api', 'ref') "
            "AND has_function_privilege('std_app', p.oid, 'EXECUTE') ORDER BY 1, 2",
        ),
    )


def test_rt_seed(request: pytest.FixtureRequest) -> None:
    srv: PgServer = request.getfixturevalue("refdb")
    work: WorkDb = request.getfixturevalue("work_db")
    admin = work.admin_url()
    print(
        "RT RT-SEED events:",
        q(
            admin,
            "SELECT min(event_id), max(event_id), count(*), "
            "count(DISTINCT subject_id) FROM work.decision_event",
        ),
    )
    print(
        "RT RT-SEED actions:",
        q(
            admin,
            "SELECT action, actor, actor_type, count(*) FROM work.decision_event GROUP BY 1, 2, 3",
        ),
    )
    print(
        "RT RT-SEED policy:",
        q(
            admin,
            "SELECT count(*), min(error_target), max(error_target), "
            "min(audit_rate), max(audit_rate) FROM work.match_policy",
        ),
    )
    print(
        "RT RT-SEED applies_to_ref events without outbox row:",
        q(
            admin,
            "SELECT count(*) FROM work.decision_event e JOIN work.action_type a "
            "ON a.action = e.action LEFT JOIN work.outbox_state o USING (event_id) "
            "WHERE a.applies_to_ref AND o.event_id IS NULL",
        ),
    )
    print(
        "RT RT-SEED identity next value after seed:",
        q(
            admin,
            "SELECT last_value, is_called FROM pg_sequences s JOIN "
            "LATERAL (SELECT last_value FROM work.decision_event_event_id_seq) l ON true "
            "WHERE s.sequencename = 'decision_event_event_id_seq'",
        ),
    )
    with psycopg.connect(srv.admin_url("stdref"), autocommit=True) as ref:
        types = sorted(r[0] for r in ref.execute("SELECT code FROM ref.entity_type"))
    seeded = sorted(r[0] for r in q(admin, "SELECT entity_type FROM work.match_policy"))
    print(f"RT RT-SEED types equal ref.entity_type: {types == seeded} ({len(types)})")


def test_rt_integrity_gaps(request: pytest.FixtureRequest) -> None:
    work: WorkDb = request.getfixturevalue("work_db")
    admin = work.admin_url()
    with psycopg.connect(admin, autocommit=True) as c:
        b1, b2 = binding(c, "t1"), binding(c, "t2")
        v2 = value(c, b2)
    cases = {
        "raw_variant binding A with value of binding B": (
            "INSERT INTO work.raw_variant VALUES (%s, 'x', 'h', %s, 1)",
            [b1, v2],
        ),
        "raw_cell part_value_ids of nonexistent values": (
            "INSERT INTO work.raw_cell VALUES (%s, 'a;b', 'h', '{999999,888888}', 'ok', 1)",
            [b1],
        ),
        "observed_value occurrences -5": (
            "INSERT INTO work.observed_value (binding_id, norm_value, context_hash, "
            "display_value, occurrences) VALUES (%s, 'neg', 'h', 'n', -5)",
            [b1],
        ),
        "observed_value context_hash not sha256": (
            "INSERT INTO work.observed_value (binding_id, norm_value, context, context_hash, "
            "display_value, occurrences) VALUES (%s, 'ctx', '{\"a\":1}', 'garbage', 'n', 1)",
            [b1],
        ),
        "delimited with empty delimiter": (
            "UPDATE work.source_binding SET value_format = 'delimited', delimiter = '' "
            "WHERE binding_id = %s",
            [b1],
        ),
        "delimited with NULL delimiter": (
            "UPDATE work.source_binding SET value_format = 'delimited' WHERE binding_id = %s",
            [b2],
        ),
        "delimiter on atomic": (
            "UPDATE work.source_binding SET value_format = 'atomic', delimiter = ';' "
            "WHERE binding_id = %s",
            [b2],
        ),
        "confirmed binding with no entity_type": (
            "UPDATE work.source_binding SET status = 'confirmed' WHERE binding_id = %s",
            [b2],
        ),
        "two running runs for one binding": (
            "INSERT INTO work.run (binding_id, status, tiers, ref_fingerprint) "
            "VALUES (%s, 'running', '{0}', 'fp'), (%s, 'running', '{0}', 'fp')",
            [b1, b1],
        ),
        "column_action same id and status column name": (
            "INSERT INTO work.column_action VALUES (%s, true, true, 'same', 'same', "
            "'confirmed', 1)",
            [b1],
        ),
    }
    for name, (text, args) in cases.items():
        print(f"RT RT-GAP {name} | {attempt(admin, text, args)}")


def test_rt_concurrency(request: pytest.FixtureRequest) -> None:
    work: WorkDb = request.getfixturevalue("work_db")
    admin = work.admin_url()
    with psycopg.connect(admin, autocommit=True) as c:
        vid = value(c, binding(c))
        events = [event(c, "mapping.auto_approve") for _ in range(12)]
    results: list[str] = []

    def worker(ev: int) -> None:
        results.append(
            attempt(
                admin,
                "INSERT INTO work.value_mapping (value_id, state, method, ref_fingerprint, "
                "event_id) VALUES (%s, 'needs_review', 'review', 'fp', %s)",
                [vid, ev],
            )
        )

    threads = [threading.Thread(target=worker, args=(e,)) for e in events]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    ok = sum(r.startswith("OK") for r in results)
    cur = q(admin, "SELECT count(*) FROM work.value_mapping WHERE valid_to IS NULL")
    print(f"RT RT-CONC 12 concurrent current inserts: ok={ok} current_rows={cur}")
    print("RT RT-CONC losers:", {r[:60] for r in results if not r.startswith("OK")})


def test_rt_policy_and_hostile(request: pytest.FixtureRequest) -> None:
    work: WorkDb = request.getfixturevalue("work_db")
    admin, app = work.admin_url(), work.app_url()
    with psycopg.connect(admin, autocommit=True) as c:
        other = event(c, "binding.suggest")
    ins = (
        "INSERT INTO work.match_policy_version (entity_type, version, error_target, audit_rate, "
        "enabled_tiers, tier0_paused, event_id) VALUES (%s, %s, %s, 0.05, %s, false, %s)"
    )
    for label, args in {
        "non-policy event, version gap 99": ["skill", 99, 0.01, [0], other],
        "error_target 0.999": ["skill", 100, 0.999, [0], other],
        "enabled_tiers empty": ["skill", 101, 0.01, [], other],
        "enabled_tiers {9,9}": ["skill", 102, 0.01, [9, 9], other],
        "unknown entity_type": ["no_such_type", 1, 0.01, [0], other],
        "version 0": ["skill", 0, 0.01, [0], other],
    }.items():
        print(f"RT RT-RULE-10 std_app | {label} | {attempt(app, ins, args)}")
    print(
        "RT RT-RULE-10 current skill policy:",
        q(
            admin,
            "SELECT version, error_target, "
            "enabled_tiers FROM work.match_policy WHERE entity_type = 'skill'",
        ),
    )
    big = "\"';--\n\u0000x"
    print(
        "RT RT-HOSTILE NUL in identifier:",
        attempt(
            admin,
            "INSERT INTO work.source_db (name, kind, env_prefix) VALUES (%s, 'postgres', 'N')",
            [big],
        ),
    )
    with psycopg.connect(admin, autocommit=True) as c:
        ev = event(c)
        did = c.execute(
            "INSERT INTO work.source_db (name, kind, env_prefix) VALUES "
            "('h', 'postgres', 'H') RETURNING db_id"
        ).fetchone()
        if did is None:
            raise RuntimeError("no row")
        weird = "a\"b';--\n\t‮\U0001f600"
        res = attempt(
            admin,
            "INSERT INTO work.source_binding (db_id, schema_name, table_name, column_name, "
            "data_type, status, event_id) VALUES (%s, %s, %s, %s, 'text', 'suggested', %s)",
            [did[0], weird, weird, weird, ev],
        )
        print(f"RT RT-HOSTILE quote/newline/bidi/emoji identifiers: {res}")
        bid = binding(c, "long")
        import secrets

        for n in (3000, 100_000, 1_000_000):
            noise = secrets.token_hex(n // 2)
            r1 = attempt(
                admin,
                "INSERT INTO work.observed_value (binding_id, norm_value, context_hash, "
                "display_value, occurrences) VALUES (%s, %s, 'h', 'd', 1)",
                [bid, noise],
            )
            vid = value(c, bid, f"short{n}")
            r2 = attempt(
                admin, "INSERT INTO work.raw_variant VALUES (%s, %s, 'h', %s, 1)", [bid, noise, vid]
            )
            r3 = attempt(
                admin,
                "INSERT INTO work.raw_cell VALUES (%s, %s, 'h', '{}', 'unclear', 1)",
                [bid, noise],
            )
            print(f"RT RT-HOSTILE len={n} observed_value={r1} | raw_variant={r2} | raw_cell={r3}")
