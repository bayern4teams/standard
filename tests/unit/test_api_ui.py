"""P3-S13 (6): the browser console — Jinja server-rendered pages + JSON read endpoints.

Contract under test: the pages exist and are plain server-rendered HTML (one nav, the
one-line token form the spec requires, no CDN assets); the data behind them comes from the
token-gated `/api/ui/*` reads over the real fixture database (real pipeline-suggested
bindings, real events, real profile stats). Mutations the UI fires are the task-(4)
`/api/mutate/*` endpoints — asserted here end-to-end once (confirm through the same
challenge flow), not re-covered.

Real seams only (the s12/p3s13 world: a real source, `std profile run` + `std bindings
suggest`, real stdwork); TestClient is the allowed real ASGI seam. No mocks.
"""

from __future__ import annotations

import contextlib
import dataclasses
import os
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg import sql
from psycopg.rows import dict_row
from support.cli import run_std
from support.containers import GPU_KEYS, PgServer, WorkDb, write_env

from standard.api.app import create_app

SRC_NAME = "testpg"
WEB_TOKEN = "p3s13-ui-test-token"  # noqa: S105 -- fake installation token, not a secret
UI_COLS = ("name", "city", "company", "title")


@contextlib.contextmanager
def fresh_pg_src(src_pg: PgServer) -> Iterator[PgServer]:
    name = f"p3s13u_{uuid.uuid4().hex[:12]}"
    ident = sql.Identifier(name)
    with psycopg.connect(src_pg.admin_url("postgres"), autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE DATABASE {}").format(ident))
    try:
        yield dataclasses.replace(src_pg, database=name)
    finally:
        with psycopg.connect(src_pg.admin_url("postgres"), autocommit=True) as conn:
            conn.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(ident))


@dataclasses.dataclass
class UiWorld:
    env: Path
    work: WorkDb

    def admin(self) -> str:
        return self.work.admin_url()


@pytest.fixture
def world(refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path) -> Iterator[UiWorld]:
    with fresh_pg_src(src_pg) as src:
        cols = ", ".join(UI_COLS)
        parts = ", ".join(
            f"('name {i}', 'city {i}', 'company {i % 5}', 'title {i}')" for i in range(30)
        )
        stmts = [
            "CREATE TABLE public.people (" + ", ".join(f"{c} text" for c in UI_COLS) + ")",  # noqa: S608
            f"INSERT INTO public.people ({cols}) VALUES {parts}",  # noqa: S608
        ]
        with psycopg.connect(src.admin_url(src.database), autocommit=True) as conn:
            for stmt in stmts:
                conn.execute(stmt)
        env = write_env(tmp_path / "env", refdb=refdb, work_db=work_db.name, src_pg=src)
        lines = env.read_text(encoding="utf-8").splitlines()
        keep = [ln for ln in lines if ln.partition("=")[0] not in GPU_KEYS]
        env.write_text("\n".join(keep + [f"{k}=" for k in GPU_KEYS]) + "\n", encoding="utf-8")
        assert run_std(["profile", "run", "--db", SRC_NAME], env).returncode == 0
        assert run_std(["bindings", "suggest", "--db", SRC_NAME], env).returncode == 0
        yield UiWorld(env, work_db)


@contextlib.contextmanager
def process_env(env: Path) -> Iterator[None]:
    saved = dict(os.environ)
    saved_cwd = os.getcwd()
    try:
        for line in env.read_text(encoding="utf-8").splitlines():
            if not line or line.startswith("#"):
                continue
            key, _, value = line.partition("=")
            os.environ[key] = value
        os.chdir(env.parent)
        yield
    finally:
        os.chdir(saved_cwd)
        os.environ.clear()
        os.environ.update(saved)


@pytest.fixture
def client(world: UiWorld) -> Iterator[TestClient]:
    with process_env(world.env):
        yield TestClient(
            create_app(token=WEB_TOKEN), headers={"Authorization": f"Bearer {WEB_TOKEN}"}
        )


PAGES = ("/ui/", "/ui/sources", "/ui/runs", "/ui/bindings", "/ui/refdata", "/ui/env", "/ui/audit")


def test_every_page_renders_the_shell(client: TestClient) -> None:
    for path in PAGES:
        r = client.get(path)
        assert r.status_code == 200, path
        assert r.headers["content-type"].startswith("text/html"), path
        body = r.text
        assert "std console" in body  # one console, one title
        assert "installation token" in body  # the one-line token form
        assert 'id="nav"' in body  # one nav
        assert "cdn" not in body.lower() and "http://" not in body  # no remote assets
        for page in PAGES:
            assert f'href="{page}"' in body, f"{path} nav lacks {page}"


