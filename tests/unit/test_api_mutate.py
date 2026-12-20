"""P3-S13 (4): owner-only actions over the web — the challenge is recomputed server-side.

The rule under test (owner ruling (d)): the server returns the exact challenge text, the
POST carries it back, and the server re-validates against ITS OWN recomputed phrase — it
never trusts the client's. Mismatch or absence means 400 and ZERO database change. The
events are the CLI path's events (the same ``apply_confirmed``/``apply_rejected`` and the
same record calls) with ``"via": "web"`` added to the payload.

Real seams only: a real migrated fixture work database whose bindings came from the real
pipeline (``std profile run`` + ``std bindings suggest``, the P3-S12 world), the real
domain functions, and a real ASGI stack through ``fastapi.testclient.TestClient`` (an
allowed real seam per the task). No mock, no stub, nothing patched.
"""

from __future__ import annotations

import contextlib
import dataclasses
import hashlib
import json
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
WEB_TOKEN = "p3s13-mutate-test-token"  # noqa: S105 -- fake installation token, not a secret
MUT_COLS = ("name", "city", "company", "title")


@contextlib.contextmanager
def fresh_pg_src(src_pg: PgServer, prefix: str) -> Iterator[PgServer]:
    name = f"{prefix}_{uuid.uuid4().hex[:12]}"
    ident = sql.Identifier(name)
    with psycopg.connect(src_pg.admin_url("postgres"), autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE DATABASE {}").format(ident))
        conn.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(ident))
    try:
        yield dataclasses.replace(src_pg, database=name)
    finally:
        with psycopg.connect(src_pg.admin_url("postgres"), autocommit=True) as conn:
            conn.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(ident))


def build_source(src: PgServer) -> None:
    """One small people table with the four suggested text columns and seeded values."""
    cols = ", ".join(MUT_COLS)
    parts = []
    for i in range(30):
        city = "NULL" if i % 7 == 0 else f"'city {i}'"
        parts.append(f"('name {i}', {city}, 'company {i % 5}', 'title {i}')")
    stmts = [
        "CREATE TABLE public.people (" + ", ".join(f"{c} text" for c in MUT_COLS) + ")",  # noqa: S608
        f"INSERT INTO public.people ({cols}) VALUES " + ", ".join(parts),  # noqa: S608
    ]
    with psycopg.connect(src.admin_url(src.database), autocommit=True) as conn:
        for stmt in stmts:
            conn.execute(stmt)


@dataclasses.dataclass
class MutateWorld:
    env: Path
    work: WorkDb
    ids: dict[str, int]  # column -> binding_id (all 'suggested' at setup)

    def admin(self) -> str:
        return self.work.admin_url()


@pytest.fixture
def world(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path
) -> Iterator[MutateWorld]:
    """A fresh source with a profiled, suggested people table (the s12 world)."""
    with fresh_pg_src(src_pg, "p3s13m") as src:
        build_source(src)
        env = write_env(tmp_path / "env", refdb=refdb, work_db=work_db.name, src_pg=src)
        lines = env.read_text(encoding="utf-8").splitlines()
        keep = [ln for ln in lines if ln.partition("=")[0] not in GPU_KEYS]
        env.write_text("\n".join(keep + [f"{k}=" for k in GPU_KEYS]) + "\n", encoding="utf-8")
        r = run_std(["profile", "run", "--db", SRC_NAME], env)
        assert r.returncode == 0, r.stdout + r.stderr
        r = run_std(["bindings", "suggest", "--db", SRC_NAME], env)
        assert r.returncode == 0, r.stdout + r.stderr
        with psycopg.connect(work_db.admin_url(), autocommit=True, row_factory=dict_row) as conn:
            rows = conn.execute(
                "SELECT binding_id, column_name, entity_type, value_format, status"
                " FROM work.source_binding WHERE table_name = 'people'"
            ).fetchall()
        found = {r["column_name"]: r for r in rows}
        for col in MUT_COLS:
            assert col in found, f"no suggested binding for people.{col}: {sorted(found)}"
            assert found[col]["status"] == "suggested"
        # the source database must OUTLIVE the fixture setup: web set-context validates the
        # stored context against it live (yield-fixture, not return)
        yield MutateWorld(env, work_db, {col: int(found[col]["binding_id"]) for col in MUT_COLS})


