"""Makes the helpers of the locked P1-S06, P2-S06, P2-S08 and P2-S10 contract tests importable by
the P2-S09 tests (the model server, the model registration, the fake LLM, the owner terminal and
the policy readers), so that `pytest tests/contract/p2_s09` alone finds them (F5)."""

import sys
from pathlib import Path

for step in ("p1_s06", "p2_s06", "p2_s08", "p2_s10"):
    sys.path.insert(0, str(Path(__file__).parents[1] / step))
