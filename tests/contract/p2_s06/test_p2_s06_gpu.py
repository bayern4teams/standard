"""P2-S06 contract tests T02 and T04 (30-phase-2.md P2-S06, marker `gpu`, 03 §5), tier 3.

They read the endpoints from the owner's `.env` and fail when an endpoint is down or not
configured; they never skip (the mechanism of P2-S02). They check contracts, not model quality.

C5: T04 needs the decision model, which is not running. Reason: tier 2 runs on it, and the
decision model has no server yet. Approval: owner 2026-11-15: decision model not available for
now. Review date: 2026-11-30. T02 needs only the reasoning LLM. Tier 2 (T01) is not written (same
approval and review date). The log formats and the evidence key are described in p2_s06_world.py.
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

import psycopg
import pytest
from p2_s06_world import gpu_client, gpu_world, log_lines, served_model, set_env
from support.cli import run_std
from support.containers import PgServer, WorkDb, write_env

N_T02 = 20  # the plan: 20 values
N_T04 = 5  # the plan gives no number; tier 2 and tier 3 on 5 values are enough for a prompt check


def canon(obj: object) -> str:
    return json.dumps(obj, sort_keys=True)


@pytest.mark.gpu
def test_P2_S06_T02_every_tier_3_suggestion_has_a_transcript_of_executed_calls(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    gpu_client("llm")
    env = write_env(tmp_path / "env", refdb=refdb, work_db=work_db.name)
    with gpu_world(
        refdb, work_db, env, N_T02, tiers=[0, 1, 3], models={"tier3": served_model("llm")}
    ) as world:
        done = run_std(["run", "--binding", str(world.binding_id), "--phase", "tier3"], env)
        assert done.returncode == 0, f"tier 3 exited {done.returncode}:\n{done.stderr[-2000:]}"
        with psycopg.connect(work_db.admin_url(), autocommit=True) as conn:
            rows = conn.execute(
                "SELECT value_id, entity_id, evidence FROM work.suggestion WHERE tier = 3"
            ).fetchall()
        with psycopg.connect(refdb.admin_url("stdref"), autocommit=True) as conn:
            known = {
                r[0]
                for r in conn.execute(
                    "SELECT entity_id FROM ref.entity WHERE entity_id = ANY(%s)",
                    [[r[1] for r in rows if r[1] is not None]],
                ).fetchall()
            }

    assert sorted(r[0] for r in rows) == sorted(world.values), "not one suggestion per value"
    logged = Counter(
        (e["value_id"], e["tool"], canon(e["arguments"]))
        for e in log_lines(done.stderr, "tool_call")
    )
    transcribed: Counter[tuple[int, str, str]] = Counter()
    for value_id, entity_id, evidence in rows:
        transcript = evidence.get("transcript")
        assert isinstance(transcript, list), f"value {value_id}: no transcript in the evidence"
        for call in transcript:
            transcribed[(value_id, call["tool"], canon(call["arguments"]))] += 1
        assert entity_id is None or entity_id in known, (
            f"value {value_id}: answer entity {entity_id} is not in stdref"
        )
    # Every call in a transcript was executed by our code: std's tool log lists it.
    assert not transcribed - logged, (
        f"calls in transcripts the tool log lacks: {transcribed - logged}"
    )


@pytest.mark.gpu
def test_P2_S06_T04_the_tier_3_prompt_never_contains_the_tier_2_answer(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    gpu_client("decision")
    gpu_client("llm")
    env = write_env(tmp_path / "env", refdb=refdb, work_db=work_db.name)
    models = {"tier2": served_model("decision"), "tier3": served_model("llm")}
    with gpu_world(refdb, work_db, env, N_T04, tiers=[0, 1, 2, 3], models=models) as world:
        args = ["run", "--binding", str(world.binding_id)]
        two = run_std([*args, "--phase", "tier2"], env)
        assert two.returncode == 0, f"tier 2 exited {two.returncode}:\n{two.stderr[-2000:]}"
        set_env(env, STD_LOG_PROMPTS="1")
        three = run_std([*args, "--phase", "tier3"], env)
        assert three.returncode == 0, f"tier 3 exited {three.returncode}:\n{three.stderr[-2000:]}"
        with psycopg.connect(work_db.admin_url(), autocommit=True) as conn:
            tier2 = conn.execute(
                "SELECT value_id, probability, evidence::text FROM work.suggestion WHERE tier = 2"
            ).fetchall()

    prompts = [e["prompt"] for e in log_lines(three.stderr, "request") if e["phase"] == "tier3"]
    assert len(prompts) >= N_T04, f"{len(prompts)} tier-3 prompts logged for {N_T04} values"
    assert tier2, "tier 2 wrote no suggestion"
    # What must not appear: a tier-2 probability (as stored or to 4 decimals) and words naming it.
    secrets = {f"{p:.4f}" for _, p, _ in tier2 if p not in (None, 0, 1)}
    secrets |= {repr(p) for _, p, _ in tier2 if p not in (None, 0, 1)}
    secrets |= {models["tier2"], "p(exact)", "tier 2", "tier-2", "tier2"}
    for prompt in prompts:
        low = prompt.lower()
        leaked = sorted(s for s in secrets if s.lower() in low)
        assert not leaked, f"a tier-3 prompt contains tier-2 output: {leaked}"