@contextlib.contextmanager
def process_env(env: Path) -> Iterator[None]:
    """Point the in-process Settings (the API's own) at the fixture world: run with the env
    file's folder as cwd (Settings reads `.env` — and the SRC_* blocks — from the CWD file)
    and mirror its keys into os.environ (which pydantic-settings prefers)."""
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
def client(world: MutateWorld) -> Iterator[TestClient]:
    with process_env(world.env):
        yield TestClient(
            create_app(token=WEB_TOKEN), headers={"Authorization": f"Bearer {WEB_TOKEN}"}
        )


def post(client: TestClient, path: str, body: dict[str, Any]) -> Any:
    return client.post(path, json=body)


def ok(response: Any) -> Any:
    """A 200 assert that shows the response body when it is not one."""
    assert response.status_code == 200, response.text
    return response


def binding_row(world: MutateWorld, column: str) -> dict[str, Any]:
    with psycopg.connect(world.admin(), autocommit=True, row_factory=dict_row) as conn:
        row = conn.execute(
            "SELECT binding_id, status, entity_type, value_format, delimiter, context"
            " FROM work.source_binding WHERE binding_id = %s",
            [world.ids[column]],
        ).fetchone()
    assert row is not None
    return row


def events(world: MutateWorld, action: str) -> list[dict[str, Any]]:
    with psycopg.connect(world.admin(), autocommit=True, row_factory=dict_row) as conn:
        return conn.execute(
            "SELECT actor, actor_type, action, subject_kind, subject_id, reason, evidence, payload"
            " FROM work.decision_event WHERE action = %s ORDER BY event_id",
            [action],
        ).fetchall()


# ------------------------------------------------------------------ confirm / reject


def test_confirm_challenge_absent_and_wrong_give_400_zero_change(
    world: MutateWorld, client: TestClient
) -> None:
    row = binding_row(world, "company")
    bid = int(row["binding_id"])
    body = {
        "binding_id": bid,
        "entity_type": row["entity_type"],
        "format": row["value_format"],
        "actor": "owner-web",
    }
    r = post(client, "/api/mutate/binding-confirm", body)
    assert r.status_code == 400  # absence of the challenge: 400 + the text to type
    assert (
        r.json()["challenge"] == f"confirm binding {bid} {row['entity_type']} {row['value_format']}"
    )
    assert r.json()["error"]
    r = post(client, "/api/mutate/binding-confirm", {**body, "challenge": "confirm binding X"})
    assert r.status_code == 400
    assert binding_row(world, "company")["status"] == "suggested"  # ZERO change
    assert not events(world, "binding.confirm")


def test_confirm_challenge_correct_applies_with_via_web(
    world: MutateWorld, client: TestClient
) -> None:
    row = binding_row(world, "company")
    bid = int(row["binding_id"])
    body = {
        "binding_id": bid,
        "entity_type": row["entity_type"],
        "format": row["value_format"],
        "actor": "owner-web",
    }
    challenge = post(client, "/api/mutate/binding-confirm", body).json()["challenge"]
    # the exact text counts (typed() parity): a case change is refused, zero change
    assert (
        post(
            client, "/api/mutate/binding-confirm", {**body, "challenge": "Confirm " + challenge[7:]}
        ).status_code
        == 400
    )
    assert binding_row(world, "company")["status"] == "suggested"
    r = post(client, "/api/mutate/binding-confirm", {**body, "challenge": challenge})
    assert r.status_code == 200
    after = binding_row(world, "company")
    assert after["status"] == "confirmed"
    (event,) = events(world, "binding.confirm")
    assert event["actor"] == "owner-web"
    assert event["actor_type"] == "human"
    assert event["subject_kind"] == "binding"
    assert event["subject_id"] == str(bid)
    assert event["payload"] == {
        "entity_type": row["entity_type"],
        "value_format": row["value_format"],
        "delimiter": row["delimiter"],
        "via": "web",
    }


def test_reject_web_challenge_and_event(world: MutateWorld, client: TestClient) -> None:
    bid = world.ids["city"]
    body = {"binding_id": bid, "reason": "always null", "actor": "owner-web"}
    challenge = post(client, "/api/mutate/binding-reject", body).json()["challenge"]
    assert challenge == f"reject binding {bid}"
    assert post(client, "/api/mutate/binding-reject", {**body, "challenge": "x"}).status_code == 400
    assert binding_row(world, "city")["status"] == "suggested"
    assert (
        post(client, "/api/mutate/binding-reject", {**body, "challenge": challenge}).status_code
        == 200
    )
    assert binding_row(world, "city")["status"] == "rejected"
    (event,) = events(world, "binding.reject")
    assert event["reason"] == "always null"
    assert event["payload"] == {"via": "web"}


