"""P1-S04 contract tests T03 and T04 (20-phase-1.md P1-S04, "Column actions", D16, #37, #128):
`std actions suggest --binding ID` stores the suggestion in `work.column_action`.

- `add_id_columns` is true; `in_place_correction` is true only for an `atomic` binding of a
  text-like PostgreSQL column whose table has a row key, otherwise false with the reason.
- The column names are `<col>_std_id` and `<col>_std_status` (`ident.std_column_names`); a name
  over 63 bytes fails with the message of P0-S03.
- `std actions confirm` is owner-only and records `action.confirm`; `--in-place` on a table
  without a row key fails with the #128 message.
"""

from __future__ import annotations

import json
import random
import string
from pathlib import Path

from p1_s04_world import (
    ACTOR,
    CH_NAME,
    NO_KEY,
    OWNER_ONLY,
    PG_NAME,
    TOO_LONG,
    action_confirm_args,
    action_text,
    ch_skills_table,
    ch_source,
    column_action,
    confirm_binding,
    confirmed_binding,
    events,
    make_env,
    noise,
    out,
    owner_run,
    pg_insert,
    pg_run,
    pg_source,
    run_ok,
)
from support.cli import run_std
from support.containers import ChServer, PgServer, WorkDb

NAMES = ("skills_std_id", "skills_std_status")  # f"{col}_std_id", f"{col}_std_status" (#37)


def suggested_action(env: Path, work: WorkDb, binding_id: int) -> tuple[dict[str, object], str]:
    """`std actions suggest --binding ID`: the stored row and what the command printed."""
    printed = run_ok(env, ["actions", "suggest", "--binding", str(binding_id)])
    action = column_action(work, binding_id)
    assert action is not None, f"`std actions suggest` stored no work.column_action row:\n{printed}"
    assert action["status"] == "suggested", action
    assert action["add_id_columns"] is True, action
    return action, printed


# --------------------------------------------------------------------------- T03


