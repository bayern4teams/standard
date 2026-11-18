"""P1-S04 mutation tests (03 §6, #143; owner decision 2026-11-18): the M tests of
`bindings/actions.py`. T04 of the contract table is the only locked M test; these T9nn tests
call the module's functions in the test process, so mutmut's stats see which test reaches which
function, and pin every documented behaviour of 20-phase-1.md P1-S04:

- `require_write_mode`: the Mode R guard ("database <name> is read-only (mode R); results stay
  in stdwork"), an unconfirmed mode, and the allowed set (T901).
- `in_place_reason`: the five conditions of in-place correction, in the order of the plan (T902).
- `suggest`: `add_id_columns`, the names of `std_column_names`, `in_place_correction` with its
  reason, the stored event, and a confirmed action that stays (T903).
- `confirm_action`, `confirm_write_mode`: owner-only, typed confirmation, `action.confirm` and
  `writemode.confirm` (T904, T905); they need a terminal, so each runs in a child of a
  pseudo-terminal (`owner_call`) that is a fork of the test process and runs the same code.
- `detect_write_mode` on PostgreSQL (T906) and ClickHouse (T907): `W` only if every bound table
  allows adding columns (and, on ClickHouse, the grants on `std`); no bound table gives `D`; a
  rejected binding is not bound.

Expected values come from the plan, from the column and table names a test creates, and from the
rights a test grants (L2). The work state is seeded with the test's own SQL as `std_admin`.
"""

from __future__ import annotations

import os
import pty
import select
import signal
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import psycopg
import pytest
from p1_s04_world import (
    MODE_R,
    NO_KEY,
    TOO_LONG,
    TYPE_EXACTLY,
    ch_logins,
    ch_run,
    ch_skills_table,
    ch_source,
    chq,
    column_action,
    events,
    pg_logins,
    pg_run,
    pg_source,
    source_db,
)
from psycopg.rows import dict_row
from support import gen
from support.containers import ChServer, PgServer, WorkDb

from standard.bindings.actions import (
    WriteModeError,
    confirm_action,
    confirm_write_mode,
    detect_write_mode,
    in_place_reason,
    require_write_mode,
    suggest,
)
from standard.bindings.confirm import BindingError
from standard.config import Settings
from standard.vocab import OwnerOnlyError

NOT_CONFIRMED = (
    "database {db} has no confirmed write mode that allows this. Fix: the owner runs "
    "`std writemode detect --db {db}` and `std writemode confirm --db {db} --mode D|W` in a "
    "terminal"
)
NO_DB = (
    "no input database '{name}'. Fix: add the SRC_{upper}_* block to .env, then run "
    "`std profile run --db {name}` and `std bindings suggest --db {name}`"
)
DETECTED = (
    "{name}: write mode {mode} detected (the owner sets the mode with `std writemode confirm`)"
)
NO_ACTOR = "std {what} confirm needs --actor NAME. Fix: pass your name"
OWNER = "alice"
CALL_TIMEOUT_S = 120


# --------------------------------------------------------------------------- helpers


def make_settings(work: WorkDb, **blocks: dict[str, Any]) -> Settings:
    """Settings for `work` and the source blocks `SRC_<NAME>_*` given as `name={field: value}`."""
    keys = {f"src_{name}_{k}": v for name, block in blocks.items() for k, v in block.items()}
    return Settings(
        _env_file=None,
        std_admin_url=work.server.admin_url("postgres"),
        std_ref_url=work.server.app_url("stdref"),
        std_work_url=work.app_url(),
        **keys,
    )


def dummy_block() -> dict[str, Any]:
    """A block no test connects to."""
    return {
        "kind": "postgres",
        "host": "127.0.0.1",
        "port": 1,
        "database": "x",
        "user": "u",
        "password": gen.secret(),
    }


def admin(work: WorkDb) -> psycopg.Connection[dict[str, Any]]:
    return psycopg.connect(work.admin_url(), autocommit=True, row_factory=dict_row)


def add_db(
    work: WorkDb,
    name: str,
    kind: str = "postgres",
    *,
    detected: str | None = None,
    mode: str | None = None,
) -> int:
    with admin(work) as conn:
        row = conn.execute(
            "INSERT INTO work.source_db (name, kind, env_prefix, write_mode_detected, write_mode) "
            "VALUES (%s, %s, %s, %s, %s) RETURNING db_id",
            [name, kind, f"SRC_{name.upper()}_", detected, mode],
        ).fetchone()
    assert row is not None
    db_id: int = row["db_id"]
    return db_id


