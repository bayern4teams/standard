"""P1-S14 contract tests T01 and T02 (M) and the extras of `audit/stats.py` (20-phase-1.md P1-S14,
design.md D5, #127): the one-sided 95% Clopper-Pearson bounds and the status of a type.

Expected values are the test's own: `scipy.stats.binomtest(x, n).proportion_ci(confidence_level=
0.90, method='exact')` (the plan's oracle: one-sided 95% = two-sided 90%), the closed form of the
bound at x = 0, and the figures of the plan. The functions are imported inside the test bodies, so
a missing module fails the test, not the collection (03 §2). The plan names the status function
only as "Status per type"; the tests call it `status(x, n, target)` (progress.md, Choices).
"""

from __future__ import annotations

import random

import pytest
from scipy.stats import binomtest
from support import gen

TOL = 1e-9


def test_P1_S14_T01_clopper_pearson_bounds_match_scipy_and_the_300_item_rule(
    rng: random.Random,
) -> None:
    from standard.audit.stats import clopper_pearson_lower, clopper_pearson_upper

    # 0 errors in about 300 items give an upper bound below 1% (matching-architecture.md §2).
    assert clopper_pearson_upper(0, 299, 0.95) < 0.01 < clopper_pearson_upper(0, 298, 0.95)

    print(f"P1-S14 T01 seed STD_TEST_SEED={gen.SEED}")
    pairs = []
    for i in range(1000):
        n = rng.randint(1, 3000)
        x = rng.randint(0, min(n, 25)) if i % 2 else rng.randint(0, n)  # half of them rare errors
        pairs.append((x, n))
    for x, n in pairs:
        ci = binomtest(x, n).proportion_ci(confidence_level=0.90, method="exact")
        upper = clopper_pearson_upper(x, n, 0.95)
        lower = clopper_pearson_lower(x, n, 0.95)
        assert abs(upper - ci.high) < TOL, f"upper({x}, {n}) = {upper}, scipy {ci.high}"
        assert abs(lower - ci.low) < TOL, f"lower({x}, {n}) = {lower}, scipy {ci.low}"


@pytest.mark.parametrize(
    ("x", "n", "expected"),
    [(5, 100, "paused"), (0, 50, "not_yet_certified"), (0, 300, "certified")],
)
def test_P1_S14_T02_status_certified_paused_or_not_yet_certified(
    x: int, n: int, expected: str
) -> None:
    from standard.audit.stats import status

    assert status(x, n, 0.01) == expected, f"status({x}, {n}, 0.01)"


def test_P1_S14_X01_status_follows_the_two_bounds_at_the_edges() -> None:
    """`certified` is `upper <= target`, `paused` is `lower > target` (#127); the 300-item rule
    decides at x = 0; an error in every item pauses."""
    from standard.audit.stats import status

    assert status(0, 299, 0.01) == "certified"
    assert status(0, 298, 0.01) == "not_yet_certified"
    assert status(1, 1000, 0.01) == "certified"  # upper(1, 1000) = 0.00473 <= 0.01
    assert status(20, 20, 0.01) == "paused"
    assert status(0, 1, 0.01) == "not_yet_certified"
    # Another target moves both rules: upper(5, 100) = 0.102 > 0.10 and lower(5, 100) = 0.0199.
    assert status(5, 100, 0.10) == "not_yet_certified"
    assert status(0, 50, 0.10) == "certified"  # upper(0, 50) = 0.0582 <= 0.10


def test_P1_S14_X02_bounds_at_the_ends_and_the_closed_form_at_zero_errors(
    rng: random.Random,
) -> None:
    """upper = 1 at x = n and lower = 0 at x = 0 (the plan); at x = 0 the upper bound is
    1 - 0.05 ** (1 / n), at x = n the lower bound is 0.05 ** (1 / n) (closed forms)."""
    from standard.audit.stats import clopper_pearson_lower, clopper_pearson_upper

    for n in (1, 2, 17, 300, 2999):
        assert clopper_pearson_upper(n, n, 0.95) == 1.0, n
        assert clopper_pearson_lower(0, n, 0.95) == 0.0, n
        assert abs(clopper_pearson_upper(0, n, 0.95) - (1 - 0.05 ** (1 / n))) < TOL, n
        assert abs(clopper_pearson_lower(n, n, 0.95) - 0.05 ** (1 / n)) < TOL, n