def test_root_lands_on_the_dashboard(client: TestClient) -> None:
    r = client.get("/", follow_redirects=False)
    assert r.status_code in (302, 307) and r.headers["location"] == "/ui/dashboard"


def test_pages_are_plain_served_html(client: TestClient) -> None:
    body = client.get("/ui/").text
    assert "<script" in body  # minimal vanilla JS lives inline
    assert "<script src" not in body  # no external or built assets — inline only
    assert "<link" not in body  # CSS inline too: no build step


def test_dashboard_shows_the_doctor_one_pager(client: TestClient) -> None:
    r = client.get("/api/ui/dashboard")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["out"]  # the real `std doctor` report text
    assert any(mark in body["out"] for mark in ("PASS", "WARN", "FAIL"))


def test_api_ui_reads_the_real_rows(client: TestClient) -> None:
    with process_env(Path.cwd() / ".env"):
        b = client.get("/api/ui/bindings", params={"status": "suggested"}).json()
        assert b["count"] == len(UI_COLS)
        assert {row["column"] for row in b["rows"]} == {f"people.{c}" for c in UI_COLS}
        s = client.get("/api/ui/sources").json()
        assert any(row["name"] == SRC_NAME for row in s["rows"])
        runs = client.get("/api/ui/runs").json()
        assert runs["rows"] and runs["rows"][0]["status"] == "done"
        run_id = runs["rows"][0]["run_id"]
        columns = client.get("/api/ui/run", params={"id": run_id}).json()
        assert any(row["column"] == "people.company" for row in columns["rows"])
        assert any(row["distinct_count"] > 0 for row in columns["rows"])
        a = client.get("/api/ui/audit").json()
        assert a["rows"] and {"action", "actor", "subject_id"} <= set(a["rows"][0])
        status = client.get("/api/ui/status").json()
        assert status["entity_types"] > 0  # refdb really has its vocabulary


def test_binding_detail_carries_profile_stats(client: TestClient) -> None:
    bid = client.get("/api/ui/bindings", params={"status": "suggested"}).json()["rows"][0][
        "binding_id"
    ]
    detail = client.get("/api/ui/binding", params={"id": bid}).json()
    assert detail["binding"]["binding_id"] == bid
    assert detail["stats"]["distinct_count"] > 0
    assert "challenge" not in detail  # the challenge comes from the mutate leg, never here


def test_ui_can_carry_a_binding_from_suggested_to_confirmed(client: TestClient) -> None:
    """The page flow end-to-end over the same endpoints the browser calls: list -> challenge
    -> apply -> the list moved."""
    rows = client.get("/api/ui/bindings", params={"status": "suggested"}).json()["rows"]
    row = next(r for r in rows if r["column"] == "people.company")
    body = {
        "binding_id": row["binding_id"],
        "entity_type": "organization",
        "format": row["value_format"],
        "actor": "owner-ui",
    }
    challenge = client.post("/api/mutate/binding-confirm", json=body).json()["challenge"]
    assert (
        client.post(
            "/api/mutate/binding-confirm", json={**body, "challenge": challenge}
        ).status_code
        == 200
    )
    after = client.get("/api/ui/bindings", params={"status": "suggested"}).json()
    assert row["binding_id"] not in {r["binding_id"] for r in after["rows"]}
    confirmed = client.get("/api/ui/bindings", params={"status": "confirmed"}).json()
    assert row["binding_id"] in {r["binding_id"] for r in confirmed["rows"]}


def test_api_ui_requires_the_token(world: UiWorld) -> None:
    with process_env(world.env):
        anon = TestClient(create_app(token=WEB_TOKEN))
        assert anon.get("/api/ui/bindings").status_code == 401
        # the shell itself is data-free and carries the token form — it may load
        assert anon.get("/ui/").status_code == 200


def test_audit_rows_are_the_real_events(client: TestClient, world: UiWorld) -> None:
    rows: list[dict[str, Any]] = client.get("/api/ui/audit", params={"limit": 5}).json()["rows"]
    assert 0 < len(rows) <= 5
    with psycopg.connect(world.admin(), autocommit=True, row_factory=dict_row) as conn:
        real = conn.execute(
            "SELECT action, subject_id FROM work.decision_event ORDER BY event_id DESC LIMIT 5"
        ).fetchall()
    assert [(r["action"], r["subject_id"]) for r in rows] == [
        (r["action"], r["subject_id"]) for r in real
    ]
