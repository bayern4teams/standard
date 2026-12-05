"""P3-S07 red team round 1 (evidence/P3-S07/REDTEAM.md): locked tests for F1 to F4.

Plan text (40-phase-3.md P3-S07): "Failures (e.g. the source DB is down) don't roll back the mapping
change. The binding is marked as needing write-back ... retried by the next `std writeback apply
--pending`." Every failure here is injected with something a user or the test owns, never a seam
of the product: a table lock or a trigger that the test creates in its own source database, a
SIGKILL of the command.

F1: a successful propagate must not delete the pending row of a concurrent failed one: the source
ends up written, or the row stays (retrying it must then write).
F2: an open batch (an earlier failure) must not write its old snapshot for a newer mapping change
and report success: the source rows show the current mapping, and the row is cleared only then.
F3: a command killed during propagate leaves a pending row.
F4: `std entity at --date` with no offset (a date only, or a timestamp) is rejected. The plan
named no time zone rule; the owner decision of 2026-11-18 item (10) made it: "Reject it" — a
one-line error asking for an explicit offset, e.g. 2026-11-18T10:00+01:00 (the same decision the
T04D/T04E/T04F tests of test_p3_s07_pit.py pin; these two keep the red-team F4 slot and additionally
show that the answer for an explicit offset is unchanged).
"""

from __future__ import annotations

import os
import signal
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from contract.p3_s04.p3_s04_world import rows
from p1_s04_world import pg_run
from p1_s09_world import connect
from p3_s07_world import (
    Prop,
    current_entities,
    entity_at,
    ints_in,
    merge,
    new_tag,
    pending_rows,
    pg_prop,
    pit_world,
    plant_skill,
    review_change,
    std_ok,
)
from support.cli import run_std
from support.containers import PgServer, WorkDb

RESOLVED = "resolved"
NEEDS = (None, "needs_review")
WAIT_S = 120

FAIL_FUNCTION = (
    "CREATE FUNCTION public.rt_fail() RETURNS trigger LANGUAGE plpgsql AS "
    "$$ BEGIN RAISE EXCEPTION 'injected failure of the test'; END $$"
)
FAIL_TRIGGER = (
    "CREATE TRIGGER rt_fail BEFORE UPDATE ON public.t "
    "FOR EACH ROW EXECUTE FUNCTION public.rt_fail()"
)


def fail_updates(p: Prop) -> None:
    """Every UPDATE of a source row fails, as a broken source would."""
    pg_run(p.source, [FAIL_FUNCTION, FAIL_TRIGGER])


def heal(p: Prop) -> None:
    pg_run(p.source, ["DROP TRIGGER rt_fail ON public.t"])


def open_batches(p: Prop) -> list[tuple[Any, ...]]:
    return rows(
        p.work_url,
        "SELECT batch_id, status FROM work.write_batch WHERE status <> 'done' ORDER BY 1",
    )


def wait_blocked_update(p: Prop) -> None:
    """Wait until a write-back UPDATE of the source waits for a lock (the test holds it)."""
    deadline = time.monotonic() + WAIT_S
    while time.monotonic() < deadline:
        time.sleep(1)
        with connect(p.source, autocommit=True) as conn:
            (n,) = conn.execute(
                "SELECT count(*) FROM pg_stat_activity "
                "WHERE wait_event_type = 'Lock' AND query ILIKE '%UPDATE%' "
                "AND pid <> pg_backend_pid()"
            ).fetchone()  # type: ignore[misc]
        if n:
            return
    raise AssertionError(f"no write-back UPDATE waited for the source lock after {WAIT_S} s")


def in_thread(result: dict[str, Any], key: str, p: Prop, a: int, b: int) -> threading.Thread:
    t = threading.Thread(target=lambda: result.__setitem__(key, merge(p.env, a, b)))
    t.start()
    return t