def test_confirm_batch_web_one_challenge_all_applied(
    world: MutateWorld, client: TestClient
) -> None:
    proposed = {
        "name": "organization",
        "city": "location",
        "company": "organization",
        "title": "job_title",
    }  # a batch confirm SETS the type (validated against ref.entity_type, like confirm)
    rows = [binding_row(world, col) for col in MUT_COLS]
    manifest = json.dumps(
        [
            {
                "binding_id": row["binding_id"],
                "entity_type": proposed[col]
                or (row["entity_type"] if row["entity_type"] else "organization"),
                "format": row["value_format"],
            }
            for col, row in zip(MUT_COLS, rows, strict=True)
        ],
        indent=2,
    )
    sha = hashlib.sha256(manifest.encode()).hexdigest()
    body = {"manifest": manifest, "actor": "owner-web"}
    first = post(client, "/api/mutate/binding-confirm-batch", body)
    assert first.status_code == 400
    assert first.json()["challenge"] == f"confirm batch {sha[:12]} {len(rows)}"
    assert (
        post(
            client, "/api/mutate/binding-confirm-batch", {**body, "challenge": "confirm batch zz 1"}
        ).status_code
        == 400
    )
    assert all(binding_row(world, col)["status"] == "suggested" for col in MUT_COLS)
    r = post(
        client,
        "/api/mutate/binding-confirm-batch",
        {**body, "challenge": first.json()["challenge"]},
    )
    assert r.status_code == 200
    assert all(binding_row(world, col)["status"] == "confirmed" for col in MUT_COLS)
    confirms = events(world, "binding.confirm")
    assert len(confirms) == len(rows)
    assert all(event["payload"]["via"] == "web" for event in confirms)


# ------------------------------------------------------------------ the other owner mutations


def test_writemode_confirm_web(world: MutateWorld, client: TestClient) -> None:
    body = {"name": SRC_NAME, "mode": "R", "actor": "owner-web"}
    challenge = post(client, "/api/mutate/writemode-confirm", body).json()["challenge"]
    assert challenge == f"confirm writemode {SRC_NAME} R"
    assert (
        post(client, "/api/mutate/writemode-confirm", {**body, "challenge": "no"}).status_code
        == 400
    )
    with psycopg.connect(world.admin(), autocommit=True, row_factory=dict_row) as conn:
        assert (
            conn.execute(
                "SELECT write_mode FROM work.source_db WHERE name = %s", [SRC_NAME]
            ).fetchone()["write_mode"]
            is None
        )
    ok(post(client, "/api/mutate/writemode-confirm", {**body, "challenge": challenge}))
    with psycopg.connect(world.admin(), autocommit=True, row_factory=dict_row) as conn:
        assert (
            conn.execute(
                "SELECT write_mode FROM work.source_db WHERE name = %s", [SRC_NAME]
            ).fetchone()["write_mode"]
            == "R"
        )
    (event,) = events(world, "writemode.confirm")
    assert event["payload"]["via"] == "web"


def test_set_context_web(world: MutateWorld, client: TestClient) -> None:
    bid = world.ids["city"]
    # the plan's shape (p1_s03): context parts are expressions over the source query (PG
    # aliases the profiled table as `s`); a plain column of the same row is the smallest one
    context = json.dumps({"columns": {"country": "s.company"}})
    sha = hashlib.sha256(context.encode()).hexdigest()
    body = {"binding_id": bid, "context": context, "actor": "owner-web"}
    challenge = post(client, "/api/mutate/binding-set-context", body).json()["challenge"]
    assert challenge == f"set context {bid} {sha}"
    assert (
        post(client, "/api/mutate/binding-set-context", {**body, "challenge": "x"}).status_code
        == 400
    )
    assert not events(world, "binding.set_context")  # ZERO change
    ok(post(client, "/api/mutate/binding-set-context", {**body, "challenge": challenge}))
    (event,) = events(world, "binding.set_context")
    assert event["subject_id"] == str(bid)
    assert event["payload"]["sha256"] == sha
    assert event["payload"]["via"] == "web"


