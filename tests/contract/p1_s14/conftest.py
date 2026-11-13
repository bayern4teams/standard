"""Makes the helpers of the locked P1-S04, P1-S06 and P1-S13 contract tests importable by the
P1-S14 tests (`p1_s04_world`: `.env` editing and owner-only commands under a pseudo-terminal;
`p1_s06_world`: the source world, reference data planted in the plain `refdb` and `std run`;
`p1_s13_world`: the Argilla REST helpers), so that `pytest tests/contract/p1_s14` alone finds them
(F5: one implementation of each helper)."""

import sys
from pathlib import Path

for step in ("p1_s04", "p1_s06", "p1_s13"):
    sys.path.insert(0, str(Path(__file__).parents[1] / step))
