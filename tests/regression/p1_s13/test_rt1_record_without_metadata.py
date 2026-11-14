"""S13-RT1 regression (evidence/P1-S13/REDTEAM.md): a record that has no `metadata` (an admin added
it in Argilla) made `ArgillaAdapter.pull` crash with a TypeError, so one stray record blocked
every reviewer's responses. Such a record is not the adapter's own: its response comes back with
`value_id` None, and the own responses still come back."""

from __future__ import annotations

import pytest
from p1_s13_world import Rest, adapter, new_type
from support.containers import HttpService


@pytest.mark.review
def test_RT1_pull_survives_a_record_without_metadata(argilla: HttpService) -> None:
    rest = Rest(argilla)
    rest.wait_ready()
    ad = adapter(argilla)
    entity_type = new_type()
    name = ad.push_audit(
        entity_type,
        [
            {"value_id": 7001, "batch": 1, "value": "own", "context": "{}",
             "approved_entity": "1: x"},
        ],
    )  # fmt: skip
    ds = rest.must_dataset(name)
    rest.ok(
        "POST",
        f"/api/v1/datasets/{ds['id']}/records/bulk",
        {"items": [{"fields": {"value": "stray", "context": "{}", "approved_entity": "0: y"}}]},
    )
    reviewer = rest.new_user()
    for rec in rest.records(ds["id"]):
        rest.submit(reviewer, rec["id"], {"verdict": "correct"}, "submitted")

    pulled = ad.pull(name)  # before the fix: TypeError: 'NoneType' object is not subscriptable

    assert len(pulled) == 2, pulled
    own = [p for p in pulled if p["value_id"] is not None]
    assert [str(p["value_id"]) for p in own] == ["7001"], pulled
    assert [str(p["batch"]) for p in own] == ["1"], pulled
    assert sum(p["value_id"] is None for p in pulled) == 1, pulled
