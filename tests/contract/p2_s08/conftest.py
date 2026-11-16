"""Makes the helpers of the locked P1-S06 and P2-S06 contract tests importable by the P2-S08 tests
(`p1_s06_world`: the source database and its `World`; `p2_s06_world`: the model server, the
policy, the model registration and the planted tier-3 world), so that `pytest tests/contract/p2_s08`
alone finds them (F5: one implementation of each helper)."""

import sys
from pathlib import Path

for step in ("p1_s06", "p2_s06"):
    sys.path.insert(0, str(Path(__file__).parents[1] / step))