def kill_commands_of(p: Prop) -> int:
    """SIGKILL every process whose working directory is the world's folder (`uv` and `std`)."""
    killed = 0
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit() or int(entry.name) == os.getpid():
            continue
        try:
            if os.readlink(entry / "cwd") == str(p.env.parent):
                os.kill(int(entry.name), signal.SIGKILL)
                killed += 1
        except OSError:  # the process ended meanwhile, or is not ours
            continue
    return killed


# --------------------------------------------------------------------------- F1


def test_P3_S07_RT1_F1_a_successful_propagate_does_not_delete_the_pending_row_of_a_concurrent_one(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    tag = new_tag()
    values = [f"{tag} a1", f"{tag} a1", f"{tag} b1", f"{tag} c1", f"{tag} c1", f"{tag} d1"]
    with pg_prop(refdb, src_pg, work_db, tmp_path, tag, values) as p:
        a, b = p.plant(f"{tag} a1"), p.plant(f"{tag} b1")
        c, d = p.plant(f"{tag} c1"), p.plant(f"{tag} d1")
        p.run()
        p.apply()
        assert p.state() == {
            1: (a, RESOLVED), 2: (a, RESOLVED), 3: (b, RESOLVED),
            4: (c, RESOLVED), 5: (c, RESOLVED), 6: (d, RESOLVED),
        }, f"rows before the merges: {p.state()}"  # fmt: skip

        result: dict[str, Any] = {}
        blocker = connect(p.source)
        blocker.execute("LOCK TABLE public.t IN SHARE MODE")  # the UPDATE of a write-back waits
        try:
            first = in_thread(result, "m1", p, a, b)  # M1: A into B, its write-back waits
            wait_blocked_update(p)
            second = in_thread(result, "m2", p, c, d)  # M2: C into D, while M1 writes
            second.join(60)  # M2 fails at once now, or waits for M1: both are fine
        finally:
            blocker.rollback()
            blocker.close()
        first.join(WAIT_S * 3)
        second.join(WAIT_S * 3)
        assert result["m1"][0] == 0 and result["m2"][0] == 0, f"merges: {result}"

        want = {
            1: (b, RESOLVED), 2: (b, RESOLVED), 3: (b, RESOLVED),
            4: (d, RESOLVED), 5: (d, RESOLVED), 6: (d, RESOLVED),
        }  # fmt: skip
        assert current_entities(p.work_url, p.binding_id) == {
            f"{tag} a1": b, f"{tag} b1": b, f"{tag} c1": d, f"{tag} d1": d,
        }, "the mapping changes were not both made"  # fmt: skip
        got, waiting = p.state(), pending_rows(p.work_url)
        assert got == want or waiting, (
            f"the source shows {got}, the mapping says {want}, and work.writeback_pending is "
            f"empty: nothing will ever write the rest"
        )
        if got != want:  # the row stayed: retrying it must write
            std_ok(p.env, "writeback", "apply", "--pending")
            assert p.state() == want, f"rows after `--pending`: {p.state()}, expected {want}"
            assert pending_rows(p.work_url) == [], f"still pending: {pending_rows(p.work_url)}"


# --------------------------------------------------------------------------- F2


def chain_world_values(tag: str) -> list[str]:
    return [f"{tag} alpha", f"{tag} alpha", f"{tag} beta", f"{tag} gamma", f"{tag} stray"]


def test_P3_S07_RT1_F2_a_resumed_batch_does_not_write_the_old_mapping_and_report_success(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    tag = new_tag()
    with pg_prop(refdb, src_pg, work_db, tmp_path, tag, chain_world_values(tag)) as p:
        a, b, c = p.plant(f"{tag} alpha"), p.plant(f"{tag} beta"), p.plant(f"{tag} gamma")
        p.run()
        p.apply()
        fail_updates(p)
        code, printed = merge(p.env, a, b)  # A into B: the write-back fails, a batch stays open
        assert code == 0, f"`std entity merge` exited {code}:\n{printed[-1500:]}"
        assert [r[0] for r in pending_rows(p.work_url)] == [p.binding_id], "setup: no pending row"
        assert open_batches(p), "setup: the failed write-back left no open batch"
        heal(p)

        code, printed = merge(p.env, b, c)  # B into C: now every value of A and B maps to C

        assert code == 0, f"`std entity merge` exited {code}:\n{printed[-1500:]}"
        want = {i: (c, RESOLVED) for i in (1, 2, 3, 4)} | {5: NEEDS}
        assert p.state() == want, (
            f"rows after the second merge: {p.state()}, expected {want} (the mapping says C; the "
            f"output was: {printed[-500:]})"
        )
        assert pending_rows(p.work_url) == [], (
            f"pending after a true write: {pending_rows(p.work_url)}"
        )


def test_P3_S07_RT1_F2_pending_after_two_failed_changes_writes_the_current_mapping(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    tag = new_tag()
    with pg_prop(refdb, src_pg, work_db, tmp_path, tag, chain_world_values(tag)) as p:
        a, b, c = p.plant(f"{tag} alpha"), p.plant(f"{tag} beta"), p.plant(f"{tag} gamma")
        p.run()
        p.apply()
        fail_updates(p)
        for old, new in ((a, b), (b, c)):  # both write-backs fail; the second change is newer
            code, printed = merge(p.env, old, new)
            assert code == 0, f"`std entity merge` exited {code}:\n{printed[-1500:]}"
        assert [r[0] for r in pending_rows(p.work_url)] == [p.binding_id], "setup: no pending row"
        assert p.state()[1] == (a, RESOLVED), f"setup: the source changed: {p.state()}"
        heal(p)

        std_ok(p.env, "writeback", "apply", "--pending")

        want = {i: (c, RESOLVED) for i in (1, 2, 3, 4)} | {5: NEEDS}
        assert p.state() == want, f"rows after `--pending`: {p.state()}, expected {want}"
        assert pending_rows(p.work_url) == [], f"still pending: {pending_rows(p.work_url)}"


# --------------------------------------------------------------------------- F3


def test_P3_S07_RT1_F3_a_command_killed_during_propagate_leaves_a_pending_row(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    tag = new_tag()
    with pg_prop(refdb, src_pg, work_db, tmp_path, tag, chain_world_values(tag)) as p:
        a, b, c = p.plant(f"{tag} alpha"), p.plant(f"{tag} beta"), p.plant(f"{tag} gamma")
        p.run()
        p.apply()

        result: dict[str, Any] = {}
        blocker = connect(p.source)
        blocker.execute("LOCK TABLE public.t IN SHARE MODE")  # the UPDATE of the write-back waits
        try:
            t = in_thread(result, "m", p, a, b)
            wait_blocked_update(p)
            killed = kill_commands_of(p)  # SIGKILL: no `except`, no `finally` runs
        finally:
            blocker.rollback()
            blocker.close()
        t.join(WAIT_S)
        assert killed, "no command process found to kill"
        time.sleep(3)  # the source's backend of the killed command ends

        assert current_entities(p.work_url, p.binding_id) == {
            f"{tag} alpha": b, f"{tag} beta": b, f"{tag} gamma": c, f"{tag} stray": None,
        }, "setup: the mapping change was not committed before the write-back"  # fmt: skip
        assert p.state()[1] == (a, RESOLVED), f"setup: the source was written: {p.state()}"
        found = pending_rows(p.work_url)
        assert [r[0] for r in found] == [p.binding_id], (
            f"work.writeback_pending after a command killed during write-back: {found}; the "
            "binding must be marked as needing write-back"
        )
        std_ok(p.env, "writeback", "apply", "--pending")
        want = {i: (b, RESOLVED) for i in (1, 2, 3)} | {4: (c, RESOLVED), 5: NEEDS}
        assert p.state() == want, f"rows after `--pending`: {p.state()}, expected {want}"
        assert pending_rows(p.work_url) == [], f"still pending: {pending_rows(p.work_url)}"


# --------------------------------------------------------------------------- F4


def at_text(env: Path, binding_id: int, value: str, date: str) -> tuple[int, str, str]:
    r = run_std(
        ["entity", "at", "--binding", str(binding_id), "--value", value, "--date", date], env
    )
    return r.returncode, r.stdout or "", r.stderr or ""


def f4_world_answers(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, naive: bool
) -> tuple[str, int, str, str, Any, int, int]:
    """Ask `std entity at` for a date two days ahead (the same day in every zone, after every
    mapping), without an offset. Returns (the --date text, exit code, stdout, stderr, the answer for
    an explicit offset, E1, E2)."""
    tag = new_tag()
    first = f"{tag} first"
    with pit_world(refdb, src_pg, work_db, tmp_path, [first]) as w:
        e1 = plant_skill(w.ref_url, f"{tag} one", first)
        e2 = plant_skill(w.ref_url, f"{tag} two")
        std_ok(w.env, "run", "--binding", str(w.binding_id))
        (found,) = rows(
            w.work_url,
            "SELECT value_id FROM work.observed_value WHERE binding_id = %s",
            (w.binding_id,),
        )
        review_change(w.work_url, int(found[0]), e2)  # closes the run's mapping: a closed row
        day = (datetime.now(UTC) + timedelta(days=2)).date()
        text = f"{day.isoformat()}T12:30:00" if naive else day.isoformat()
        noon = datetime(day.year, day.month, day.day, 12, tzinfo=UTC)
        explicit = entity_at(w.env, w.binding_id, first, noon)
        code, out, err = at_text(w.env, w.binding_id, first, text)
    return text, code, out, err, explicit, e1, e2


EXAMPLE_WITH_OFFSET = "2026-11-18T10:00+01:00"  # the example form the decision names


def test_P3_S07_RT1_F4_entity_at_with_a_date_only_is_rejected(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    """Was `test_P3_S07_RT1_F4_entity_at_with_a_date_only_answers`, which pinned the behavior the
    owner decision 2026-11-18 item (10) rejected."""
    text, code, out, err, explicit, e1, e2 = f4_world_answers(
        refdb, src_pg, work_db, tmp_path, naive=False
    )
    assert code != 0 and "Traceback" not in err, (
        f"`std entity at --date {text}` exited {code} (the owner decision 2026-11-18 item 10 "
        f"rejects a date without an offset):\n{(out + err)[-1500:]}"
    )
    lines = [ln for ln in err.splitlines() if ln.strip()]
    assert len(lines) == 1, f"expected ONE stderr line, got {len(lines)}: {lines}"
    assert EXAMPLE_WITH_OFFSET in lines[0] and "offset" in lines[0].lower(), (
        f"the error must ask for an explicit offset and show the example "
        f"{EXAMPLE_WITH_OFFSET!r}: {lines[0]!r}"
    )
    assert not out.strip(), f"a rejected call must print no answer document: {out[:200]!r}"
    assert e2 in ints_in(explicit) and e1 not in ints_in(explicit), (
        f"the answer for the same instant with an explicit offset must not change: {explicit}"
    )


def test_P3_S07_RT1_F4_entity_at_with_a_timestamp_without_an_offset_is_rejected(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    """Was `..._without_an_offset_answers` (owner decision 2026-11-18 item (10))."""
    text, code, out, err, explicit, e1, e2 = f4_world_answers(
        refdb, src_pg, work_db, tmp_path, naive=True
    )
    assert code != 0 and "Traceback" not in err, (
        f"`std entity at --date {text}` exited {code} (the owner decision 2026-11-18 item 10 "
        f"rejects a date without an offset):\n{(out + err)[-1500:]}"
    )
    lines = [ln for ln in err.splitlines() if ln.strip()]
    assert len(lines) == 1, f"expected ONE stderr line, got {len(lines)}: {lines}"
    assert EXAMPLE_WITH_OFFSET in lines[0] and "offset" in lines[0].lower(), (
        f"the error must ask for an explicit offset and show the example "
        f"{EXAMPLE_WITH_OFFSET!r}: {lines[0]!r}"
    )
    assert not out.strip(), f"a rejected call must print no answer document: {out[:200]!r}"
    assert e2 in ints_in(explicit) and e1 not in ints_in(explicit), (
        f"the answer for the same instant with an explicit offset must not change: {explicit}"
    )
