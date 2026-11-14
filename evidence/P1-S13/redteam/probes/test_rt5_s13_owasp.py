"""RT-SEC-03 again with a sound visibility check. Probe 01 of round 1 compared page i with payload i,
but the UI order of pending records is not the push order, so its "text not visible" list was
noise. Here every page is read, the payload numbers that show up as literal text are collected and
compared with the 35 pushed, in the annotation view and in the bulk view. Copied by hand to
tests/contract/p1_s13/test_zz_rt5_s13.py on the server, run, removed again."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from p1_s13_world import Rest, adapter, new_type
from test_zz_rt_s13 import OWASP, _open_all


@pytest.mark.review_browser
def test_rt13e_owasp_both_views(request: pytest.FixtureRequest, tmp_path: Path) -> None:
    svc = request.getfixturevalue("argilla")
    rest = Rest(svc)
    rest.wait_ready()
    ad = adapter(svc)
    et = new_type()
    for i, p in enumerate(OWASP, 1):
        ad.push_audit(et, [{"value_id": i, "batch": 1, "value": p, "context": p, "approved_entity": p}])
        ad.push_review(et, [{"value_id": i, "batch": 1, "value": p, "context": p,
                             "candidates": [p, p + "2"], "ai_opinions": p}])
    names = [f"std_audit_{et}", f"std_review_{et}"]
    dialogs, ran, seen = _open_all(svc, rest, names, len(OWASP), tmp_path, "o5", ("annotation", "bulk"))
    print("RT13e 01-payloads", len(OWASP))
    print("RT13e 02-dialogs", dialogs)
    print("RT13e 03-xss-ran", ran)
    for name in names:
        for view in ("annotation", "bulk"):
            nums: set[int] = set()
            empty = 0
            for i in range(1, len(OWASP) + 1):
                text = seen[f"{name}/{view}/{i}"]
                found = {int(n) for n in re.findall(r"__xss=(\d+)", text)}
                nums |= found
                empty += not found
            print("RT13e 04-literal-payloads-seen", name, view, len(nums), "pages-without-payload", empty,
                  "missing", sorted(set(range(1, len(OWASP) + 1)) - nums))
