"""Makes the helpers of the locked P1-S06 and P1-S13 contract tests importable by the P2-S07 tests
(`p1_s06_world`: the source database, the `World` with its CLI and SQL helpers; `p1_s13_world`: the
Argilla REST helpers and the reviewer accounts; `test_p1_s13_browser`: the Playwright login and
bulk-mode helpers of the bulk-submit spike), so that `pytest tests/contract/p2_s07` alone finds
them (F5: one implementation of each helper)."""

import sys
from pathlib import Path

for step in ("p1_s06", "p1_s13"):
    sys.path.insert(0, str(Path(__file__).parents[1] / step))
