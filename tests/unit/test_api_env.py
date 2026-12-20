"""P3-S13 (5): the .env editor over the web — masked values, a fingerprint-only event.

Contract under test:
  - GET shows every key of `.env.example`: set-or-not, the file mode, values MASKED; URL
    values follow startup.py's no-password rule (host:port/db, never `user:pass@`);
  - POST edits ONE key, rewrites the file preserving order and comments, the mode stays 600,
    and records `env.set` whose payload holds ONLY the key + the SHA-256 of the new value;
  - the real secret strings appear NOWHERE in responses, events, or logs.

Real seams: the world's real .env file (the fixture writes it, mode 600), the real
decision_event table, the real ASGI stack. No mocks.
"""

from __future__ import annotations

import hashlib
import os
import re
import stat
from collections.abc import Iterator
from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.rows import dict_row

from standard.api.app import create_app

WEB_TOKEN = "p3s13-env-test-token"  # noqa: S105 -- fake installation token, not a secret
SECRET = "sup3r-scan-secret-9f2"  # noqa: S105 -- a fake test secret, not a credential
URL_WITH_PASSWORD = (
    "postgresql://std_admin:hunter2-pw@127.0.0.1:5433/postgres"  # noqa: S105 -- fake test URL
)


@pytest.fixture()
def env_file(tmp_path: Path) -> Iterator[Path]:
    """A real .env: the shipped example plus one set secret, mode 600, cwd = its folder."""
    example = Path(__file__).resolve().parents[2] / ".env.example"
    text = (
        example.read_text(encoding="utf-8")
        .replace("STD_REF_READER_PASSWORD= ", f"STD_REF_READER_PASSWORD={SECRET} ", 1)
        .replace(
            "STD_ADMIN_URL=postgresql://std_admin:@127.0.0.1:5433/postgres",
            "STD_ADMIN_URL=",
            1,
        )
    )
    assert SECRET in text
    env = tmp_path / ".env"
    env.write_text(text, encoding="utf-8")
    env.chmod(0o600)
    saved = dict(os.environ)
    saved_cwd = os.getcwd()
    try:
        os.chdir(tmp_path)
        yield env
    finally:
        os.chdir(saved_cwd)
        os.environ.clear()
        os.environ.update(saved)


@pytest.fixture()
def client() -> Iterator[TestClient]:
    # /api/env does not read the databases; a minimal Settings needs the URL keys to parse,
    # so point them at an inert local port (the event leg is exercised on a real DB in
    # test_env_set_records_a_fingerprint_event_only, which uses the world fixture).
    urls = {
        "STD_ADMIN_URL": "postgresql://std_admin@127.0.0.1:1/postgres",
        "STD_REF_URL": "postgresql://std_app@127.0.0.1:1/stdref",
        "STD_WORK_URL": "postgresql://std_app@127.0.0.1:1/stdwork",
    }
    saved = dict(os.environ)
    try:
        os.environ.update(urls)
        yield TestClient(
            create_app(token=WEB_TOKEN), headers={"Authorization": f"Bearer {WEB_TOKEN}"}
        )
    finally:
        os.environ.clear()
        os.environ.update(saved)


def key_order(path: Path) -> list[str]:
    return [
        line.partition("=")[0]
        for line in path.read_text(encoding="utf-8").splitlines()
        if re.match(r"^[A-Z][A-Z0-9_]*=", line)
    ]


def test_get_shows_keys_mode_and_masked_values(env_file: Path, client: TestClient) -> None:
    r = client.get("/api/env")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["mode"] == "600"
    rows = {row["key"]: row for row in body["rows"]}
    assert rows["STD_GPU_API_KEY"]["set"] is False
    assert rows["STD_REF_READER_PASSWORD"]["set"] is True
    assert SECRET not in r.text  # masked, never the value
    assert rows["STD_REF_READER_PASSWORD"]["shown"] == "••••"
    # the example's placeholder URL is not a set value: unset keys show nothing
    assert rows["STD_ADMIN_URL"]["set"] is False


