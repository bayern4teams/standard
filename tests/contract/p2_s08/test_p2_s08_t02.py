"""P2-S08 contract test T02 (30-phase-2.md P2-S08): a phase whose endpoint is down exits 5 with
the message, without changing any state.

The endpoints are a port nothing listens on, so no run reaches a model and the tests need no
model server (they never skip and need no GPU). Two phases of the kept scope have an endpoint:
`tier3` (the LLM) and `tier1` for a vector type (the embedder, 30-phase-2.md P2-S08 table). The
control in X01 (`test_p2_s08_extra.py`): `tier1` for an organization, which is not a vector type,
needs no endpoint. `rerank` and `tier2` are not written (owner scope, 2026-11-15). The surface is
described in p2_s08_world.py.
"""

from __future__ import annotations

from pathlib import Path

from p2_s06_world import CLOSED_PORT_URL, gpu_world, register, set_env
from p2_s08_world import (
    DOWN_MESSAGE,
    EXIT_ENDPOINT_DOWN,
    add_policy,
    current_fingerprint,
    phase,
    plant_db,
    plant_mapping,
    printed,
    snapshot,
    tag,
)
from support.containers import PgServer, WorkDb, write_env

N = 3
DOWN_ENV = {"STD_GPU_MAX_RETRIES": "0", "STD_GPU_CONNECT_TIMEOUT_S": "1"}


def test_P2_S08_T02_tier3_with_the_llm_down_exits_5_and_changes_nothing(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    model = f"p2s08-llm-{tag()}"
    env = write_env(tmp_path / "env", refdb=refdb, work_db=work_db.name)
    set_env(env, STD_LLM_URL=CLOSED_PORT_URL, STD_LLM_MODEL=model, **DOWN_ENV)
    with gpu_world(refdb, work_db, env, N, tiers=[0, 1, 3], models={"tier3": model}) as world:
        before = snapshot(work_db)
        assert len(before["candidate_set"]) == 2 * N, "the world has no tier 1 output to process"

        done = phase(env, "tier3", "--binding", str(world.binding_id))

        shown = printed(done)
        assert done.returncode == EXIT_ENDPOINT_DOWN, (
            f"expected exit {EXIT_ENDPOINT_DOWN}, got {done.returncode}:\n{shown[-2000:]}"
        )
        assert DOWN_MESSAGE.format(model=model) in shown, (
            f"the message '{DOWN_MESSAGE.format(model=model)}' is missing:\n{shown[-2000:]}"
        )
        assert snapshot(work_db) == before, "a phase with its endpoint down changed state"


def test_P2_S08_T02_tier1_for_a_vector_type_with_the_embedder_down_exits_5_and_changes_nothing(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    model = f"p2s08-embed-{tag()}"
    env = write_env(tmp_path / "env", refdb=refdb, work_db=work_db.name)
    set_env(env, STD_EMBED_URL=CLOSED_PORT_URL, STD_EMBED_MODEL=model, **DOWN_ENV)
    register(env, model, "embedder", "p2s08-embed")
    # `skill` is a vector type (`ref.entity_type.uses_vectors`, stdref/0001_core.sql).
    ((binding_id, values),) = plant_db(
        work_db, "p2s08", [("confirmed", "skill", [f"zz p2s08 {tag()} job{i}" for i in range(N)])]
    )
    add_policy(work_db, 2, "skill", tiers=[0, 1], embedder=model)
    fp = current_fingerprint(refdb, work_db, 2)
    for vid in values:
        plant_mapping(work_db, vid, fp, "needs_review")
    before = snapshot(work_db)
    assert len(before["mapping"]) == N and before["candidate_set"] == []

    done = phase(env, "tier1", "--binding", str(binding_id))

    shown = printed(done)
    assert done.returncode == EXIT_ENDPOINT_DOWN, (
        f"expected exit {EXIT_ENDPOINT_DOWN}, got {done.returncode}:\n{shown[-2000:]}"
    )
    assert DOWN_MESSAGE.format(model=model) in shown, (
        f"the message '{DOWN_MESSAGE.format(model=model)}' is missing:\n{shown[-2000:]}"
    )
    assert snapshot(work_db) == before, "a phase with its endpoint down changed state"
