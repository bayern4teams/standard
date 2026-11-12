"""`std run --tiers` parsing (P1-S06): only tier 0 exists before Phase 2."""

from __future__ import annotations

import pytest

from standard.match.pipeline import RunError, parse_tiers


def test_tier_zero_is_accepted() -> None:
    assert parse_tiers("0") == [0]


@pytest.mark.parametrize("text", ["1", "2", "3", "0,2"])
def test_higher_tiers_name_phase_2(text: str) -> None:
    n = next(t for t in text.split(",") if t != "0")
    with pytest.raises(RunError, match=f"tier {n} arrives in Phase 2"):
        parse_tiers(text)


def test_junk_is_refused_with_a_fix() -> None:
    with pytest.raises(RunError, match="Fix:"):
        parse_tiers("x")
