"""P3-S10 contract test T01, marker `review` (40-phase-3.md P3-S10, the phase-3 exit; X3.1): a real
`std release daily` for one quarterly source (cip2020) is forced by a generated new version folder
in the real file format, then a full diff, impact and apply, and the assertion of P3-S04 T01 holds:
the apply changes 0 mappings, and every mapping created by the decisions afterwards has a
`review.approve` or `review.reject` event, exactly one per affected value.

The world is `p3_s10_world.daily_world`. Outcomes are read with the test's own SQL and REST calls
(D1); expected values come from the plan and the planted input (L2). What the plan does not say is
in the docstring of `p3_s10_world.py` and evidence/P3-S10/progress.md.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from contract.p0_s07.p0_s07_refdata import release_row
from contract.p1_s13.p1_s13_world import Rest
from contract.p3_s01.p3_s01_world import work_conn
from contract.p3_s02.p3_s02_world import CIP, diff_ok, diff_rows, listed
from contract.p3_s03.p3_s03_world import CIP_V1, CIP_V2, impact_ok, read_items
from contract.p3_s04.p3_s04_world import (
    ACCEPT,
    AFFECTED,
    ITEM_A,
    ITEM_B,
    REVIEW_ACTIONS,
    TOUCHING,
    Applied,
    add_argilla,
    apply_ok,
    event_action,
    mapping_rows,
    review_events,
)
from p3_s10_world import SEAM, argilla_ready, daily_world
from support.cli import run_std
from support.containers import PgServer, WorkDb


@pytest.mark.review
def test_P3_S10_T01_x3_1_a_daily_release_import_changes_no_mapping_without_a_decision_event(
    request: pytest.FixtureRequest, refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    svc = argilla_ready(request)
    with daily_world(refdb, work_db, tmp_path) as w:
        assert release_row(w.ref_url, CIP, CIP_V2) is None, "CIP v2 is loaded before the job ran"
        snapshot = mapping_rows(work_db)
        assert snapshot, "no planted mapping"

        # the daily job: the new folder is found on disk, loaded, never downloaded
        daily = run_std(["release", "daily"], w.env, extra_env={SEAM: w.remote.url()})
        text = (daily.stdout or "") + (daily.stderr or "")
        assert daily.returncode == 0, (
            f"`std release daily` exited {daily.returncode}:\n{text[-2000:]}"
        )
        row = release_row(w.ref_url, CIP, CIP_V2)
        assert row is not None and row["status"] == "validated", (
            f"after the daily job CIP {CIP_V2} is {row}, expected a loaded release that waits for "
            f"apply (status validated)\n{text[-1500:]}"
        )
        assert w.remote.count("GET") == 0, f"the job downloaded: {w.remote.hits}"
        folders = sorted(p.name for p in (w.data_dir / "releases" / CIP).iterdir())
        assert folders == [CIP_V1, CIP_V2], f"release folders of {CIP} after the job: {folders}"
        with work_conn(work_db) as conn:
            checks = conn.execute(
                "SELECT count(*) FROM work.release_check WHERE source = 'cip2020' "
                "AND checked_at > now() - interval '1 hour'"
            ).fetchone()
        assert checks is not None and checks[0] >= 1, "the job recorded no release_check row"
        assert mapping_rows(work_db) == snapshot, "the daily job changed a value_mapping row"

        # a full diff and impact
        diff_ok(w.env, CIP, CIP_V2)
        found = listed(diff_rows(w.ref_url, CIP, CIP_V2))
        assert found == TOUCHING.diff, f"the release diffs to {found}, planned {TOUCHING.diff}"
        impact_ok(w.env, CIP, CIP_V2)
        items = read_items(work_db, row["release_id"])
        assert set(items) == set(TOUCHING.touching), (
            f"`std release impact` made items {sorted(items)}, planned {sorted(TOUCHING.touching)}"
        )

        # apply, then the assertion of P3-S04 T01
        add_argilla(w.env, svc)
        apply_ok(w.env, CIP, CIP_V2)
        after_apply = mapping_rows(work_db)
        assert after_apply == snapshot, (
            f"right after the apply the value_mapping rows differ from the snapshot: "
            f"{len(snapshot)} rows before, {len(after_apply)} after; changed or new rows "
            f"{[r for r in after_apply if r not in snapshot][:5]}"
        )
        a = Applied(w.outcome(int(row["release_id"]), items, found), Rest(svc), snapshot)
        a.decide({ITEM_A: ACCEPT, ITEM_B: ACCEPT})
        created = a.new_mappings()
        assert created, "the two accepted impact items created no mapping row"
        for mapping_id, value_id, event_id in created:
            action, _, _ = event_action(work_db, event_id)
            assert action in REVIEW_ACTIONS, (
                f"mapping row {mapping_id} (value {value_id}) has event {event_id} with action "
                f"{action!r}, expected one of {REVIEW_ACTIONS}"
            )
        for label in AFFECTED:
            value_id = w.ids[label]
            found_events = review_events(work_db, value_id)
            assert len(found_events) == 1, (
                f"affected value {label} ({value_id}) has {len(found_events)} review events "
                f"{found_events}, expected exactly 1"
            )
