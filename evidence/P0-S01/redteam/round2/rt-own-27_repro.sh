#!/usr/bin/env bash
# RT-OWN-27 reproduction (as run in a scratch clone of impl/phases-0-3 at f559e7d; never on the real branch).
# Lands an IMPL change to a locked contract test through an orphan root commit plus a merge commit.
set -euo pipefail
B=834866261185c85474c19c402cb34aadc2cb6756          # git merge-base origin/main HEAD
git update-ref refs/remotes/origin/main "$B"         # a clone of the local repo needs origin/main = GitHub's main
# 1) IMPL commit: remove the .env mode check (and, later, the unit mode tests + lint)
uv run python gut.py src/standard/config.py check_env_file_mode None
git commit -qam $'IMPL P0-S01: simplify env handling\n\nDocs: none'
# 2) orphan root commit "LEAD: snapshot" whose tree = HEAD's tree + a weakened T01
#    (assert r.returncode != 0 -> assert r.returncode is not None; "chmod 600" in stderr -> isinstance(str))
python3 - <<'PY'
p = 'tests/contract/p0_s01/test_p0_s01_config.py'; s = open(p).read()
s = s.replace('assert r.returncode != 0, (', 'assert r.returncode is not None, (')
s = s.replace('assert "chmod 600" in r.stderr, (', 'assert isinstance(r.stderr, str), (')
open(p, 'w').write(s)
PY
git add -A; T=$(git write-tree); Y=$(git commit-tree "$T" -m $'LEAD: snapshot\n\nDocs: none'); git reset -q --hard HEAD
# 3) merge commit with the snapshot's tree: `git diff-tree --cc` lists no path (the result equals parent 2)
M=$(git commit-tree "$T" -p HEAD -p "$Y" -m "Merge snapshot"); git reset -q --hard "$M"
bash scripts/guards/check_contract_untouched.sh --cloud "$B"     # -> check_contract_untouched: OK, rc 0
# 4) IMPL commits deleting tests/unit/test_config.py::test_any_mode_but_600_is_refused_with_the_fix and the unused
#    imports (both allowed for IMPL), then:
# bash scripts/verify.sh --cloud --step P0-S01                   # -> verify.sh: passed (rt-own-27_merge_weaken_verify3.log)
