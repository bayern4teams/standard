"""P1-S03 contract tests T03 and T04 (20-phase-1.md P1-S03): nothing runs on a binding that is not
confirmed (D8); `confirm` and `reject` are owner-only (02 §4: no terminal -> exit 3; a terminal and
the typed confirmation -> an event with actor type `human`).

The confirmation texts are listed in evidence/P1-S03/progress.md (choice 3): the plan says only
"the exact confirmation text", and 02 §4 says "typed exactly as the command prints it".
"""

from __future__ import annotations

import random
from pathlib import Path

from p1_s03_world import (
    PG_NAME,
    binding,
    confirm_args,
    confirm_text,
    events,
    make_env,
    noise,
    out,
    owner_run,
    pg_insert,
    pg_run,
    pg_source,
    set_status,
    suggest_ok,
)
from support.cli import run_std
from support.containers import PgServer, WorkDb

OWNER_ONLY = "owner-only command: run it yourself in a terminal"


def suggested_binding(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> tuple[Path, int]:
    """A `.env` and the binding ID of the suggested column `skills` of a small generated table."""
    with pg_source(src_pg) as db:
        pg_run(db, ["CREATE TABLE public.t (id int PRIMARY KEY, skills text)"])
        pg_insert(db, "public.t", ["id", "skills"], list(enumerate(noise(rng, 40), 1)))
        env = make_env(tmp_path, refdb, work_db, src_pg=db)
        suggest_ok(env, PG_NAME)
    row = binding(work_db, "t", "skills")
    assert row["status"] == "suggested", row["status"]
    return env, row["binding_id"]


def test_P1_S03_T03_run_refuses_a_binding_that_is_not_confirmed(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    env, binding_id = suggested_binding(refdb, src_pg, work_db, tmp_path, rng)
    r = run_std(["run", "--binding", str(binding_id)], env)
    assert r.returncode != 0, f"std run on a suggested binding exited 0:\n{out(r)}"
    assert "binding not confirmed" in (r.stdout + r.stderr), out(r)
    set_status(work_db, binding_id, "rejected")
    r = run_std(["run", "--binding", str(binding_id)], env)
    assert r.returncode != 0, f"std run on a rejected binding exited 0:\n{out(r)}"
    assert "binding not confirmed" in (r.stdout + r.stderr), out(r)


def test_P1_S03_T04_confirm_is_owner_only_and_recorded_as_human(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    env, binding_id = suggested_binding(refdb, src_pg, work_db, tmp_path, rng)
    args = confirm_args(binding_id, "skill", "atomic", "test-owner")

    # Without a terminal: exit 3, the plan's message, and nothing changed.
    r = run_std(args, env)
    assert r.returncode == 3, f"exit {r.returncode} without a TTY, not 3:\n{out(r)}"
    assert OWNER_ONLY in (r.stdout + r.stderr), out(r)
    assert binding(work_db, "t", "skills")["status"] == "suggested"
    assert events(work_db, "binding.confirm") == []

    # A terminal, but another text than the printed one: not confirmed.
    code, printed = owner_run(env, args, confirm_text(binding_id, "skill", "atomic"), answer="yes")
    assert code != 0, f"a wrong confirmation exited 0:\n{printed[-2000:]}"
    assert binding(work_db, "t", "skills")["status"] == "suggested"
    assert events(work_db, "binding.confirm") == []

    # A terminal and the exact text.
    code, printed = owner_run(env, args, confirm_text(binding_id, "skill", "atomic"))
    assert code == 0, f"confirm under a pseudo-terminal exited {code}:\n{printed[-2000:]}"
    row = binding(work_db, "t", "skills")
    assert row["status"] == "confirmed", row["status"]
    assert row["entity_type"] == "skill" and row["value_format"] == "atomic", row
    confirmed = events(work_db, "binding.confirm")
    assert len(confirmed) == 1, confirmed
    assert confirmed[0]["actor_type"] == "human", confirmed[0]["actor_type"]
    assert confirmed[0]["actor"] == "test-owner", confirmed[0]["actor"]
    assert (confirmed[0]["subject_kind"], confirmed[0]["subject_id"]) == (
        "binding",
        str(binding_id),
    )


def test_P1_S03_T04_confirm_with_a_delimiter_stores_the_delimiter(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    """02 §4: `--format delimited:<sep>`; the owner may confirm `delimited` explicitly (D9)."""
    env, binding_id = suggested_binding(refdb, src_pg, work_db, tmp_path, rng)
    args = confirm_args(binding_id, "technology", "delimited:|", "test-owner")
    code, printed = owner_run(env, args, confirm_text(binding_id, "technology", "delimited:|"))
    assert code == 0, f"confirm exited {code}:\n{printed[-2000:]}"
    row = binding(work_db, "t", "skills")
    assert (row["status"], row["entity_type"]) == ("confirmed", "technology"), row
    assert (row["value_format"], row["delimiter"]) == ("delimited", "|"), row


def test_P1_S03_T04_confirm_refuses_an_unknown_entity_type(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    """The type is checked against `ref.entity_type` by the app (no cross-database FK, D20a)."""
    env, binding_id = suggested_binding(refdb, src_pg, work_db, tmp_path, rng)
    args = confirm_args(binding_id, "no_such_type", "atomic", "test-owner")
    code, printed = owner_run(env, args, confirm_text(binding_id, "no_such_type", "atomic"))
    assert code != 0, f"an unknown entity type was confirmed:\n{printed[-2000:]}"
    assert "no_such_type" in printed, printed[-2000:]
    assert binding(work_db, "t", "skills")["status"] == "suggested"
    assert events(work_db, "binding.confirm") == []


def test_P1_S03_T04_reject_is_owner_only_and_recorded_as_human(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    env, binding_id = suggested_binding(refdb, src_pg, work_db, tmp_path, rng)
    args = [
        "bindings", "reject", "--binding", str(binding_id), "--reason", "free text column",
        "--actor", "test-owner", "--actor-type", "human",
    ]  # fmt: skip
    r = run_std(args, env)
    assert r.returncode == 3, f"exit {r.returncode} without a TTY, not 3:\n{out(r)}"
    assert OWNER_ONLY in (r.stdout + r.stderr), out(r)
    assert binding(work_db, "t", "skills")["status"] == "suggested"

    code, printed = owner_run(env, args, f"reject binding {binding_id}")
    assert code == 0, f"reject under a pseudo-terminal exited {code}:\n{printed[-2000:]}"
    assert binding(work_db, "t", "skills")["status"] == "rejected"
    rejected = events(work_db, "binding.reject")
    assert len(rejected) == 1, rejected
    assert rejected[0]["actor_type"] == "human", rejected[0]["actor_type"]
    assert "free text column" in (rejected[0]["reason"] or ""), rejected[0]
    assert (rejected[0]["subject_kind"], rejected[0]["subject_id"]) == ("binding", str(binding_id))
