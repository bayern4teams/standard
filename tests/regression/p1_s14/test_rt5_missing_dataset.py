"""S14-RT5 regression (evidence/P1-S14/REDTEAM.md): with the Argilla dataset of one type missing,
`std audit pull` stopped at that type (it sorts first) and wrote no verdict of the other types, and
its Fix text did not name the type. Now the type is reported by name with a Fix text, the other
types are still pulled, and the exit code is non-zero at the end."""

from __future__ import annotations

from pathlib import Path

import pytest
from p1_s06_world import out
from p1_s14_world import argilla_stack, audit_world, draw, items, submit_verdicts
from support.cli import run_std
from support.containers import PgServer, WorkDb

GHOST = "aaa_ghost"  # sorts before `skill`, the worse case: the healthy type comes second


@pytest.mark.review
def test_RT5_a_type_without_a_dataset_is_reported_and_the_others_are_pulled(
    request: pytest.FixtureRequest, refdb: PgServer, src_pg: PgServer, work_db: WorkDb,
    tmp_path: Path,
) -> None:  # fmt: skip
    svc, rest = argilla_stack(request)
    with audit_world(refdb, src_pg, work_db, tmp_path, svc, resolved=10, audit_rate=1.0,
                     offset_ids=True) as w:  # fmt: skip
        w.run_ok()
        draw(w)
        ids = [r["value_id"] for r in items(w)]
        submit_verdicts(rest, {v: "correct" for v in ids})
        with w.work() as work:  # one item belongs to a type that has no dataset
            work.execute(
                "UPDATE work.audit_item SET entity_type = %s WHERE audit_id = %s",
                [GHOST, items(w)[0]["audit_id"]],
            )

        r = run_std(["audit", "pull"], w.env)

        text = out(r)
        assert r.returncode != 0, text[-800:]
        assert f"std_audit_{GHOST}" in text and "Fix:" in text, text[-800:]
        done = [x for x in items(w) if x["entity_type"] != GHOST and x["verdict"] == "correct"]
        assert len(done) == len(ids) - 1, [(x["entity_type"], x["verdict"]) for x in items(w)]
