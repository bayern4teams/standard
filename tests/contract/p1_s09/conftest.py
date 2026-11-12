"""Makes the helpers of the locked P1-S04 and P1-S08 contract tests importable by the P1-S09 tests
(`p1_s04_world`: owner-only commands under a pseudo-terminal, source servers, `.env` helpers;
`p1_s08_world`: `prepare`, `run_plan`, `pg_run_script`), so that `pytest tests/contract/p1_s09`
alone finds them (F5: one implementation of each helper)."""

import sys
from pathlib import Path

for step in ("p1_s04", "p1_s08"):
    sys.path.insert(0, str(Path(__file__).parents[1] / step))