def add_binding(
    work: WorkDb,
    db_id: int,
    table: str,
    column: str,
    *,
    schema: str = "public",
    status: str = "confirmed",
    fmt: str = "atomic",
    dtype: str = "text",
    key: tuple[str, ...] | None = ("id",),
) -> int:
    """A binding row of the test's own making (with the event the table requires)."""
    with admin(work) as conn:
        event = conn.execute(
            "INSERT INTO work.decision_event (actor, actor_type, action, subject_kind, subject_id) "
            "VALUES ('seed', 'human', 'binding.confirm', 'binding', '0') RETURNING event_id"
        ).fetchone()
        assert event is not None
        row = conn.execute(
            "INSERT INTO work.source_binding (db_id, schema_name, table_name, column_name, "
            "data_type, entity_type, value_format, row_key, status, event_id) "
            "VALUES (%s, %s, %s, %s, %s, 'skill', %s, %s, %s, %s) RETURNING binding_id",
            [db_id, schema, table, column, dtype, fmt, list(key) if key else None, status]
            + [event["event_id"]],
        ).fetchone()
    assert row is not None
    binding_id: int = row["binding_id"]
    return binding_id


def set_binding_status(work: WorkDb, binding_id: int, status: str) -> None:
    with admin(work) as conn:
        conn.execute(
            "UPDATE work.source_binding SET status = %s WHERE binding_id = %s", [status, binding_id]
        )


def event_ids(work: WorkDb, action: str, subject: int) -> list[int]:
    ids: list[int] = [
        e["event_id"] for e in events(work, action) if e["subject_id"] == str(subject)
    ]
    return ids


@dataclass
class Outcome:
    ok: bool  # the function returned
    name: str  # the exception class when it did not
    text: str  # the return value, or the exception message
    printed: str  # everything the child printed on its terminal


def owner_call(
    fn: Callable[[], str], expected: str | None = None, *, answer: str | None = None
) -> Outcome:
    """Run `fn` in a child of a pseudo-terminal: a fork of this process, so it runs the same code
    (the mutant under test) with a terminal as stdin and stdout, as `require_owner` (02 §4) needs.
    The helper types `answer` (default: `expected`) once the child has printed
    `type exactly: <expected>`; any other printed confirmation, or one when `expected` is None,
    is never typed and ends the child."""
    pid, fd = pty.fork()
    if pid == 0:  # the child: pytest's capture replaced sys.std*, the pty is fd 0, 1 and 2
        status = 2
        try:
            sys.stdin = open(0, closefd=False)  # noqa: SIM115
            sys.stdout = open(1, "w", closefd=False)  # noqa: SIM115
            sys.stderr = open(2, "w", closefd=False)  # noqa: SIM115
            try:
                print("RESULT:" + fn(), flush=True)
                status = 0
            except Exception as exc:
                print(f"RAISED:{type(exc).__name__}:{exc}", flush=True)
                status = 1
        finally:
            os._exit(status)
    buf = b""
    typed = False
    deadline = time.monotonic() + CALL_TIMEOUT_S
    while time.monotonic() < deadline:
        ready, _, _ = select.select([fd], [], [], 0.5)
        if not ready:
            continue
        try:
            chunk = os.read(fd, 65536)
        except OSError:  # EIO: the child exited and closed the terminal
            break
        if not chunk:
            break
        buf += chunk
        if typed:
            continue
        shown = TYPE_EXACTLY.findall(buf.decode("utf-8", "replace"))
        if expected is not None and expected in shown:
            os.write(fd, ((answer if answer is not None else expected) + "\n").encode())
            typed = True
        elif shown:
            os.kill(pid, signal.SIGKILL)
            break
    else:
        os.kill(pid, signal.SIGKILL)
    os.waitpid(pid, 0)
    os.close(fd)
    printed = buf.decode("utf-8", "replace").replace("\r", "")
    for line in reversed(printed.splitlines()):
        if line.startswith("RESULT:"):
            return Outcome(True, "", line[len("RESULT:") :], printed)
        if line.startswith("RAISED:"):
            _, name, text = line.split(":", 2)
            return Outcome(False, name, text, printed)
    return Outcome(False, "", "", printed)


