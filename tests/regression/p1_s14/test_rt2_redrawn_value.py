"""S14-RT2 regression (evidence/P1-S14/REDTEAM.md): `pull` matched an answer to an audit item by
`value_id` alone, so a value drawn again (same `value_id`, a new approval) took the response of its
old record. A verdict belongs to the item (the draw) its record was pushed for."""

from __future__ import annotations

from pathlib import Path

import pytest
from p1_s14_world import argilla_stack, audit_world, draw, items, pull, submit_verdicts
from support.containers import PgServer, WorkDb


@pytest.mark.review
def test_RT2_a_redrawn_value_does_not_take_the_old_answer(
    request: pytest.FixtureRequest, refdb: PgServer, src_pg: PgServer, work_db: WorkDb,
    tmp_path: Path,
) -> None:  # fmt: skip
    svc, rest = argilla_stack(request)
    with audit_world(refdb, src_pg, work_db, tmp_path, svc, resolved=20, audit_rate=1.0,
                     offset_ids=True) as w:  # fmt: skip
        w.run_ok()
        draw(w)
        ids = [r["value_id"] for r in items(w)]
        submit_verdicts(rest, {v: "correct" for v in ids})
        pull(w)
        victim = ids[0]
        # The approval of one value is replaced by a new tier-0 approval (the old mapping row is
        # closed, a new one is opened), then the new approval is drawn: a second record, same value.
        with w.work() as work:
            old = work.execute(
                "SELECT * FROM work.value_mapping WHERE value_id = %s AND valid_to IS NULL",
                [victim],
            ).fetchone()
            work.execute(
                "UPDATE work.value_mapping SET valid_to = now() WHERE mapping_id = %s",
                [old["mapping_id"]],
            )
            work.execute(
                "INSERT INTO work.value_mapping (value_id, state, entity_id, match_type, method, "
                "tier, ref_fingerprint, event_id) VALUES (%s, 'resolved', %s, %s, 'tier0.alias', "
                "0, %s, %s)",
                [victim, old["entity_id"], old["match_type"], old["ref_fingerprint"],
                 old["event_id"]],
            )  # fmt: skip
        draw(w)
        assert len([r for r in items(w) if r["value_id"] == victim]) == 2

        pull(w)  # nobody answered the new record

        again = [r for r in items(w) if r["value_id"] == victim]
        new = [r for r in again if r["mapping_id"] != old["mapping_id"]]
        assert len(new) == 1
        assert new[0]["verdict"] is None and new[0]["verdict_event"] is None, new[0]
