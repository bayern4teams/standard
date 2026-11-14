"""Clopper-Pearson bounds and the status of a type (20-phase-1.md P1-S14; design.md D5, #127).

Core module (pure, no I/O). The bounds are one-sided at 95%, the quantiles of a Beta distribution
(matching-architecture.md §2: 0 errors in about 300 items give an upper bound below 1%).
"""

from __future__ import annotations

from typing import Literal

from scipy.stats import beta

LEVEL = 0.95
Status = Literal["certified", "paused", "not_yet_certified"]


def clopper_pearson_upper(x: int, n: int, level: float = LEVEL) -> float:
    """Upper bound of the error rate after x errors in n audited items (1 if x = n; n = 0: 1)."""
    return 1.0 if x >= n else float(beta.ppf(level, x + 1, n - x))


def clopper_pearson_lower(x: int, n: int, level: float = LEVEL) -> float:
    """Lower bound of the error rate after x errors in n audited items (0 if x = 0)."""
    return 0.0 if x == 0 else float(beta.ppf(1 - level, x, n - x + 1))


def status(x: int, n: int, target: float) -> Status:
    """`certified` if the upper bound is within the target, `paused` if even the lower bound is
    above it (#127), else `not_yet_certified`."""
    if clopper_pearson_upper(x, n) <= target:
        return "certified"
    if clopper_pearson_lower(x, n) > target:
        return "paused"
    return "not_yet_certified"
