"""Unit tests of `standard.models.gpuqueue.send` (30-phase-2.md P2-S02) against a real Postgres
and a real closed port (nothing listens on port 9): the retries and the queue of D28, and what
happens when the same values fail twice."""

from __future__ import annotations

import argparse
import contextlib
from pathlib import Path
from typing import Any

import psycopg
import pytest
from model_server import ModelServer
from support.containers import PgServer, WorkDb

from standard import cli
from standard.bindings.confirm import BindingError
from standard.config import Settings
from standard.models import ModelError
from standard.models.gpuqueue import send


def settings_for(work_db: WorkDb, folder: Path, **keys: Any) -> Settings:
    values: dict[str, Any] = {
        "std_llm_url": "http://127.0.0.1:9",
        "std_llm_model": "m",
        "std_gpu_connect_timeout_s": 1,
        "std_gpu_max_retries": 1,
    }
    with contextlib.chdir(folder):  # no .env here: the owner's file is never read
        return Settings(
            std_admin_url="x://x",
            std_ref_url="x://x",
            std_work_url=work_db.app_url(),
            **{**values, **keys},
        )


def plant(work_db: WorkDb, n: int, status: str = "confirmed") -> tuple[int, list[int]]:
    """A binding with n observed values; returns (binding_id, value IDs)."""
    with psycopg.connect(work_db.admin_url(), autocommit=True) as conn:
        event = conn.execute(
            "INSERT INTO work.decision_event (actor, actor_type, action, subject_kind, subject_id) "
            "VALUES ('u', 'system', 'suggestion.record', 'run', 'u') RETURNING event_id"
        ).fetchone()
        db = conn.execute(
            "INSERT INTO work.source_db (name, kind, env_prefix) VALUES ('u', 'postgres', 'U') "
            "RETURNING db_id"
        ).fetchone()
        assert event and db
        binding = conn.execute(
            "INSERT INTO work.source_binding (db_id, schema_name, table_name, column_name, "
            "data_type, entity_type, status, event_id) "
            "VALUES (%s, 'public', 't', 'c', 'text', 'skill', %s, %s) "
            "RETURNING binding_id",
            [db[0], status, event[0]],
        ).fetchone()
        assert binding
        ids = [
            conn.execute(
                "INSERT INTO work.observed_value (binding_id, norm_value, context_hash, "
                "display_value, occurrences) VALUES (%s, %s, 'h', %s, 1) RETURNING value_id",
                [binding[0], f"v{i}", f"v{i}"],
            ).fetchone()[0]  # type: ignore[index]
            for i in range(n)
        ]
    return int(binding[0]), ids


def rows(work_db: WorkDb, sql: str) -> list[tuple[object, ...]]:
    with psycopg.connect(work_db.admin_url(), autocommit=True) as conn:
        return conn.execute(sql).fetchall()


def test_failed_batch_is_queued_and_a_second_failure_counts_up(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    binding, ids = plant(work_db, 3)
    settings = settings_for(work_db, tmp_path)

    first = send(settings, "llm", binding)
    second = send(settings, "llm", binding)

    assert first.startswith("3 values queued") and second.startswith("3 values queued")
    assert rows(work_db, "SELECT count(*) FROM work.decision_event WHERE action = 'gpu.retry'") == [
        (2,)
    ]  # one retry per batch (max retries 1), two batches
    assert rows(work_db, "SELECT count(*) FROM work.decision_event WHERE action = 'gpu.queue'") == [
        (2,)
    ]
    assert rows(
        work_db, "SELECT value_id, phase, reason, attempts FROM work.work_queue ORDER BY value_id"
    ) == [(v, "tier3", "gpu_unavailable", 2) for v in ids]


def test_binding_without_values_and_role_without_a_call_are_errors(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    settings = settings_for(work_db, tmp_path)

    empty, _ = plant(work_db, 0)

    with pytest.raises(ModelError, match="has no observed values"):
        send(settings, "llm", empty)
    with pytest.raises(ModelError, match="serves the roles"):
        send(settings, "rerank", 999)


@pytest.mark.parametrize("status", ["suggested", "rejected"])
def test_a_binding_that_is_not_confirmed_sends_and_queues_nothing(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path, status: str
) -> None:
    binding, _ = plant(work_db, 2, status)
    server = ModelServer(lambda m, p, b: (200, {"choices": [{"message": {"content": "x"}}]}))
    try:
        for url in (server.url, "http://127.0.0.1:9"):  # an endpoint that answers, and a down one
            settings = settings_for(work_db, tmp_path, std_llm_url=url)
            with pytest.raises(BindingError, match="binding not confirmed"):
                send(settings, "llm", binding)
    finally:
        server.close()

    assert server.requests == []
    assert rows(work_db, "SELECT count(*) FROM work.work_queue") == [(0,)]
    assert rows(work_db, "SELECT count(*) FROM work.decision_event WHERE action LIKE 'gpu.%'") == [
        (0,)
    ]


def test_std_model_send_on_an_unconfirmed_binding_exits_1_with_the_confirm_error(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    binding, _ = plant(work_db, 2, "suggested")
    args = argparse.Namespace(command="send", role="llm", binding=binding)

    code = cli.model_command(settings_for(work_db, tmp_path), args)

    assert code == 1
    assert f"binding not confirmed: binding {binding} is suggested" in capsys.readouterr().err


def test_send_retries_a_507_after_the_backoff_wait_and_records_the_retry(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    binding, _ = plant(work_db, 2)

    def answer(method: str, path: str, body: Any) -> tuple[int, Any]:
        if len(server.requests) == 1:
            return 507, {}
        return 200, {"choices": [{"message": {"content": "x"}}]}

    server = ModelServer(answer)
    try:
        line = send(settings_for(work_db, tmp_path, std_llm_url=server.url), "llm", binding)
    finally:
        server.close()

    first, second = server.requests
    assert line == "2 values sent to the llm endpoint"
    assert 0.45 <= second["at"] - first["at"] < 2.0  # backoff(1) is 0.5 to 1.5 s
    assert rows(work_db, "SELECT payload FROM work.decision_event WHERE action = 'gpu.retry'") == [
        ({"role": "llm", "retry": 1},)
    ]


def test_embeddings_that_do_not_match_the_values_are_an_error_and_not_queued(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    binding, _ = plant(work_db, 3)
    server = ModelServer(lambda m, p, b: (200, {"data": []}))
    try:
        settings = settings_for(work_db, tmp_path, std_embed_url=server.url, std_embed_model="em")
        with pytest.raises(ModelError, match="0 vectors for 3 inputs"):
            send(settings, "embed", binding)
    finally:
        server.close()

    assert rows(work_db, "SELECT count(*) FROM work.work_queue") == [(0,)]
