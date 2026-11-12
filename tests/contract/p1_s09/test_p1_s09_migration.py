"""P1-S09: the write-history migration (20-phase-1.md P1-S09, "Files ... migration").

The migration adds `work.write_batch`, `work.write_history_key` (ID and status write-back, one
row per mapping key) and `work.write_history` (in-place correction, one row per row and column).
`write_history` is append-only, `write_history_key` allows no delete and only increases of
`rows_updated`, the same pattern as `value_mapping_only_close` (P1-S01 T02). The app user needs
the rights `apply` uses.
"""

from __future__ import annotations

import json

import psycopg
import pytest
from support.containers import WorkDb

COLUMNS = {
    "write_batch": {
        "batch_id": "bigint",
        "binding_id": "bigint",
        "kind": "text",
        "event_id": "bigint",
        "chunk_rows": "integer",
        "chunks_total": "integer",
        "chunks_done": "integer",
        "status": "text",
        "started_at": "timestamp with time zone",
        "finished_at": "timestamp with time zone",
    },
    "write_history_key": {
        "batch_id": "bigint",
        "raw_value": "text",
        "context": "jsonb",
        "old_entity": "jsonb",
        "new_entity": "jsonb",
        "rows_updated": "bigint",
    },
    "write_history": {
        "batch_id": "bigint",
        "row_key": "jsonb",
        "column_name": "text",
        "old_value": "text",
        "new_value": "text",
        "at": "timestamp with time zone",
    },
}


def _batch(conn: psycopg.Connection[tuple[object, ...]], *, kind: str, status: str) -> int:
    """A `write_batch` row with its binding and event (the test's own SQL)."""
    event = conn.execute(
        "INSERT INTO work.decision_event (actor, actor_type, action, subject_kind, subject_id) "
        "VALUES ('p1-s09', 'system', 'writeback.apply', 'writeback', 'x') RETURNING event_id"
    ).fetchone()
    db = conn.execute(
        "INSERT INTO work.source_db (name, kind, env_prefix) VALUES (%s, 'postgres', 'SRC_X_') "
        "ON CONFLICT (name) DO UPDATE SET name = excluded.name RETURNING db_id",
        ["p1s09"],
    ).fetchone()
    assert event is not None and db is not None
    binding = conn.execute(
        "INSERT INTO work.source_binding (db_id, schema_name, table_name, column_name, data_type, "
        "entity_type, value_format, status, event_id) VALUES (%s, 'public', %s, 'v', 'text', "
        "'skill', 'atomic', 'confirmed', %s) RETURNING binding_id",
        [db[0], f"t_{kind}_{status}", event[0]],
    ).fetchone()
    assert binding is not None
    batch = conn.execute(
        "INSERT INTO work.write_batch (binding_id, kind, event_id, chunk_rows, status) "
        "VALUES (%s, %s, %s, 10000, %s) RETURNING batch_id",
        [binding[0], kind, event[0], status],
    ).fetchone()
    assert batch is not None
    batch_id: int = batch[0]
    return batch_id


def test_P1_S09_migration_creates_the_three_tables_with_their_columns(work_db: WorkDb) -> None:
    with psycopg.connect(work_db.admin_url(), autocommit=True) as conn:
        found = {
            table: dict(
                conn.execute(
                    "SELECT column_name, data_type FROM information_schema.columns "
                    "WHERE table_schema = 'work' AND table_name = %s",
                    [table],
                ).fetchall()
            )
            for table in COLUMNS
        }
        batch_defaults = dict(
            conn.execute(
                "SELECT column_name, column_default FROM information_schema.columns "
                "WHERE table_schema = 'work' AND table_name = 'write_batch'"
            ).fetchall()
        )
        app = {
            (t, p): conn.execute(
                "SELECT has_table_privilege('std_app', format('work.%%I', %s::text), %s)", [t, p]
            ).fetchone()
            for t in COLUMNS
            for p in ("SELECT", "INSERT")
        }
        batch_update = conn.execute(
            "SELECT has_table_privilege('std_app', 'work.write_batch', 'UPDATE'), "
            "has_table_privilege('std_app', 'work.write_history_key', 'UPDATE')"
        ).fetchone()
    assert found == COLUMNS, found
    assert "now()" in str(batch_defaults["started_at"]), batch_defaults
    assert str(batch_defaults["chunks_done"]) == "0", batch_defaults
    assert all(v == (True,) for v in app.values()), f"std_app lacks SELECT or INSERT: {app}"
    assert batch_update == (True, True), "std_app may not update write_batch / write_history_key"


@pytest.mark.parametrize(
    ("kind", "status", "ok"),
    [
        ("id_status", "running", True),
        ("in_place", "waiting_vacuum", True),
        ("undo", "undone", True),
        ("clone", "running", False),
        ("id_status", "paused", False),
    ],
)
def test_P1_S09_migration_write_batch_checks_kind_and_status(
    work_db: WorkDb, kind: str, status: str, ok: bool
) -> None:
    with psycopg.connect(work_db.admin_url(), autocommit=True) as conn:
        if ok:
            assert _batch(conn, kind=kind, status=status) > 0
        else:
            with pytest.raises(psycopg.errors.CheckViolation):
                _batch(conn, kind=kind, status=status)


def test_P1_S09_migration_write_history_is_append_only(work_db: WorkDb) -> None:
    with psycopg.connect(work_db.admin_url(), autocommit=True) as conn:
        batch = _batch(conn, kind="in_place", status="running")
        conn.execute(
            "INSERT INTO work.write_history (batch_id, row_key, column_name, old_value, new_value) "
            "VALUES (%s, %s::jsonb, 'v', 'a', 'b')",
            [batch, json.dumps({"id": 1})],
        )
        for statement in (
            "UPDATE work.write_history SET new_value = 'c'",
            "DELETE FROM work.write_history",
        ):
            with pytest.raises(psycopg.Error):
                conn.execute(statement)  # type: ignore[arg-type]
        assert conn.execute("SELECT old_value, new_value FROM work.write_history").fetchall() == [
            ("a", "b")
        ]


def test_P1_S09_migration_write_history_key_allows_only_more_rows_updated(
    work_db: WorkDb,
) -> None:
    with psycopg.connect(work_db.admin_url(), autocommit=True) as conn:
        batch = _batch(conn, kind="id_status", status="running")
        conn.execute(
            "INSERT INTO work.write_history_key (batch_id, raw_value, context, old_entity, "
            "new_entity) VALUES (%s, 'x', '{}'::jsonb, NULL, %s::jsonb)",
            [batch, json.dumps({"entity_id": 7, "status": "resolved"})],
        )

        def rows_updated() -> int:
            row = conn.execute("SELECT rows_updated FROM work.write_history_key").fetchone()
            assert row is not None
            value: int = row[0]
            return value

        assert rows_updated() == 0  # the default
        conn.execute("UPDATE work.write_history_key SET rows_updated = 5")
        assert rows_updated() == 5
        for statement in (
            "UPDATE work.write_history_key SET rows_updated = 3",
            "UPDATE work.write_history_key SET new_entity = '{}'::jsonb",
            "UPDATE work.write_history_key SET raw_value = 'y'",
            "DELETE FROM work.write_history_key",
        ):
            with pytest.raises(psycopg.Error):
                conn.execute(statement)  # type: ignore[arg-type]
        assert rows_updated() == 5
