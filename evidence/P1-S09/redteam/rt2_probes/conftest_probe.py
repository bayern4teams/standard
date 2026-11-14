"""Round-2 red-team probes (evidence/P1-S09/REDTEAM.md, Round 2). Copied to tests/probe_rt2/ of the server clone and run there."""
import sys
from pathlib import Path

for step in ("p1_s04", "p1_s08", "p1_s09", "p1_s10", "p1_s11", "p1_s12"):
    sys.path.insert(0, str(Path(__file__).parents[1] / "contract" / step))