def test_vocab_approve_web(world: MutateWorld, client: TestClient) -> None:
    data = "occupation:\n  manager: [manager]\n"
    sha = hashlib.sha256(data.encode()).hexdigest()
    body = {"filename": "v.yaml", "content": data, "actor": "owner-web"}
    challenge = post(client, "/api/mutate/vocab-approve", body).json()["challenge"]
    assert challenge == f"approve vocab {sha}"
    assert post(client, "/api/mutate/vocab-approve", {**body, "challenge": "x"}).status_code == 400
    assert not events(world, "vocab.approve")
    assert (
        post(client, "/api/mutate/vocab-approve", {**body, "challenge": challenge}).status_code
        == 200
    )
    (event,) = events(world, "vocab.approve")
    assert event["subject_id"] == sha
    assert event["payload"] == {"sha256": sha, "via": "web"}


def test_model_register_web_enforces_the_challenge(world: MutateWorld, client: TestClient) -> None:
    """The CLI's typed challenge was removed at owner ruling #294; over the web the challenge
    stays (spec P3-S13 (4)) and the server's own recomputed phrase decides."""
    body = {
        "key": "web-model",
        "role": "reranker",
        "family": "qwen",
        "served_name": "web-model",
        "licence": "open-weights",
        "actor": "owner-web",
    }
    challenge = post(client, "/api/mutate/model-register", body).json()["challenge"]
    assert challenge == "register model web-model"
    assert post(client, "/api/mutate/model-register", {**body, "challenge": "x"}).status_code == 400
    with psycopg.connect(world.admin(), autocommit=True) as conn:
        assert (
            conn.execute("SELECT 1 FROM work.model WHERE model_key = 'web-model'").fetchone()
            is None
        )
    assert (
        post(client, "/api/mutate/model-register", {**body, "challenge": challenge}).status_code
        == 200
    )
    with psycopg.connect(world.admin(), autocommit=True) as conn:
        assert conn.execute("SELECT 1 FROM work.model WHERE model_key = 'web-model'").fetchone()
    (event,) = events(world, "model.register")
    assert event["payload"]["via"] == "web"


def _report_files() -> dict[str, str]:
    """The three files of a real `std bench report` folder, with the sha cross-check satisfied."""
    recommendation = json.dumps(
        {
            "occupation": {
                "k": 5,
                "enabled_tiers": [0],
                "tier2_model": None,
                "tier3_model": None,
                "embedder_model": None,
                "reranker_model": None,
                "tier3_band_low": None,
                "tier3_band_high": None,
                "calibration": None,
            }
        }
    )
    metrics = json.dumps({"occupation": {"error_rate": 0.01}})
    run = json.dumps(
        {
            "sha256": {
                "metrics.json": hashlib.sha256(metrics.encode()).hexdigest(),
                "recommendation.json": hashlib.sha256(recommendation.encode()).hexdigest(),
            }
        }
    )
    return {"metrics.json": metrics, "recommendation.json": recommendation, "run.json": run}


def policy_version(world: MutateWorld) -> int:
    with psycopg.connect(world.admin(), autocommit=True) as conn:
        row = conn.execute(
            "SELECT version FROM work.match_policy WHERE entity_type = 'occupation'"
        ).fetchone()
    assert row is not None
    return int(row[0])


def test_policy_approve_web(world: MutateWorld, client: TestClient) -> None:
    files = _report_files()
    sha8 = hashlib.sha256(files["recommendation.json"].encode()).hexdigest()[:8]
    body = {"entity_type": "occupation", "files": files, "actor": "owner-web"}
    challenge = post(client, "/api/mutate/policy-approve", body).json()["challenge"]
    assert challenge == f"approve policy occupation {sha8}"
    assert post(client, "/api/mutate/policy-approve", {**body, "challenge": "x"}).status_code == 400
    assert policy_version(world) == 1  # ZERO change
    ok(post(client, "/api/mutate/policy-approve", {**body, "challenge": challenge}))
    assert policy_version(world) == 2
    (event,) = events(world, "benchmark.approve")
    assert event["payload"]["via"] == "web"
    # the seed migration wrote one initial policy.change per type — the owner's is ours
    changes = [e for e in events(world, "policy.change") if e["actor"] == "owner-web"]
    assert len(changes) == 1


def test_mutations_require_the_token(world: MutateWorld) -> None:
    with process_env(world.env):
        anon = TestClient(create_app(token=WEB_TOKEN))
        r = anon.post(
            "/api/mutate/binding-confirm",
            json={"binding_id": 1, "entity_type": "occupation", "format": "atomic", "actor": "a"},
        )
        assert r.status_code == 401
