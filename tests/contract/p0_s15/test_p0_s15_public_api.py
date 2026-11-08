"""P0-S15 contract tests T01-T04: the `public_api` views and the `stdref_reader` role (D20b).

All run on the session `stdref` (fixture `refdb`, migrated by `std db migrate`) with a small
generated world (`p0_s15_world`). Reads go through `stdref_reader` (`PgServer.reader_url`); setup
and checks of the catalog go through `std_admin`. Expected values are computed by the test from the
generated rows and from the plan's rules (current rows only, no scoped aliases, merges resolved),
never from the views (L2). `refdb` is requested in the test body, and `standard.*` is imported
there, so a missing piece fails the test and not collection (03 §2).

T02 builds its redirects through the real outbox (`events.record`, `events.apply_pending`) with a
test handler: the merge handler is P3-S05. The plan names no action for it, so the test adds its own
action `test.p0_s15_redirect` to its `stdwork_<rand>`, as P0-S05's tests do.
"""

from __future__ import annotations

import random
import time
from collections import Counter
from typing import Any

import psycopg
import pytest
from contract.p0_s05.p0_s05_handlers import prepare_work_db
from p0_s15_world import (
    PUBLIC_VIEWS,
    VIEW_COLUMNS,
    add_name,
    drop,
    make_world,
    new_entities,
)
from psycopg import errors, sql
from support.containers import PgServer, WorkDb
from support.evidence import save_sql

ACTION_REDIRECT = "test.p0_s15_redirect"
INSERT_ERRORS = (
    errors.InsufficientPrivilege,
    errors.FeatureNotSupported,
    errors.ObjectNotInPrerequisiteState,
)


def _admin(refdb: PgServer) -> psycopg.Connection[Any]:
    return psycopg.connect(refdb.admin_url("stdref"), autocommit=True)


def _reader(refdb: PgServer) -> psycopg.Connection[Any]:
    return psycopg.connect(refdb.reader_url("stdref"), autocommit=True)


def _rows(conn: psycopg.Connection[Any], query: str, *params: Any) -> list[tuple[Any, ...]]:
    return sorted(conn.execute(query, list(params)).fetchall(), key=repr)


def _sorted(rows: list[tuple[Any, ...]]) -> list[tuple[Any, ...]]:
    return sorted(rows, key=repr)


# --------------------------------------------------------------------------- T01