def confirm_text(binding_id: int, in_place: bool) -> str:
    """What `std actions confirm` makes the owner type (20-phase-1.md P1-S04, progress.md 2)."""
    return f"confirm action {binding_id} add-id-columns" + (" in-place" if in_place else "")


# --------------------------------------------------------------------------- T901 require


def test_P1_S04_T901_require_write_mode_follows_the_confirmed_mode_of_the_named_database(
    refdb: PgServer, work_db: WorkDb
) -> None:
    """Mode R raises with the plan's message; D and W pass when allowed; an unconfirmed or
    unknown database raises with the fix; the check reads the row of the named database."""
    settings = make_settings(work_db)
    for name, mode in (("dbd", "D"), ("dbw", "W"), ("dbr", "R"), ("dbn", None)):
        add_db(work_db, name, mode=mode)

    require_write_mode(settings, "dbd", {"D", "W"})
    require_write_mode(settings, "dbw", {"D", "W"})
    require_write_mode(settings, "dbw", {"W"})
    require_write_mode(settings, "dbd", {"D"})
    require_write_mode(settings, "dbr", {"R"})  # a mode in the allowed set always passes

    with pytest.raises(WriteModeError) as r_mode:
        require_write_mode(settings, "dbr", {"D", "W"})
    assert (
        str(r_mode.value)
        == MODE_R.format("dbr")
        == ("database dbr is read-only (mode R); results stay in stdwork")
    )

    for name, allowed in (("dbd", {"W"}), ("dbw", {"D"}), ("dbw", set()), ("dbn", {"D", "W"})):
        with pytest.raises(WriteModeError) as not_allowed:
            require_write_mode(settings, name, allowed)
        assert str(not_allowed.value) == NOT_CONFIRMED.format(db=name), (name, allowed)
    with pytest.raises(WriteModeError) as unknown:
        require_write_mode(settings, "ghost", {"D", "W"})
    assert str(unknown.value) == NOT_CONFIRMED.format(db="ghost")
    with pytest.raises(WriteModeError) as r_other:  # a row of another name does not count
        require_write_mode(settings, "dbr", {"D"})
    assert str(r_other.value) == MODE_R.format("dbr")


# --------------------------------------------------------------------------- T902 in_place_reason

BASE_ROW: dict[str, Any] = {
    "value_format": "atomic",
    "db_kind": "postgres",
    "row_key": ["id"],
    "data_type": "text",
    "column_name": "skills",
}


def reason(**changes: Any) -> str | None:
    return in_place_reason({**BASE_ROW, **changes})


def test_P1_S04_T902_in_place_reason_names_the_first_condition_that_fails() -> None:
    """D16, #128: atomic, PostgreSQL, a row key, a text-like type; the history finds a row again
    by its key, so the bound column must not be part of it."""
    assert reason() is None
    for data_type in ("text", "character varying", "character"):
        assert reason(data_type=data_type) is None, data_type
    assert reason(row_key=["id", "tenant"]) is None
    assert reason(row_key=["id"], column_name="other") is None

    for data_type in ("json", "jsonb", "integer", "ARRAY", "bytea", "text[]", "numeric"):
        assert reason(data_type=data_type) == "not_text", data_type
    for fmt in ("json_array", "delimited", "native_array"):
        assert reason(value_format=fmt) == "not_atomic", fmt
    assert reason(db_kind="clickhouse") == "not_postgres"
    assert reason(row_key=None) == "no_row_key"
    assert reason(row_key=["skills"]) == "bound_column_in_row_key"
    assert reason(row_key=["id", "skills"]) == "bound_column_in_row_key"

    # The order of the plan: atomic, PostgreSQL, key, type.
    assert reason(value_format="json_array", db_kind="clickhouse", row_key=None) == "not_atomic"
    assert reason(db_kind="clickhouse", row_key=None, data_type="integer") == "not_postgres"
    assert reason(row_key=None, data_type="integer") == "no_row_key"
    assert reason(row_key=["skills"], data_type="integer") == "not_text"


# --------------------------------------------------------------------------- T903 suggest

