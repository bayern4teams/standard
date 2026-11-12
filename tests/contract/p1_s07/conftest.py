"""Makes the helpers of the locked P1-S06 contract tests (`p1_s06_world`: `World`, the source
database, the `std run` calls and the readers of `work.*`) importable by the P1-S07 tests, so that
`pytest tests/contract/p1_s07` alone finds them (F5: one implementation of each helper)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "p1_s06"))
