"""Makes the Argilla REST helpers of the locked P1-S13 contract tests importable by the regression
tests of the red-team findings of P1-S13 (evidence/P1-S13/REDTEAM.md), as the contract tests do
(F5: one implementation of each helper)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[2] / "contract" / "p1_s13"))