# (table, column, binding fields, reason in_place_correction is false, or None)
SPECS: list[tuple[str, str, dict[str, Any], str | None]] = [
    ("t_text", "skills", {}, None),
    ("t_varchar", "job_titles", {"dtype": "character varying"}, None),
    ("t_char", "tags", {"dtype": "character"}, None),
    ("t_nokey", "skills", {"key": None}, "no_row_key"),
    ("t_json", "skills", {"fmt": "json_array"}, "not_atomic"),
    ("t_int", "skills", {"dtype": "integer"}, "not_text"),
    ("t_inkey", "skills", {"key": ("skills",)}, "bound_column_in_row_key"),
]


def seed_specs(work: WorkDb) -> dict[str, int]:
    """The bindings of SPECS on a PostgreSQL database `pgdb`, plus `t_ch` on a ClickHouse
    database `chdb`; returns binding IDs by table."""
    pg = add_db(work, "pgdb")
    ch = add_db(work, "chdb", "clickhouse")
    ids = {t: add_binding(work, pg, t, c, **kw) for t, c, kw, _ in SPECS}
    ids["t_ch"] = add_binding(work, ch, "t_ch", "skills", dtype="String", key=None)
    return ids


EXPECTED_REASON = {**{t: why for t, _, _, why in SPECS}, "t_ch": "not_postgres"}
COLUMN = {**{t: c for t, c, _, _ in SPECS}, "t_ch": "skills"}


def test_P1_S04_T903_suggest_stores_the_column_action_and_its_event(
    refdb: PgServer, work_db: WorkDb
) -> None:
    settings = make_settings(work_db)
    ids = seed_specs(work_db)
    for table, binding_id in ids.items():
        col, why = COLUMN[table], EXPECTED_REASON[table]
        tail = "in_place_correction=true" if why is None else f"in_place_correction=false ({why})"
        printed = suggest(settings, binding_id)
        assert printed == (
            f"binding {binding_id}: add_id_columns=true, "
            f"columns {col}_std_id and {col}_std_status, {tail}"
        ), table
        row = column_action(work_db, binding_id)
        assert row is not None, table
        assert (row["add_id_columns"], row["in_place_correction"]) == (True, why is None), table
        assert (row["id_column_name"], row["status_column_name"]) == (
            f"{col}_std_id",
            f"{col}_std_status",
        ), table
        assert row["status"] == "suggested", table
        recorded = [
            e for e in events(work_db, "action.suggest") if e["subject_id"] == str(binding_id)
        ]
        assert len(recorded) == 1, (table, recorded)
        event = recorded[0]
        assert (event["actor"], event["actor_type"]) == ("std", "system"), event
        assert event["subject_kind"] == "binding", event
        assert event["payload"] == {"add_id_columns": True, "in_place_correction": why is None}
        assert row["event_id"] == event["event_id"], table
    assert len(events(work_db, "action.suggest")) == len(ids)


def test_P1_S04_T903_suggest_again_updates_a_suggestion_and_keeps_a_confirmed_action(
    refdb: PgServer, work_db: WorkDb
) -> None:
    settings = make_settings(work_db)
    ids = seed_specs(work_db)
    text, varchar = ids["t_text"], ids["t_varchar"]
    suggest(settings, text)
    suggest(settings, varchar)
    first = column_action(work_db, text)
    assert first is not None and first["in_place_correction"] is True

    # The table lost its key: the next suggestion follows the binding and replaces the event.
    with admin(work_db) as conn:
        conn.execute("UPDATE work.source_binding SET row_key = NULL WHERE binding_id = %s", [text])
    printed = suggest(settings, text)
    assert printed.endswith("in_place_correction=false (no_row_key)"), printed
    again = column_action(work_db, text)
    assert again is not None
    assert (again["in_place_correction"], again["status"]) == (False, "suggested"), again
    assert (again["id_column_name"], again["status_column_name"]) == (
        "skills_std_id",
        "skills_std_status",
    )
    ids_now = event_ids(work_db, "action.suggest", text)
    assert len(ids_now) == 2 and again["event_id"] == ids_now[-1] != first["event_id"], again

    # An action the owner confirmed stays as set, with no new event.
    with admin(work_db) as conn:
        conn.execute(
            "UPDATE work.column_action SET status = 'confirmed', in_place_correction = false "
            "WHERE binding_id = %s",
            [varchar],
        )
    before = column_action(work_db, varchar)
    printed = suggest(settings, varchar)
    assert printed == f"binding {varchar}: the column action is already confirmed, left as it is"
    assert column_action(work_db, varchar) == before
    assert len(event_ids(work_db, "action.suggest", varchar)) == 1


