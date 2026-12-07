"""Round-3 red-team probes for P1-S11 (evidence/P1-S11/REDTEAM.md, Round 3). Copied to
tests/probe_rt3s11/ for the run only, removed after."""
import sys
from pathlib import Path

for step in ("p1_s04", "p1_s08", "p1_s09", "p1_s10", "p1_s11"):
    sys.path.insert(0, str(Path(__file__).parents[1] / "contract" / step))
