"""S14-RT4 regression (evidence/P1-S14/REDTEAM.md): a record in an audit dataset that `draw` did
not push (no metadata, or a `value_id` that is no number) made `std audit pull` exit 1 with a
TypeError and write no verdict at all. Foreign records are skipped and counted in the output; the
answers of the own records are written."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from p1_s06_world import out
from p1_s14_world import DATASET, argilla_stack, audit_world, draw, items
from support.cli import run_std
from support.containers import PgServer, WorkDb


@pytest.mark.review
def test_RT4_pull_skips_and_counts_foreign_records(
    request: pytest.FixtureRequest, refdb: PgServer, src_pg: PgServer, work_db: WorkDb,
    tmp_path: Path,
) -> None:  # fmt: skip
    svc, rest = argilla_stack(request)
    with audit_world(refdb, src_pg, work_db, tmp_path, svc, resolved=10, audit_rate=1.0,
                     offset_ids=True) as w:  # fmt: skip
        w.run_ok()
        draw(w)
        ds = rest.must_dataset(DATASET)
        fields = {"value": "stray", "context": "{}", "approved_entity": "0: x"}
        no_number = {"value_id": "abc", "batch": "1"}
        rest.ok(
            "POST",
            f"/api/v1/datasets/{ds['id']}/records/bulk",
            {"items": [{"fields": fields}, {"fields": fields, "metadata": no_number}]},
        )
        reviewer = rest.new_user()
        own = 0
        for rec in rest.records(ds["id"]):
            md = rec.get("metadata") or {}
            if md.get("value_id") in (None, "abc"):
                rest.submit(reviewer, rec["id"], {"verdict": "wrong_entity"}, "submitted")
            elif own < 3:
                rest.submit(reviewer, rec["id"], {"verdict": "correct"}, "submitted")
                own += 1

        r = run_std(["audit", "pull"], w.env)

        assert r.returncode == 0, out(r)[-800:]
        assert sum(1 for x in items(w) if x["verdict"] == "correct") == 3
        assert not any(x["verdict"] == "wrong_entity" for x in items(w))
        assert re.search(r"\b2\b[^;\n]*foreign", out(r)), out(r)