def test_P1_S04_T903_suggest_refuses_an_unconfirmed_binding_and_a_name_over_63_bytes(
    refdb: PgServer, work_db: WorkDb
) -> None:
    settings = make_settings(work_db)
    pg = add_db(work_db, "pgdb")
    long_name = "c" * 53  # `_std_status` makes 64 bytes
    cases = {
        "suggested": add_binding(work_db, pg, "t1", "skills", status="suggested"),
        "rejected": add_binding(work_db, pg, "t2", "skills", status="rejected"),
        "long": add_binding(work_db, pg, "t3", long_name),
    }
    for status in ("suggested", "rejected"):
        with pytest.raises(BindingError) as refused:
            suggest(settings, cases[status])
        assert f"binding {cases[status]} is {status}" in str(refused.value), status
    with pytest.raises(BindingError) as too_long:
        suggest(settings, cases["long"])
    assert TOO_LONG in str(too_long.value)
    assert too_long.value.__cause__ is not None
    with pytest.raises(BindingError) as missing:
        suggest(settings, 987654)
    assert "no binding 987654" in str(missing.value)
    for binding_id in cases.values():
        assert column_action(work_db, binding_id) is None
    assert events(work_db, "action.suggest") == []


# --------------------------------------------------------------------------- T904 confirm_action


def test_P1_S04_T904_confirm_action_records_the_owners_choice(
    refdb: PgServer, work_db: WorkDb
) -> None:
    settings = make_settings(work_db)
    ids = seed_specs(work_db)
    for binding_id in ids.values():
        suggest(settings, binding_id)

    def confirm(table: str, in_place: bool, **kw: Any) -> Outcome:
        binding_id = ids[table]
        actor, actor_type = kw.get("actor", OWNER), kw.get("actor_type", "human")
        return owner_call(
            lambda: confirm_action(settings, binding_id, in_place, actor, actor_type),
            kw.get("expected", confirm_text(binding_id, in_place)),
            answer=kw.get("answer"),
        )

    def unchanged(table: str) -> None:
        row = column_action(work_db, ids[table])
        assert row is not None and row["status"] == "suggested", (table, row)
        assert event_ids(work_db, "action.confirm", ids[table]) == [], table

    # In place, on a binding that allows it.
    first = confirm("t_text", True)
    assert (first.ok, first.text) == (
        True,
        f"binding {ids['t_text']}: column action confirmed (in_place_correction=true)",
    ), first
    row = column_action(work_db, ids["t_text"])
    assert row is not None
    assert (row["status"], row["add_id_columns"], row["in_place_correction"]) == (
        "confirmed",
        True,
        True,
    )
    assert (row["id_column_name"], row["status_column_name"]) == (
        "skills_std_id",
        "skills_std_status",
    )
    recorded = events(work_db, "action.confirm")
    assert len(recorded) == 1, recorded
    event = recorded[0]
    assert (event["actor"], event["actor_type"]) == (OWNER, "human"), event
    assert (event["subject_kind"], event["subject_id"]) == ("binding", str(ids["t_text"])), event
    assert event["payload"] == {
        "add_id_columns": True,
        "in_place_correction": True,
        "id_column_name": "skills_std_id",
        "status_column_name": "skills_std_status",
    }
    assert row["event_id"] == event["event_id"], row
    unchanged("t_varchar")  # only the named binding changes

    # Without in-place correction, on a binding that allows it and on one that does not.
    for table, col in (("t_varchar", "job_titles"), ("t_nokey", "skills"), ("t_json", "skills")):
        out = confirm(table, False)
        assert (out.ok, out.text) == (
            True,
            f"binding {ids[table]}: column action confirmed (in_place_correction=false)",
        ), (table, out)
        row = column_action(work_db, ids[table])
        assert row is not None
        assert (row["status"], row["in_place_correction"]) == ("confirmed", False), table
        (event,) = [
            e for e in events(work_db, "action.confirm") if e["subject_id"] == str(ids[table])
        ]
        assert event["payload"] == {
            "add_id_columns": True,
            "in_place_correction": False,
            "id_column_name": f"{col}_std_id",
            "status_column_name": f"{col}_std_status",
        }, table
        assert row["event_id"] == event["event_id"], table