def test_P1_S04_T03_no_row_key_means_no_in_place_and_confirm_in_place_fails(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    with pg_source(src_pg) as db:
        pg_run(db, ["CREATE TABLE public.t (skills text)"])
        pg_insert(db, "public.t", ["skills"], [(v,) for v in noise(rng, 30)])
        env = make_env(tmp_path, refdb, work_db, src_pg=db)
        binding_id = confirmed_binding(env, work_db, PG_NAME, "t", "skills")

        action, printed = suggested_action(env, work_db, binding_id)
        assert action["in_place_correction"] is False, action
        assert "no_row_key" in printed, printed
        assert (action["id_column_name"], action["status_column_name"]) == NAMES, action

        # Confirming in-place correction on a table without a key: the #128 message, nothing stored.
        code, printed = owner_run(
            env,
            action_confirm_args(binding_id, in_place=True),
            action_text(binding_id, in_place=True),
        )
        assert code != 0, f"`std actions confirm --in-place` without a row key exited 0:\n{printed}"
        assert NO_KEY in printed, printed[-2000:]
        assert column_action(work_db, binding_id) == action
        assert events(work_db, "action.confirm") == []

        # The ID and status columns alone can be confirmed.
        code, printed = owner_run(
            env,
            action_confirm_args(binding_id, in_place=False),
            action_text(binding_id, in_place=False),
        )
        assert code == 0, (
            f"`std actions confirm --add-id-columns` exited {code}:\n{printed[-2000:]}"
        )
    confirmed = column_action(work_db, binding_id)
    assert confirmed is not None
    assert (confirmed["status"], confirmed["add_id_columns"]) == ("confirmed", True), confirmed
    assert confirmed["in_place_correction"] is False, confirmed
    assert len(events(work_db, "action.confirm")) == 1


def test_P1_S04_T03_in_place_is_suggested_with_a_row_key_and_confirm_is_owner_only(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    """An atomic text column of a PostgreSQL table with a primary key: every condition holds.
    `std actions confirm` is owner-only (02 §4) and records `action.confirm`."""
    with pg_source(src_pg) as db:
        pg_run(db, ["CREATE TABLE public.t (id int PRIMARY KEY, skills text)"])
        pg_insert(db, "public.t", ["id", "skills"], list(enumerate(noise(rng, 30), 1)))
        env = make_env(tmp_path, refdb, work_db, src_pg=db)
        binding_id = confirmed_binding(env, work_db, PG_NAME, "t", "skills")

        action, _ = suggested_action(env, work_db, binding_id)
        assert action["in_place_correction"] is True, action
        assert (action["id_column_name"], action["status_column_name"]) == NAMES, action

        # Without a terminal: exit 3, the plan's message, and nothing changed.
        args = action_confirm_args(binding_id, in_place=True)
        r = run_std(args, env)
        assert r.returncode == 3, f"exit {r.returncode} without a TTY, not 3:\n{out(r)}"
        assert OWNER_ONLY in (r.stdout + r.stderr), out(r)
        assert column_action(work_db, binding_id) == action
        assert events(work_db, "action.confirm") == []

        # A terminal and the exact text.
        code, printed = owner_run(env, args, action_text(binding_id, in_place=True))
        assert code == 0, f"confirm under a pseudo-terminal exited {code}:\n{printed[-2000:]}"
    confirmed = column_action(work_db, binding_id)
    assert confirmed is not None
    assert (confirmed["status"], confirmed["add_id_columns"]) == ("confirmed", True), confirmed
    assert confirmed["in_place_correction"] is True, confirmed
    recorded = events(work_db, "action.confirm")
    assert len(recorded) == 1, recorded
    assert (recorded[0]["actor"], recorded[0]["actor_type"]) == (ACTOR, "human"), recorded[0]
    assert recorded[0]["subject_id"] == str(binding_id), recorded[0]
    assert confirmed["event_id"] == recorded[0]["event_id"], confirmed


def test_P1_S04_T03_in_place_is_not_suggested_for_a_json_array_column(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    """The binding is not `atomic` (the table has a key, the column is text)."""
    with pg_source(src_pg) as db:
        pg_run(db, ["CREATE TABLE public.t (id int PRIMARY KEY, skills text)"])
        words = noise(rng, 60)
        cells = [json.dumps(words[i : i + 2]) for i in range(0, 60, 2)]
        pg_insert(db, "public.t", ["id", "skills"], list(enumerate(cells, 1)))
        env = make_env(tmp_path, refdb, work_db, src_pg=db)
        binding_id = confirmed_binding(env, work_db, PG_NAME, "t", "skills", "json_array")
        action, _ = suggested_action(env, work_db, binding_id)
    assert action["in_place_correction"] is False, action


def test_P1_S04_T03_in_place_is_not_suggested_on_clickhouse(
    refdb: PgServer, src_ch: ChServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    """The database is not PostgreSQL (ClickHouse writes go through ALIAS columns, D14)."""
    with ch_source(src_ch) as db:
        ch_skills_table(db, rng)
        env = make_env(tmp_path, refdb, work_db, src_ch=db)
        binding_id = confirmed_binding(env, work_db, CH_NAME, "t", "skills")
        action, _ = suggested_action(env, work_db, binding_id)
    assert action["in_place_correction"] is False, action
    assert (action["id_column_name"], action["status_column_name"]) == NAMES, action


# --------------------------------------------------------------------------- T04


def test_P1_S04_T04_column_name_over_63_bytes_with_std_status_fails(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    """`_std_status` adds 11 bytes: a 53-byte column name gives 64 bytes and fails with the
    message of P0-S03; a 52-byte name gives exactly 63 bytes and is suggested."""
    long, fits = ("".join(rng.choice(string.ascii_lowercase) for _ in range(n)) for n in (53, 52))
    assert len(f"{long}_std_status".encode()) == 64 and len(f"{fits}_std_status".encode()) == 63
    with pg_source(src_pg) as db:
        pg_run(db, [f'CREATE TABLE public.t (id int PRIMARY KEY, "{long}" text, "{fits}" text)'])
        rows = [
            (i, a, b)
            for i, (a, b) in enumerate(zip(noise(rng, 30), noise(rng, 30), strict=True), 1)
        ]
        pg_insert(db, "public.t", ["id", long, fits], rows)
        env = make_env(tmp_path, refdb, work_db, src_pg=db)
        long_id = confirmed_binding(env, work_db, PG_NAME, "t", long)
        fits_id = confirm_binding(env, work_db, "t", fits)

        r = run_std(["actions", "suggest", "--binding", str(long_id)], env)
        assert r.returncode != 0, f"a 64-byte status column name was suggested:\n{out(r)}"
        assert TOO_LONG in (r.stdout + r.stderr), out(r)
        assert column_action(work_db, long_id) is None

        action, _ = suggested_action(env, work_db, fits_id)
    assert (action["id_column_name"], action["status_column_name"]) == (
        f"{fits}_std_id",
        f"{fits}_std_status",
    ), action
