"""P2-S01 contract test T02: `std model register` (30-phase-2.md P2-S01).

The command is owner-only (02 §4) and records `model.register`. Expected values come from the
plan: `model_key` is the primary key, and an embedder above 4,000 dimensions is refused with the
pgvector limit (halfvec HNSW indexes). The plan names no exact text for the refusal: the test
accepts any message that contains the number 4000 or 4,000. Failures never leave a model row.

#294 owner 2026-12-03: registry gate disabled, see decision-log — the typed confirmation inside
`std model register` is commented out: the command registers straight away, prints no
`type exactly:` prompt and reads nothing (the p2_s01_world helper never types an answer).
"""

from __future__ import annotations

from pathlib import Path

import psycopg
from p2_s01_world import DIMS_LIMIT, OWNER_ONLY, make_env, owner_run, register_args
from support.cli import run_std
from support.containers import PgServer, WorkDb


def _models(work: WorkDb) -> dict[str, tuple[str, str, str, int | None, str]]:
    with psycopg.connect(work.admin_url(), autocommit=True) as conn:
        rows = conn.execute(
            "SELECT model_key, role, family, served_name, dims, licence FROM work.model"
        ).fetchall()
    return {r[0]: (r[1], r[2], r[3], r[4], r[5]) for r in rows}


def _events(work: WorkDb) -> int:
    with psycopg.connect(work.admin_url(), autocommit=True) as conn:
        row = conn.execute(
            "SELECT count(*) FROM work.decision_event WHERE action = 'model.register'"
        ).fetchone()
    assert row is not None
    return int(row[0])


def test_P2_S01_T02_register_stores_the_model_and_records_the_action(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    env = make_env(tmp_path, refdb, work_db)
    code, printed = owner_run(env, register_args("bge-m3", family="bge", dims=1024, licence="MIT"))
    assert code == 0, f"`std model register` exited {code}:\n{printed[-2000:]}"
    # #294 owner 2026-12-03: registry gate disabled, see decision-log — the command registers
    # without asking: no `type exactly:` prompt, no answer typed (the helper types nothing).
    assert "type exactly" not in printed, (
        f"`std model register` still demands a typed confirmation:\n{printed[-2000:]}"
    )
    # 4,000 is the limit itself: it is allowed (only "more dimensions" are refused).
    code, printed = owner_run(env, register_args("wide", family="bge", dims=4000))
    assert code == 0, f"`std model register` with 4000 dims exited {code}:\n{printed[-2000:]}"
    code, printed = owner_run(
        env,
        register_args("qwen3-reranker-4b", role="reranker", family="qwen", licence="Apache-2.0"),
    )
    assert code == 0, f"`std model register` of a reranker exited {code}:\n{printed[-2000:]}"
    assert _models(work_db) == {
        "bge-m3": ("embedder", "bge", "bge-m3", 1024, "MIT"),
        "wide": ("embedder", "bge", "wide", 4000, "MIT"),
        "qwen3-reranker-4b": ("reranker", "qwen", "qwen3-reranker-4b", None, "Apache-2.0"),
    }
    assert _events(work_db) == 3


def test_P2_S01_T02_same_model_key_twice_fails(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    # #294 owner 2026-12-03: registry gate disabled, see decision-log — both runs register with
    # no typed confirmation; the primary key still refuses the second `model_key`.
    env = make_env(tmp_path, refdb, work_db)
    code, printed = owner_run(env, register_args("bge-m3", served_name="first", dims=1024))
    assert code == 0, f"`std model register` exited {code}:\n{printed[-2000:]}"
    code, printed = owner_run(
        env, register_args("bge-m3", served_name="second", dims=768, licence="GPL-3.0")
    )
    assert code != 0, f"registering the same model_key twice exited 0:\n{printed[-2000:]}"
    # The first registration stays as it was.
    assert _models(work_db) == {"bge-m3": ("embedder", "bge", "first", 1024, "MIT")}


def test_P2_S01_T02_embedder_over_4000_dimensions_fails(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    env = make_env(tmp_path, refdb, work_db)
    code, printed = owner_run(env, register_args("huge", dims=5000))
    assert code != 0, f"an embedder with dims=5000 exited 0:\n{printed[-2000:]}"
    assert DIMS_LIMIT.search(printed), f"no 4,000-dimension message:\n{printed[-2000:]}"
    assert "dimension" in printed.lower(), printed[-2000:]
    assert _models(work_db) == {}
    assert _events(work_db) == 0


def test_P2_S01_T02_register_is_owner_only(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    env = make_env(tmp_path, refdb, work_db)
    # Without a terminal (run_std has none), even with --actor-type human: exit code 3 (02 §4).
    r = run_std(register_args("bge-m3", dims=1024), env)
    printed = (r.stdout or "") + (r.stderr or "")
    assert r.returncode == 3, f"exit {r.returncode}, expected 3:\n{printed[-2000:]}"
    assert OWNER_ONLY in printed, printed[-2000:]
    assert _models(work_db) == {}
    assert _events(work_db) == 0