def test_P1_S04_T904_confirm_action_in_place_needs_every_condition(
    refdb: PgServer, work_db: WorkDb
) -> None:
    settings = make_settings(work_db)
    ids = seed_specs(work_db)
    for binding_id in ids.values():
        suggest(settings, binding_id)

    def confirm(table: str, in_place: bool) -> Outcome:
        binding_id = ids[table]
        return owner_call(
            lambda: confirm_action(settings, binding_id, in_place, OWNER, "human"), None
        )

    out = confirm("t_nokey", True)
    assert (out.ok, out.name, out.text) == (False, "BindingError", NO_KEY), out
    for table, why in (
        ("t_json", "not_atomic"),
        ("t_int", "not_text"),
        ("t_inkey", "bound_column_in_row_key"),
        ("t_ch", "not_postgres"),
    ):
        binding_id = ids[table]
        out = confirm(table, True)
        assert (out.ok, out.name, out.text) == (
            False,
            "BindingError",
            f"in-place correction is not possible for binding {binding_id} ({why}). "
            "Fix: confirm without --in-place",
        ), (table, out)
    for table in ("t_nokey", "t_json", "t_int", "t_inkey", "t_ch"):
        row = column_action(work_db, ids[table])
        assert row is not None and row["status"] == "suggested", table
    assert events(work_db, "action.confirm") == []


def test_P1_S04_T904_confirm_action_refuses_what_is_not_ready_or_not_the_owner(
    refdb: PgServer, work_db: WorkDb
) -> None:
    settings = make_settings(work_db)
    ids = seed_specs(work_db)
    pg = add_db(work_db, "pgdb2")
    unconfirmed = add_binding(work_db, pg, "t_new", "skills", status="suggested")
    unsuggested = add_binding(work_db, pg, "t_none", "skills")  # confirmed, never suggested
    suggest(settings, ids["t_text"])
    good = ids["t_text"]

    def call(
        binding_id: int,
        actor: str | None = OWNER,
        actor_type: str | None = "human",
        expected: str | None = None,
        answer: str | None = None,
    ) -> Outcome:
        return owner_call(
            lambda: confirm_action(settings, binding_id, False, actor, actor_type),
            expected,
            answer=answer,
        )

    for actor in (None, ""):
        out = call(good, actor)
        assert (out.ok, out.name, out.text) == (
            False,
            "BindingError",
            NO_ACTOR.format(what="actions"),
        )
    out = call(unconfirmed)
    assert (out.ok, out.name) == (False, "BindingError"), out
    assert f"binding {unconfirmed} is suggested" in out.text, out
    out = call(unsuggested)
    assert (out.ok, out.name, out.text) == (
        False,
        "BindingError",
        f"binding {unsuggested} has no suggested column action. Fix: run "
        f"`std actions suggest --binding {unsuggested}` first",
    ), out

    # Not the owner: no human, or no terminal.
    for actor_type in ("agent", None, "rule"):
        with pytest.raises(OwnerOnlyError):
            confirm_action(settings, good, False, OWNER, actor_type)

    # Another text than the printed one.
    out = call(good, expected=confirm_text(good, False), answer="yes")
    assert (out.ok, out.name) == (False, "BindingError"), out
    assert "not confirmed" in out.text and confirm_text(good, False) in out.text, out
    row = column_action(work_db, good)
    assert row is not None and row["status"] == "suggested"
    assert events(work_db, "action.confirm") == []
    assert column_action(work_db, unsuggested) is None


# ------------------------------------------------------------------------- T905 write mode


