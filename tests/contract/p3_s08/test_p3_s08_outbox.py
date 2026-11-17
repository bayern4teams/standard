"""P3-S08 contract test T03 and the outbox check (40-phase-3.md P3-S08 item 3; D20a, P0-S05).

T03 uses the crash window of P0-S05 T03 with real processes: `std refdata seed` runs with
`STD_TEST_CRASH_AFTER_REF_COMMIT=1`, so the stdref commit of its event is done and the stdwork
update (`outbox_state.applied_at`) is not. The check must fill `applied_at` and report 1 repaired.
The plan names no exit code for a repaired window, so only the later clean run is checked for 0.
The age rule ("older than 1 hour") is checked with an event made 2 hours ago and one made 5
minutes ago, planted with the test's own SQL.
"""

from __future__ import annotations

import json
from pathlib import Path

from contract.p3_s04.p3_s04_world import rows
from contract.p3_s05.p3_s05_world import merge_world
from p3_s08_world import (
    assert_clean,
    assert_reported,
    check_events,
    crash_window,
    crash_world,
    numbers,
    one_new_event,
    orphan_check,
    plant_outbox_event,
)
from support.containers import PgServer, WorkDb


def test_P3_S08_T03_the_crash_window_is_repaired_and_reported_as_1_repaired(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    with crash_world(refdb, work_db, tmp_path) as (env, ref_url, work_url):
        stuck = crash_window(ref_url, work_url)
        assert len(stuck) == 1, f"events in ref.applied_event with applied_at NULL: {stuck}"
        event_id = stuck[0]

        before = check_events(work_url)
        rc, text = orphan_check(env)
        applied = rows(
            work_url,
            "SELECT applied_at IS NOT NULL FROM work.outbox_state WHERE event_id = %s",
            (event_id,),
        )
        assert applied == [(True,)], (
            f"outbox_state.applied_at of event {event_id} after the check: {applied}"
        )
        assert crash_window(ref_url, work_url) == [], "events still in the crash window"

        _, payload = one_new_event(work_url, before)
        nums = numbers(payload)
        shown = json.dumps(payload, sort_keys=True)[:1500]
        assert 1 in nums, f"the payload ({shown}) does not report 1 repaired (exit {rc})"
        stray = nums - {0, 1, event_id}
        assert not stray, (
            f"the payload ({shown}) holds numbers {sorted(stray)}: expected counts 0 or 1 and the "
            f"repaired event {event_id}"
        )

        # The repair is permanent: the next run finds a clean state.
        before = check_events(work_url)
        rc, text = orphan_check(env)
        assert_clean(work_url, before, rc, text)


def test_P3_S08_T03a_an_event_older_than_1_hour_and_not_applied_is_reported(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    with merge_world(refdb, work_db, tmp_path) as w:
        event_id = plant_outbox_event(w.work_url, "2 hours")
        before = check_events(w.work_url)
        rc, text = orphan_check(w.env)
        assert_reported(
            w.work_url, before, rc, text, {event_id}, "an outbox event 2 hours old, not applied"
        )
        still = rows(
            w.work_url, "SELECT applied_at FROM work.outbox_state WHERE event_id = %s", (event_id,)
        )
        assert still == [(None,)], f"the check applied the event itself: {still}"


def test_P3_S08_T03b_an_event_younger_than_1_hour_and_not_applied_is_not_an_orphan(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    with merge_world(refdb, work_db, tmp_path) as w:
        plant_outbox_event(w.work_url, "5 minutes")
        before = check_events(w.work_url)
        rc, text = orphan_check(w.env)
        assert rc == 0, f"an unapplied event of 5 minutes made the check exit {rc}:\n{text[-1500:]}"
        assert_clean(w.work_url, before, rc, text)
