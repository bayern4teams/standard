"""Makes the world helpers of the locked P1-S04, P1-S06, P1-S13 and P1-S14 contract tests importable
by the regression tests of the red-team findings of P1-S14 (evidence/P1-S14/REDTEAM.md), as the
contract conftest does (F5: one implementation of each helper)."""

import sys
from pathlib import Path

for step in ("p1_s04", "p1_s06", "p1_s13", "p1_s14"):
    sys.path.insert(0, str(Path(__file__).parents[2] / "contract" / step))