def test_post_sets_one_key_preserving_order_comments_and_mode(
    env_file: Path, client: TestClient
) -> None:
    before = env_file.read_text(encoding="utf-8")
    r = client.post("/api/env", json={"key": "STD_GPU_API_KEY", "value": SECRET})
    assert r.status_code == 200, r.text
    after = env_file.read_text(encoding="utf-8")
    assert f"STD_GPU_API_KEY={SECRET}" in after
    assert key_order(env_file) == key_order(env_file)  # sanity
    keys_before = [
        line.partition("=")[0]
        for line in before.splitlines()
        if "=" in line and not line.startswith("#")
    ]
    keys_after = [
        line.partition("=")[0]
        for line in after.splitlines()
        if "=" in line and not line.startswith("#")
    ]
    assert keys_before == keys_after  # order preserved
    assert [ln for ln in before.splitlines() if ln.startswith("#")] == [
        ln for ln in after.splitlines() if ln.startswith("#")
    ]  # comments untouched, in place
    assert stat.S_IMODE(env_file.stat().st_mode) == 0o600  # mode kept
    assert SECRET not in r.text  # the response never echoes the value


def test_post_url_key_stores_value_displays_without_password(
    env_file: Path, client: TestClient
) -> None:
    r = client.post("/api/env", json={"key": "STD_ADMIN_URL", "value": URL_WITH_PASSWORD})
    assert r.status_code == 200, r.text
    assert "hunter2-pw" not in r.text
    assert URL_WITH_PASSWORD in env_file.read_text(encoding="utf-8")  # stored whole
    shown = {row["key"]: row["shown"] for row in client.get("/api/env").json()["rows"]}
    assert "hunter2-pw" not in shown["STD_ADMIN_URL"]
    assert "std_admin" not in shown["STD_ADMIN_URL"]  # the whole credential part is gone
    assert shown["STD_ADMIN_URL"] == "127.0.0.1:5433/postgres"  # startup.py's rule


def test_post_unknown_key_is_refused(env_file: Path, client: TestClient) -> None:
    before = env_file.read_text(encoding="utf-8")
    r = client.post("/api/env", json={"key": "NOT_A_KEY", "value": "never-written-abc"})
    assert r.status_code == 400
    assert "Fix:" in r.json()["error"]
    assert env_file.read_text(encoding="utf-8") == before  # ZERO change
    assert "never-written-abc" not in r.text


def test_secret_appears_in_no_log_line(
    env_file: Path, client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(0):
        client.post("/api/env", json={"key": "STD_GPU_API_KEY", "value": SECRET})
        client.get("/api/env")
    for record in caplog.records:
        assert SECRET not in record.getMessage()


def test_env_set_records_a_fingerprint_event_only(
    tmp_path: Path, refdb: object, work_db: object
) -> None:
    """The `env.set` decision event exists and holds ONLY key + value fingerprint — the
    secret string never reaches the database, the response or the logs."""
    from support.containers import GPU_KEYS, PgServer, WorkDb, write_env

    assert isinstance(refdb, PgServer) and isinstance(work_db, WorkDb)
    env = write_env(tmp_path, refdb=refdb, work_db=work_db.name)
    lines = env.read_text(encoding="utf-8").splitlines()
    keep = [ln for ln in lines if ln.partition("=")[0] not in GPU_KEYS]
    env.write_text("\n".join(keep + [f"{k}=" for k in GPU_KEYS]) + "\n", encoding="utf-8")
    saved = dict(os.environ)
    saved_cwd = os.getcwd()
    try:
        os.chdir(tmp_path)
        client = TestClient(
            create_app(token=WEB_TOKEN), headers={"Authorization": f"Bearer {WEB_TOKEN}"}
        )
        r = client.post(
            "/api/env", json={"key": "STD_GPU_API_KEY", "value": SECRET, "actor": "owner-web"}
        )
        assert r.status_code == 200, r.text
        assert r.json()["recorded"] is True
        assert SECRET not in r.text
    finally:
        os.chdir(saved_cwd)
        os.environ.clear()
        os.environ.update(saved)
    with psycopg.connect(work_db.admin_url(), autocommit=True, row_factory=dict_row) as conn:
        events = conn.execute(
            "SELECT actor, actor_type, action, subject_kind, subject_id, payload, evidence, reason"
            " FROM work.decision_event WHERE action = 'env.set' ORDER BY event_id"
        ).fetchall()
    (event,) = events
    assert event["actor_type"] == "human"
    assert event["subject_kind"] == "env"
    assert event["subject_id"] == "STD_GPU_API_KEY"
    assert set(event["payload"]) == {"key", "value_sha256"}
    assert event["payload"] == {
        "key": "STD_GPU_API_KEY",
        "value_sha256": hashlib.sha256(SECRET.encode()).hexdigest(),
    }
    assert SECRET not in str(event)


def test_env_requires_the_token(tmp_path: Path) -> None:
    anon = TestClient(create_app(token=WEB_TOKEN))
    assert anon.get("/api/env").status_code == 401
    assert anon.post("/api/env", json={"key": "STD_GPU_API_KEY", "value": "x"}).status_code == 401
