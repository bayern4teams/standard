"""Makes the helpers of the locked P1-S04 contract tests (`p1_s04_world`: owner-only commands under
a pseudo-terminal, source servers, `.env` helpers) importable by the P1-S08 tests, so that
`pytest tests/contract/p1_s08` alone finds them (F5: one implementation of each helper)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "p1_s04"))
