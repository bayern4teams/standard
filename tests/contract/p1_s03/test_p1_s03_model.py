"""P1-S03 contract test T06 (20-phase-1.md P1-S03, "Model vote"): the vote of the model is
recorded with the model ID and the SHA-256 of the prompt file, or the error when the endpoint is
unreachable; a model failure never blocks the suggestion.

The GPU half needs the owner's endpoint (`gpu` marker; 03 §5: a down endpoint fails the test). The
unreachable half uses a real closed port and needs no GPU (P2-S02 T07 does the same).
"""

from __future__ import annotations

import hashlib
import random
from pathlib import Path

import pytest
from p1_s03_world import (
    PG_NAME,
    PROMPT_FILE,
    binding,
    entity_types,
    make_env,
    noise,
    pg_insert,
    pg_run,
    pg_source,
    suggest_ok,
)
from support.containers import PgServer, WorkDb, repo_env

CLOSED_PORT_URL = "http://127.0.0.1:9"  # nothing listens on the discard port: connection refused


def prompt_sha256() -> str:
    """The plan: the prompt text is stored once in bindings/prompts/column_type_v1.txt and its
    SHA-256 is recorded with the vote."""
    assert PROMPT_FILE.is_file(), f"{PROMPT_FILE} is missing (20-phase-1.md P1-S03)"
    return hashlib.sha256(PROMPT_FILE.read_bytes()).hexdigest()


def skill_table(src_pg: PgServer, rng: random.Random) -> None:
    pg_run(src_pg, ["CREATE TABLE public.t (id int PRIMARY KEY, skills text)"])
    pg_insert(src_pg, "public.t", ["id", "skills"], list(enumerate(noise(rng, 40), 1)))


@pytest.mark.gpu
def test_P1_S03_T06_model_vote_is_recorded_with_model_and_prompt_hash(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    owner = repo_env()
    url, model = owner.get("STD_LLM_URL", ""), owner.get("STD_LLM_MODEL", "")
    if not url or not model:
        pytest.fail(
            "STD_LLM_URL and STD_LLM_MODEL are not set in the owner's .env: the GPU endpoint is "
            "down or not configured (03 §5; 90-owner-actions.md §3)",
            pytrace=False,
        )
    with pg_source(src_pg) as db:
        skill_table(db, rng)
        env = make_env(tmp_path, refdb, work_db, src_pg=db, llm=(url, model))
        suggest_ok(env, PG_NAME)
    vote = binding(work_db, "t", "skills")["detection"]["model_vote"]
    assert isinstance(vote, dict), f"model_vote is {vote!r}"
    assert vote.get("error") is None, f"the model call failed: {vote.get('error')}"
    assert vote["model"] == model, vote
    assert vote["prompt_sha256"] == prompt_sha256(), vote
    allowed = {*entity_types(refdb), "none"}
    assert vote["entity_type"] in allowed, f"vote {vote['entity_type']!r} not in {sorted(allowed)}"
    assert 0 <= vote["confidence"] <= 1, vote


def test_P1_S03_T06_unreachable_endpoint_records_the_error_and_the_suggestion_completes(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    with pg_source(src_pg) as db:
        skill_table(db, rng)
        env = make_env(tmp_path, refdb, work_db, src_pg=db, llm=(CLOSED_PORT_URL, "model-x"))
        suggest_ok(env, PG_NAME)  # exit 0: a model failure never blocks the suggestion
    row = binding(work_db, "t", "skills")
    vote = row["detection"]["model_vote"]
    assert row["status"] == "suggested" and row["entity_type"] == "skill", row
    assert isinstance(vote, dict), f"model_vote is {vote!r}"
    assert vote.get("error"), f"no error recorded for a closed port: {vote}"
    assert vote["model"] == "model-x" and vote["prompt_sha256"] == prompt_sha256(), vote
    assert "entity_type" not in vote, f"a vote was recorded without an answer: {vote}"
