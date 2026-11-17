"""Makes the helpers of the locked P1-S04, P1-S08, P1-S09 and P1-S12 contract tests importable by
the P3-S07 tests (`p1_s04_world`: owner-only commands, `.env`, source servers; `p1_s08_world`:
`prepare`, `run_plan`; `p1_s09_world`: PostgreSQL write-back helpers; `p1_s12_world`: the
ClickHouse world and its ALIAS reader), so that `pytest tests/contract/p3_s07` alone finds them
(F5: one implementation of each helper)."""

import sys
from pathlib import Path

for step in ("p1_s04", "p1_s08", "p1_s09", "p1_s12"):
    sys.path.insert(0, str(Path(__file__).parents[1] / step))
