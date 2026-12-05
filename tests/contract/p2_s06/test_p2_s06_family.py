"""P2-S06 contract test T03 (30-phase-2.md P2-S06): the family rule (D26, #62).

Tier 2 and tier 3 models registered with the same family: `std run --phase tier3` refuses with
"tier 3 must use a different model family than tier 2 (D26)", exits non-zero and writes no
suggestion. As a control in the same test, the tier-3 model of another family is not refused. The
endpoints are a port nothing listens on, so no run reaches a model. `std run` and the surface are
described in p2_s06_world.py.

#294 owner 2026-12-03: registry gate disabled, see decision-log — the models are still registered
through `std model register` (now without its typed confirmation); the family rule (D26) itself
is not one of the disabled registry gates and stays in force.
"""

from __future__ import annotations

from pathlib import Path

from p2_s06_world import (
    CLOSED_PORT_URL,
    FAMILY_REFUSAL,
    add_policy,
    plant_binding,
    register,
    scalar,
    set_env,
)
from support.cli import run_std
from support.containers import PgServer, WorkDb, write_env


def test_P2_S06_T03_same_family_for_tier_2_and_tier_3_is_refused(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    env = write_env(tmp_path / "env", refdb=refdb, work_db=work_db.name)
    set_env(
        env,
        STD_DECISION_URL=CLOSED_PORT_URL,
        STD_DECISION_MODEL="p2s06-decision",
        STD_LLM_URL=CLOSED_PORT_URL,
        STD_LLM_MODEL="p2s06-llm-same",
        STD_GPU_MAX_RETRIES="0",
        STD_GPU_CONNECT_TIMEOUT_S="1",
    )
    register(env, "p2s06-decision", "decision", "family-x")
    register(env, "p2s06-llm-same", "llm", "family-x")
    register(env, "p2s06-llm-other", "llm", "family-y")
    binding_id, _ = plant_binding(work_db, ["zz p2s06 value"])
    add_policy(work_db, 2, tier2="p2s06-decision", tier3="p2s06-llm-same", tiers=[0, 1, 2, 3])

    refused = run_std(["run", "--binding", str(binding_id), "--phase", "tier3"], env)
    printed = refused.stdout + refused.stderr
    assert refused.returncode != 0, f"the same family was accepted (exit 0):\n{printed[-2000:]}"
    assert FAMILY_REFUSAL in printed, f"the refusal message is missing:\n{printed[-2000:]}"
    assert scalar(work_db, "SELECT count(*) FROM work.suggestion") == 0, (
        "a refused run wrote suggestions"
    )

    # Control: another family for tier 3 is not refused by the family rule.
    add_policy(work_db, 3, tier2="p2s06-decision", tier3="p2s06-llm-other", tiers=[0, 1, 2, 3])
    set_env(env, STD_LLM_MODEL="p2s06-llm-other")
    other = run_std(["run", "--binding", str(binding_id), "--phase", "tier3"], env)
    assert FAMILY_REFUSAL not in other.stdout + other.stderr, (
        "two different families were refused by the family rule"
    )