def test_P0_S15_T01_reader_reads_views_and_nothing_else(
    request: pytest.FixtureRequest, rng: random.Random
) -> None:
    refdb: PgServer = request.getfixturevalue("refdb")
    with _admin(refdb) as admin:
        w = make_world(admin, rng)
    a, b = w.entity_ids
    try:
        with _reader(refdb) as reader, _admin(refdb) as admin:
            # Each view is readable, and a world row shows exactly as the plan's definitions say.
            for view in PUBLIC_VIEWS:
                assert reader.execute(
                    sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier("public_api", view))
                ).fetchone()
            ids = w.entity_ids
            assert _rows(
                reader,
                "SELECT entity_id, current_entity_id, entity_type, subtype, status, version "
                "FROM public_api.entity WHERE entity_id = ANY(%s)",
                ids,
            ) == _sorted([(e, e, "skill", f"s{e}", "active", 1) for e in ids])
            assert _rows(
                reader,
                "SELECT entity_id, name, lang, name_type, trusted FROM public_api.entity_name "
                "WHERE entity_id = ANY(%s)",
                ids,
            ) == _sorted([n.row() for n in w.names if n.public]), "scoped or retired name leaked"
            assert _rows(
                reader,
                "SELECT subject_id, relation_type, object_id, match_type "
                "FROM public_api.entity_relation WHERE subject_id = ANY(%s)",
                ids,
            ) == _sorted([(s, t, o, m) for s, t, o, m, cur in w.relations if cur])
            assert _rows(
                reader,
                "SELECT entity_id, authority, external_id, match_type FROM public_api.external_id "
                "WHERE entity_id = ANY(%s)",
                ids,
            ) == _sorted([(e, au, x, m) for e, au, x, m, cur in w.externals if cur])
            assert any(n.scoped for n in w.names) and any(n.retired for n in w.names)

            # The views have exactly the plan's columns, in order.
            for view, cols in VIEW_COLUMNS.items():
                got = [
                    r[0]
                    for r in admin.execute(
                        "SELECT column_name FROM information_schema.columns "
                        "WHERE table_schema = 'public_api' AND table_name = %s "
                        "ORDER BY ordinal_position",
                        [view],
                    )
                ]
                assert got == cols, f"public_api.{view} columns {got}, want {cols}"
            views = [
                r[0]
                for r in admin.execute(
                    "SELECT table_name FROM information_schema.tables "
                    "WHERE table_schema = 'public_api' ORDER BY 1"
                )
            ]
            assert views == sorted(PUBLIC_VIEWS), f"objects in public_api: {views}"

            # Nothing in `ref` is readable, whole schema: SELECT on every table is denied.
            tables = [
                r[0]
                for r in admin.execute(
                    "SELECT tablename FROM pg_tables WHERE schemaname = 'ref' ORDER BY 1"
                )
            ]
            assert "entity" in tables and len(tables) > 10
            for table in tables:
                with pytest.raises(errors.InsufficientPrivilege, match="permission denied"):
                    reader.execute(
                        sql.SQL("SELECT 1 FROM {} LIMIT 1").format(sql.Identifier("ref", table))
                    )
            with pytest.raises(errors.InsufficientPrivilege, match="permission denied"):
                reader.execute("SELECT * FROM ref.entity")

            # No view takes a write: no privilege, and an INSERT fails and adds nothing.
            for view in PUBLIC_VIEWS:
                for priv in ("INSERT", "UPDATE", "DELETE", "TRUNCATE"):
                    ok = admin.execute(
                        "SELECT has_table_privilege('stdref_reader', %s, %s)",
                        [f"public_api.{view}", priv],
                    ).fetchone()
                    assert ok == (False,), f"stdref_reader has {priv} on public_api.{view}"
                with pytest.raises(INSERT_ERRORS):
                    reader.execute(
                        sql.SQL("INSERT INTO {} DEFAULT VALUES").format(
                            sql.Identifier("public_api", view)
                        )
                    )
            assert reader.execute(
                "SELECT count(*) FROM public_api.entity WHERE entity_id = ANY(%s)", [w.entity_ids]
            ).fetchone() == (2,)
        save_sql("T01_reader_world", "rows the reader saw for the generated world", [(a, b)])
    finally:
        with _admin(refdb) as admin:
            drop(admin, w.entity_ids, w.concept_ids)


# --------------------------------------------------------------------------- T02


def _redirect_handler(ref_conn: Any, event_id: int, payload: dict[str, Any]) -> None:
    ref_conn.execute(
        "INSERT INTO ref.entity_redirect (old_entity_id, new_entity_id, event_id) "
        "VALUES (%s, %s, %s)",
        [payload["old"], payload["new"], event_id],
    )
    ref_conn.execute(
        "UPDATE ref.entity SET status = 'merged', version = version + 1 WHERE entity_id = %s",
        [payload["old"]],
    )


