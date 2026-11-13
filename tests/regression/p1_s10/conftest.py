"""Makes the world helpers of the locked contract tests importable by the regression tests of the
red-team findings of P1-S09 to P1-S12 (evidence/P1-S09/REDTEAM.md), as the contract conftests do
(F5: one implementation of each helper)."""

import sys
from pathlib import Path

for step in ("p1_s04", "p1_s08", "p1_s09", "p1_s10", "p1_s11", "p1_s12"):
    sys.path.insert(0, str(Path(__file__).parents[2] / "contract" / step))
