"""Makes the helpers of the locked P1-S04, P1-S06, P1-S08, P1-S09, P1-S10 and P1-S12 contract
tests importable by the P1-S15 tests (an exit gate reuses the worlds and the readings of the steps
it certifies, F5: one implementation of each helper), so that `pytest tests/contract/p1_s15` alone
finds them."""

import sys
from pathlib import Path

for step in ("p0_s17", "p1_s04", "p1_s06", "p1_s08", "p1_s09", "p1_s10", "p1_s12"):
    sys.path.insert(0, str(Path(__file__).parents[1] / step))