def test_P0_S15_T02_merge_chain_resolves_to_the_survivor(
    request: pytest.FixtureRequest, rng: random.Random
) -> None:
    refdb: PgServer = request.getfixturevalue("refdb")
    work_db: WorkDb = request.getfixturevalue("work_db")
    prepare_work_db(refdb, work_db)
    with psycopg.connect(work_db.admin_url(), autocommit=True) as work_admin:
        work_admin.execute(
            "INSERT INTO work.action_type (code, applies_to_ref) VALUES (%s, true)",
            [ACTION_REDIRECT],
        )

    from standard import events

    events.register_handler(ACTION_REDIRECT, _redirect_handler)
    actor = events.Actor(name="p0-s15-t02", type="system")
    with _admin(refdb) as admin:
        a, b, c = new_entities(admin, 3)
        names = [add_name(admin, rng, e) for e in (a, a, b, c, c)]
        names.append(add_name(admin, rng, a, scoped=True))
        names.append(add_name(admin, rng, b, retired=True))
    ids = [a, b, c]
    applied: list[int] = []
    redirect_sql = (
        "SELECT old_entity_id, current_entity_id FROM public_api.redirect "
        "WHERE old_entity_id = ANY(%s)"
    )
    try:
        with (
            psycopg.connect(refdb.app_url("stdref")) as ref,
            psycopg.connect(work_db.app_url()) as work,
            _reader(refdb) as reader,
        ):

            def merge(old: int, new: int) -> None:
                applied.append(
                    events.record(
                        work,
                        actor,
                        ACTION_REDIRECT,
                        "entity",
                        str(old),
                        payload={"old": old, "new": new},
                    )
                )
                work.commit()
                report = events.apply_pending(ref, work)
                assert report.failed_event is None, report.error

            merge(a, b)  # A -> B
            assert _rows(reader, redirect_sql, ids) == [(a, b)]
            merge(b, c)  # B -> C: A now resolves through B to C
            got = _rows(reader, redirect_sql, ids)
            assert got == _sorted([(a, c), (b, c)]), f"public_api.redirect: {got}"

            # The names of A and B are listed under C, and nowhere else.
            want = _sorted([n.row(c) for n in names if n.public])
            names_c = _rows(
                reader,
                "SELECT entity_id, name, lang, name_type, trusted FROM public_api.entity_name "
                "WHERE entity_id = ANY(%s)",
                ids,
            )
            assert names_c == want, f"entity_name: {names_c}"
            assert Counter(r[0] for r in names_c) == {c: len(want)}

            # The entity view keeps the old IDs and points them at the survivor.
            ent = _rows(
                reader,
                "SELECT entity_id, current_entity_id, status, version FROM public_api.entity "
                "WHERE entity_id = ANY(%s)",
                ids,
            )
            assert ent == _sorted([(a, c, "merged", 2), (b, c, "merged", 2), (c, c, "active", 1)])
            direct = [reader.execute("SELECT public_api.resolve(%s)", [e]).fetchone() for e in ids]
            assert direct == [(c,), (c,), (c,)]
        save_sql("T02_redirect_chain", redirect_sql, got)
    finally:
        with _admin(refdb) as admin:
            drop(admin, ids, [])
            admin.execute("DELETE FROM ref.applied_event WHERE event_id = ANY(%s)", [applied])


# --------------------------------------------------------------------------- T03


def test_P0_S15_T03_redirect_cycle_ends_at_the_depth_limit(
    request: pytest.FixtureRequest, rng: random.Random
) -> None:
    refdb: PgServer = request.getfixturevalue("refdb")
    k = rng.randint(2, 5)
    with _admin(refdb) as admin:
        ring = new_entities(admin, k)
        for i, old in enumerate(ring):  # ring[0] -> ring[1] -> ... -> ring[k-1] -> ring[0]
            admin.execute(
                "INSERT INTO ref.entity_redirect (old_entity_id, new_entity_id, event_id) "
                "VALUES (%s, %s, 0)",
                [old, ring[(i + 1) % k]],
            )
    try:
        # The view follows at most 100 redirects (depth < 100): the survivor of ring[i] is the node
        # 100 steps along the ring.
        want = {ring[i]: ring[(i + 100) % k] for i in range(k)}
        with _reader(refdb) as reader:
            reader.execute("SET statement_timeout = '5s'")
            started = time.monotonic()
            try:
                got_redirect = dict(
                    reader.execute(
                        "SELECT old_entity_id, current_entity_id FROM public_api.redirect "
                        "WHERE old_entity_id = ANY(%s)",
                        [ring],
                    ).fetchall()
                )
                got_entity = dict(
                    reader.execute(
                        "SELECT entity_id, current_entity_id FROM public_api.entity "
                        "WHERE entity_id = ANY(%s)",
                        [ring],
                    ).fetchall()
                )
                got_fn = {
                    e: reader.execute("SELECT public_api.resolve(%s)", [e]).fetchone() for e in ring
                }
            except errors.QueryCanceled:
                pytest.fail("a redirect cycle hung the view for 5 s: the depth limit is missing")
            elapsed = time.monotonic() - started
        assert got_redirect == want, f"public_api.redirect on a {k}-cycle: {got_redirect}"
        assert got_entity == want, f"public_api.entity on a {k}-cycle: {got_entity}"
        assert got_fn == {e: (v,) for e, v in want.items()}
        assert elapsed < 5
        save_sql("T03_cycle", f"{k}-cycle resolved at depth 100", sorted(want.items()))
    finally:
        with _admin(refdb) as admin:
            drop(admin, ring, [])


# --------------------------------------------------------------------------- T04


def test_P0_S15_T04_contract_version_is_1_0(request: pytest.FixtureRequest) -> None:
    refdb: PgServer = request.getfixturevalue("refdb")
    with _reader(refdb) as reader:
        rows = reader.execute("SELECT major, minor FROM public_api.contract_version").fetchall()
    assert rows == [(1, 0)], f"public_api.contract_version = {rows}"
    assert all(type(v) is int for v in rows[0])
