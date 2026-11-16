"""P2-S08 contract test T03 (30-phase-2.md P2-S08): re-running a completed phase makes 0 model
calls, read from the request log of the endpoint.

The endpoints are real HTTP servers of the P2-S02 kind (`tests/unit/model_server.py`, L5: the model
is the boundary we do not own) that record every request. A model call is a POST; the health
check is a GET (p2_s08_world.py). The first run proves the log works (tier 3 makes calls) or that
the phase did its work (tier 1 stores candidates), so a second run of 0 calls cannot be a run
that did nothing. `rerank` and `tier2` are not written (owner scope, 2026-11-15).
"""

from __future__ import annotations

from pathlib import Path

from p2_s06_world import model_server, set_env
from p2_s08_world import FakeLlm, phase, printed, snapshot, tier1_world
from support.containers import PgServer, WorkDb

N = 3


def test_P2_S08_T03_rerun_of_tier1_and_tier3_makes_no_model_call(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    llm = FakeLlm()
    try:
        with tier1_world(refdb, work_db, tmp_path, N, llm=llm) as w:
            binding = str(w.binding_id)
            for name in ("tier1", "tier3"):
                first = phase(w.env, name, "--binding", binding)
                assert first.returncode == 0, (
                    f"{name} exited {first.returncode}:\n{printed(first)[-2000:]}"
                )
            calls = len(llm.calls())
            assert calls >= N, f"tier 3 made {calls} model calls for {N} values"
            after_first = snapshot(work_db)
            assert len(after_first["candidate_set"]) == N, "tier 1 stored no candidates"
            assert len(after_first["suggestion"]) == N, "tier 3 stored no suggestions"

            for name in ("tier1", "tier3"):
                again = phase(w.env, name, "--binding", binding)
                assert again.returncode == 0, (
                    f"the re-run of {name} exited {again.returncode}:\n{printed(again)[-2000:]}"
                )

            assert len(llm.calls()) == calls, (
                f"the re-run of completed phases made {len(llm.calls()) - calls} model calls"
            )
            assert snapshot(work_db) == after_first, "the re-run changed state"
    finally:
        llm.server.close()


def test_P2_S08_T03_rerun_of_tier1_makes_no_model_call_and_rewrites_nothing(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    embedder = model_server(lambda m, p, b: (200, {"data": []}))
    try:
        with tier1_world(refdb, work_db, tmp_path, N) as w:
            set_env(w.env, STD_EMBED_URL=embedder.url)
            first = phase(w.env, "tier1", "--binding", str(w.binding_id))
            assert first.returncode == 0, (
                f"tier 1 exited {first.returncode}:\n{printed(first)[-2000:]}"
            )
            after_first = snapshot(work_db)
            assert len(after_first["candidate_set"]) == N, "the first run stored no candidates"

            second = phase(w.env, "tier1", "--binding", str(w.binding_id))

            assert second.returncode == 0, (
                f"the re-run exited {second.returncode}:\n{printed(second)[-2000:]}"
            )
            posts = [r for r in embedder.requests if r["method"] == "POST"]
            assert posts == [], f"tier 1 for an organization made {len(posts)} model calls"
            assert snapshot(work_db) == after_first, "the re-run rewrote the candidates"
    finally:
        embedder.close()