def test_P1_S04_T905_confirm_write_mode_sets_the_mode_and_records_the_event(
    refdb: PgServer, work_db: WorkDb
) -> None:
    settings = make_settings(work_db, wma=dummy_block(), wmb=dummy_block())
    add_db(work_db, "wma", detected="W")
    add_db(work_db, "wmb")

    def confirm(name: str, mode: str | None, **kw: Any) -> Outcome:
        actor = kw.get("actor", OWNER)
        expected = None if mode is None else f"confirm writemode {name} {mode}"
        return owner_call(
            lambda: confirm_write_mode(settings, name, mode, actor, kw.get("actor_type", "human")),
            kw.get("expected", expected),
            answer=kw.get("answer"),
        )

    for mode in ("D", "W", "R"):
        out = confirm("wma", mode)
        assert (out.ok, out.text) == (True, f"wma: write mode {mode} confirmed"), out
        row = source_db(work_db, "wma")
        assert (row["write_mode"], row["write_mode_detected"]) == (mode, "W"), row
        last = events(work_db, "writemode.confirm")[-1]
        assert (last["actor"], last["actor_type"]) == (OWNER, "human"), last
        assert (last["subject_kind"], last["subject_id"]) == ("source_db", "wma"), last
        assert last["payload"] == {"mode": mode, "detected": "W"}, last
        assert row["write_mode_event_id"] == last["event_id"], row
    assert len(events(work_db, "writemode.confirm")) == 3
    other = source_db(work_db, "wmb")  # the other database stays as it was
    assert (other["write_mode"], other["write_mode_event_id"]) == (None, None), other

    out = confirm("wmb", "D")
    assert out.ok, out
    last = events(work_db, "writemode.confirm")[-1]
    assert last["payload"] == {"mode": "D", "detected": None}, last
    assert source_db(work_db, "wmb")["write_mode"] == "D"
    assert source_db(work_db, "wma")["write_mode"] == "R"  # still the last choice
    count = len(events(work_db, "writemode.confirm"))

    for bad in (None, "X", "d", "", "DW", "r"):
        out = confirm("wma", bad)
        assert (out.ok, out.name, out.text) == (
            False,
            "BindingError",
            "--mode must be one of D, W, R. Fix: pass --mode D, W or R",
        ), (bad, out)
    for actor in (None, ""):
        out = confirm("wma", "D", actor=actor)
        assert (out.ok, out.name, out.text) == (
            False,
            "BindingError",
            NO_ACTOR.format(what="writemode"),
        ), (actor, out)
    out = confirm("wma", "D", expected="confirm writemode wma D", answer="yes")
    assert (out.ok, out.name) == (False, "BindingError"), out
    assert "not confirmed" in out.text and "confirm writemode wma D" in out.text, out
    out = confirm("ghost", "D", expected="confirm writemode ghost D")
    assert (out.ok, out.name, out.text) == (
        False,
        "BindingError",
        NO_DB.format(name="ghost", upper="GHOST"),
    ), out
    with pytest.raises(OwnerOnlyError):
        confirm_write_mode(settings, "wma", "D", OWNER, "agent")
    assert source_db(work_db, "wma")["write_mode"] == "R"
    assert len(events(work_db, "writemode.confirm")) == count


def test_P1_S04_T905_detect_names_the_database_it_cannot_find(
    refdb: PgServer, work_db: WorkDb
) -> None:
    """A database needs both its row in stdwork and its block in `.env`."""
    add_db(work_db, "onlywork")
    settings = make_settings(work_db, onlyenv=dummy_block())
    for name in ("ghost", "onlywork", "onlyenv"):
        with pytest.raises(BindingError) as err:
            detect_write_mode(settings, name)
        assert str(err.value) == NO_DB.format(name=name, upper=name.upper()), name
    with pytest.raises(BindingError):
        confirm_write_mode(settings, "onlywork", "D", OWNER, "agent")  # owner-only first


# --------------------------------------------------------------------------- T906 PostgreSQL


