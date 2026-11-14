"""Red-team probes of P1-S13, round 2 (re-check of 4b03863 and of S13-RT2). Not a contract test:
copied by hand to the server clone as tests/contract/p1_s13/test_zz_rt2_s13.py (untracked), run,
removed again. Every probe prints `RT13b <id> ...` lines."""

from __future__ import annotations

import threading
from typing import Any

import pytest
from p1_s13_world import Rest, adapter, new_type


def say(tag: str, text: object) -> None:
    print(f"RT13b {tag} {text}")


REC = {"value_id": 1, "batch": 1, "value": "v", "context": "c", "approved_entity": "x"}
REV = {"value_id": 1, "batch": 1, "value": "v", "context": "c", "candidates": ["a"],
       "ai_opinions": "o"}


def concurrent_push(ad: Any, kind: str, n: int) -> list[str]:
    et = new_type()
    res: list[str] = [""] * n
    barrier = threading.Barrier(n)

    def go(i: int) -> None:
        barrier.wait()
        try:
            if kind == "audit":
                ad.push_audit(et, [{**REC, "value_id": i}])
            else:
                ad.push_review(et, [{**REV, "value_id": i}])
            res[i] = "ok"
        except Exception as e:  # noqa: BLE001
            res[i] = f"{type(e).__name__}: {str(e)[:120]}"

    ts = [threading.Thread(target=go, args=(i,)) for i in range(n)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    return res


def test_rt13b_01_adapter_concurrent_first_push(request: pytest.FixtureRequest) -> None:
    svc = request.getfixturevalue("argilla")
    Rest(svc).wait_ready()
    ad = adapter(svc)
    for kind in ("audit", "review"):
        for rnd in range(4):
            res = concurrent_push(ad, kind, 2)
            say(f"01-{kind}-round{rnd}", res)


def test_rt13b_02_pull_metadata_variants_and_status(request: pytest.FixtureRequest) -> None:
    svc = request.getfixturevalue("argilla")
    rest = Rest(svc)
    rest.wait_ready()
    ad = adapter(svc)
    et = new_type()
    name = ad.push_audit(et, [REC])
    ds = rest.must_dataset(name)
    f = {"value": "s", "context": "{}", "approved_entity": "0: y"}
    variants = [{"fields": f}, {"fields": f, "metadata": {}}, {"fields": f, "metadata": None},
                {"fields": f, "metadata": {"batch": 5}}, {"fields": f, "metadata": {"value_id": 7}},
                {"fields": f, "metadata": {"value_id": ["a"], "batch": {"x": 1}}}]
    st, body = rest.call("POST", f"/api/v1/datasets/{ds['id']}/records/bulk", {"items": variants})
    say("02a-post", (st, str(body)[:120]))
    users = [rest.new_user() for _ in range(2)]
    for r in rest.records(ds["id"]):
        rest.submit(users[0], r["id"], {"verdict": "correct"}, "submitted")
    # a draft and a discarded response of another user must not be pulled
    recs = rest.records(ds["id"])
    rest.submit(users[1], recs[0]["id"], {"verdict": "wrong_entity"}, "draft")
    got = ad.pull(name)
    say("02b-pulled", len(got))
    say("02c-keys", sorted((repr(g["value_id"]), repr(g["batch"])) for g in got))
    say("02d-statuses", sorted({g["status"] for g in got}))
    say("02e-users", sorted({g["username"][:5] for g in got}))
    # a dataset that was never created
    try:
        ad.pull("std_audit_" + new_type())
    except Exception as e:  # noqa: BLE001
        say("02f-missing-dataset", f"{type(e).__name__}: {str(e)[:120]}")
