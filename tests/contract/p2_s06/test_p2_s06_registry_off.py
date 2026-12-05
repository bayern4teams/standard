"""P2-S06 registry-off pin: #294 owner 2026-12-03: registry gate disabled, see decision-log.

All three `work.model` enforcement points are commented out (kept as code with a note). This test
pins the tier-3 point: `std run --phase tier3` accepts a policy whose tier-2/tier-3 model keys
have NO rows in `work.model` and whose `STD_LLM_MODEL` is not the served name of any registered
model — the `work.model` model_key check and the served_name lookup of `match/tier3.py` must not
fire, and the LLM endpoint comes straight from the `.env` (settings). The run therefore gets past
the gates (a `work.run` row is written) and ends at the endpoint phase. The endpoints are local
stubs that serve `/models` (the `phases.py::_need_endpoint` preflight of accepted P2-S08 T02 runs
BEFORE the `work.run` row and refuses a closed port — pinned there, untouched here); no value has
tier-1 candidates for the current fingerprint, so no model is ever called. `work.model` itself
stays empty: nothing registers (the table and the command stay, only the gating is off). The old
refusals ("not registered", "STD_LLM_MODEL is") must not appear.
"""

from __future__ import annotations

from pathlib import Path

from p2_s06_world import (
    add_policy,
    model_server,
    plant_binding,
    scalar,
    set_env,
)
from support.cli import run_std
from support.containers import PgServer, WorkDb, write_env


def test_P2_S06_T03_tier3_accepts_models_that_are_not_registered(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    env = write_env(tmp_path / "env", refdb=refdb, work_db=work_db.name)

    def serve(method: str, path: str, body: object) -> tuple[int, object]:
        # (method, path, body) -> the stub only ever answers /models; nothing else is called.
        if path == "/models":
            served = {
                "/models": [
                    {"id": "q1-registry-off-decision"},
                    {"id": "q1-registry-off-llm"},
                ]
            }
            return 200, {"data": served[path]}
        return 500, {"error": "not called in this test"}

    server = model_server(serve)
    set_env(
        env,
        STD_DECISION_URL=server.url,
        STD_DECISION_MODEL="q1-registry-off-decision",
        STD_LLM_URL=server.url,
        STD_LLM_MODEL="q1-registry-off-llm",
        STD_GPU_MAX_RETRIES="0",
        STD_GPU_CONNECT_TIMEOUT_S="1",
    )
    binding_id, _ = plant_binding(work_db, ["zz q1 registry-off value"])
    add_policy(
        work_db,
        2,
        tier2="q1-registry-off-decision",
        tier3="q1-registry-off-llm",
        tiers=[0, 1, 2, 3],
    )

    run = run_std(["run", "--binding", str(binding_id), "--phase", "tier3"], env)
    server.close()
    printed = run.stdout + run.stderr
    # #294 owner 2026-12-03: registry gate disabled, see decision-log — no model_key lookup:
    assert "not registered" not in printed, (
        f"tier 3 still demands registered models:\n{printed[-2000:]}"
    )
    # #294 owner 2026-12-03: registry gate disabled, see decision-log — no served_name lookup:
    assert "STD_LLM_MODEL is" not in printed, (
        f"tier 3 still compares STD_LLM_MODEL to the served name of a work.model row:"
        f"\n{printed[-2000:]}"
    )
    # The run passed the gates and reached the run phase: a work.run row exists.
    assert scalar(work_db, "SELECT count(*) FROM work.run") == 1, (
        f"the run stopped before the run phase (no work.run row):\n{printed[-2000:]}"
    )
    # `work.model` gating off does not touch the table: this run inserted no model row.
    assert scalar(work_db, "SELECT count(*) FROM work.model") == 0, printed[-2000:]
