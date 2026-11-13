"""Makes the helpers of the locked P1-S04, P1-S08, P1-S09, P1-S11 and P1-S12 contract tests
importable by the P1-S10 tests (`p1_s04_world`: owner-only commands under a pseudo-terminal;
`p1_s08_world`: ClickHouse cases; `p1_s09_world`: the PostgreSQL write-back world and its oracle;
`p1_s11_world`: the in-place world; `p1_s12_world`: the ClickHouse world and `remap`), so that
`pytest tests/contract/p1_s10` alone finds them (F5: one implementation of each helper)."""

import sys
from pathlib import Path

for step in ("p1_s04", "p1_s08", "p1_s09", "p1_s11", "p1_s12"):
    sys.path.insert(0, str(Path(__file__).parents[1] / step))
