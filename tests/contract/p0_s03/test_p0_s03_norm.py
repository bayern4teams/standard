"""P0-S03 contract tests T01-T03: value normalization (10-phase-0.md P0-S03).

`norm_value` is NFKC, then casefold, then NFKC again, then every Unicode whitespace run replaced by
one space, then strip (the same definition as ground-truth-guide.md §3.5 `norm_name`, #175). The
expected values below come from the plan's table, never from running the code (AGENTS.md L2).

`standard.*` is imported inside the test bodies (03 §2), so collection works before the code exists.
"""

from __future__ import annotations

from hypothesis import example, given, seed
from hypothesis import strategies as st
from support import gen


# Hypothesis draws from the run seed (STD_TEST_SEED, printed in the pytest header), so a failure is
# reproduced with the same STD_TEST_SEED; the ci profile also prints the failing blob (03 §7, L6).
# The pinned example (#175) is U+0130 LATIN CAPITAL LETTER I WITH DOT ABOVE + U+0316 COMBINING GRAVE
# ACCENT BELOW: casefold leaves "i" + U+0307 + U+0316, whose combining marks are out of canonical
# order, so a norm_value without the second NFKC changes it on a second pass.
@seed(gen.SEED)
@given(st.text())
@example("\u0130\u0316")
def test_P0_S03_T01_norm_value_is_idempotent(x: str) -> None:
    from standard.norm import norm_value

    once = norm_value(x)
    assert norm_value(once) == once, f"not idempotent for {x!r} (STD_TEST_SEED={gen.SEED})"


def test_P0_S03_T02_norm_value_examples() -> None:
    from standard.norm import norm_value

    # Plan text: "  Software<U+00A0 NO-BREAK SPACE>ENGINEER\t", escaped so the bytes are visible.
    assert norm_value("  Software\u00a0ENGINEER\t") == "software engineer"
    assert norm_value("Stra\u00dfe") == "strasse"  # casefold: U+00DF LATIN SMALL LETTER SHARP S
    assert norm_value("\ufb01le") == "file"  # NFKC: U+FB01 LATIN SMALL LIGATURE FI


def test_P0_S03_T03_is_blank() -> None:
    from standard.norm import is_blank

    # Plan text: "  <U+200B ZERO WIDTH SPACE> " and "<U+FEFF ZERO WIDTH NO-BREAK SPACE>".
    for blank in (None, "", "  \u200b ", "\ufeff"):
        assert is_blank(blank) is True, f"is_blank({blank!r}) must be True"
    assert is_blank("0") is False, "is_blank('0') must be False"