def test_P1_S04_T906_detect_write_mode_postgres_needs_every_bound_table_owned(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb
) -> None:
    with pg_logins(src_pg, 1) as [(user, password)], pg_source(src_pg, [(user, password)]) as db:
        pg_run(
            db,
            [
                "CREATE SCHEMA app_data",
                f'GRANT USAGE ON SCHEMA app_data TO "{user}"',
                *(
                    f"CREATE TABLE app_data.{t} (id int PRIMARY KEY, a text, b text)"
                    for t in ("t_one", "t_two", "t_read")
                ),
                f'ALTER TABLE app_data.t_one OWNER TO "{user}"',
                f'ALTER TABLE app_data.t_two OWNER TO "{user}"',
                f'GRANT SELECT ON app_data.t_read TO "{user}"',
            ],
        )
        block = {
            "kind": "postgres",
            "host": db.host,
            "port": db.port,
            "database": db.database,
            "user": user,
            "password": password,
        }
        settings = make_settings(work_db, mutpg=block, mutother=dummy_block())
        pg_id = add_db(work_db, "mutpg")
        other_id = add_db(work_db, "mutother")

        def detected(expected: str, step: str) -> None:
            printed = detect_write_mode(settings, "mutpg")
            assert printed == DETECTED.format(name="mutpg", mode=expected), step
            row = source_db(work_db, "mutpg")
            assert row["write_mode_detected"] == expected, (step, row)
            assert row["write_mode"] is None, (step, row)  # detection never sets the mode
            assert source_db(work_db, "mutother")["write_mode_detected"] is None, step
            assert events(work_db, "writemode.confirm") == []

        detected("D", "no bound table: nothing shows the user may write")
        add_binding(work_db, pg_id, "t_one", "a", schema="app_data")
        detected("W", "the only bound table is owned")
        add_binding(work_db, pg_id, "t_one", "b", schema="app_data")
        detected("W", "two bindings of one table")
        add_binding(work_db, pg_id, "t_two", "a", schema="app_data")
        detected("W", "two owned tables")
        read = add_binding(work_db, pg_id, "t_read", "a", schema="app_data")
        detected("D", "one table that is only readable")
        set_binding_status(work_db, read, "rejected")
        detected("W", "a rejected binding does not count as bound")
        set_binding_status(work_db, read, "suggested")
        detected("D", "a suggested binding counts")
        set_binding_status(work_db, read, "rejected")
        add_binding(work_db, other_id, "ghost", "a", schema="nowhere")
        detected("W", "the bindings of another database do not count")


# --------------------------------------------------------------------------- T907 ClickHouse


def test_P1_S04_T907_detect_write_mode_clickhouse_needs_all_three_grants(
    refdb: PgServer, src_ch: ChServer, work_db: WorkDb, rng: Any
) -> None:
    with ch_source(src_ch) as db, ch_logins(src_ch, 5) as logins:
        ch_skills_table(db, rng)
        d = chq(db.database)
        ch_run(
            src_ch,
            [f"CREATE TABLE {d}.u (id UInt64, skills String) ENGINE = MergeTree ORDER BY id"],
        )
        alter_t = f"GRANT ALTER ADD COLUMN ON {d}.t TO {{u}}"
        alter_u = f"GRANT ALTER ADD COLUMN ON {d}.u TO {{u}}"
        dictionary = "GRANT CREATE DICTIONARY ON std.* TO {u}"
        table = "GRANT CREATE TABLE ON std.* TO {u}"
        plans = {
            "full": [alter_t, alter_u, dictionary, table],
            "one_alter": [alter_t, dictionary, table],
            "no_dict": [alter_t, alter_u, table],
            "no_table": [alter_t, alter_u, dictionary],
            "read_only": [],
        }
        users: dict[str, tuple[str, str]] = {}
        for (name, grants), (user, password) in zip(plans.items(), logins, strict=True):
            users[name] = (user, password)
            ch_run(
                src_ch,
                [g.format(u=chq(user)) for g in [f"GRANT SELECT ON {d}.* TO {{u}}", *grants]],
            )

        def settings_of(name: str) -> Settings:
            user, password = users[name]
            block = {
                "kind": "clickhouse",
                "host": src_ch.host,
                "port": src_ch.port,
                "database": db.database,
                "user": user,
                "password": password,
            }
            return make_settings(work_db, mutch=block)

        ch_id = add_db(work_db, "mutch", "clickhouse")
        add_binding(work_db, ch_id, "t", "skills", schema=db.database, dtype="String", key=None)
        bound_u = add_binding(
            work_db, ch_id, "u", "skills", schema=db.database, dtype="String", key=None
        )

        def detected(user_name: str, expected: str) -> None:
            printed = detect_write_mode(settings_of(user_name), "mutch")
            assert printed == DETECTED.format(name="mutch", mode=expected), user_name
            row = source_db(work_db, "mutch")
            assert (row["write_mode_detected"], row["write_mode"]) == (expected, None), user_name

        detected("full", "W")
        for name in ("one_alter", "no_dict", "no_table", "read_only"):
            detected(name, "D")
        detected("full", "W")  # the stored value follows the latest detection
        set_binding_status(work_db, bound_u, "rejected")
        detected("one_alter", "W")  # only `t` is bound now
        detected("no_dict", "W")
        detected("read_only", "D")
