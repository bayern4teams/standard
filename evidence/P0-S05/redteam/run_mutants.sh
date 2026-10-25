#!/bin/bash
# Applies each hand-written mutant in the scratch clone and runs the step's tests.
S=/tmp/claude-0/-home-user-standard/294cac11-b0b1-508f-bc75-44b0d39fa8eb/scratchpad
cd $S/mclone
for m in "$@"; do
  git checkout -q -- src
  python3 /home/user/standard/evidence/P0-S05/redteam/mutants.py.txt $S/mclone $m
  uv run --frozen pytest tests/contract/p0_s05 tests/unit/test_events.py -p no:cacheprovider -q -n 2 > $S/mut_$m.log 2>&1
  echo "== $m rc=$?"
  grep -E "^(FAILED|ERROR)|passed|failed" $S/mut_$m.log | tail -8
done
git checkout -q -- src
