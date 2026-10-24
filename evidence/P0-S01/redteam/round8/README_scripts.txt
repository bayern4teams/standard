# Round 8 scripts (stored as .txt; <scratch> = this round's folder in the session scratch directory).
# base: clone of 44051e2 (no venv); g8, e8: clones of 44051e2 with uv sync --frozen; fresh: git clone from GitHub.
# Every clone has refs/remotes/origin/main = 99cde3b (the guard base, git merge-base origin/main HEAD).
# cg.sh            one fresh clone of base per case; snippet on stdin; cloud guard rc, git-status dirtiness, first finding
# u_cases.sh       the uncommitted cases U00-U26 (RT-OWN-51 re-check, RT-OWN-51a, RT-OWN-53) through cg.sh
# e2e.sh           e8: probe test hidden by .git/info/exclude, snippet, cloud guard, pytest as verify.sh runs it
#                  (autoload off, the verify.sh -p list, --strict, tests/unit tests/property); restore by rebuilding the index
# e2e_cases.sh     the e2e cases E00-E26 through e2e.sh
# probe.py         scratch-only probe test: records whether a plugin named *anyio* is registered (never committed)
# pyc_plant.sh     RT-OWN-54: writes pytest's assertion-rewrite cache from a same-size, same-mtime hostile source,
#                  then restores the source byte-identical to HEAD
# rt_guard_06_r8.sh  RT-GUARD-06: break each guard; then narrow the 001e66b working-tree check (N1-N8) and re-run the
#                  four round-7 narrowings (RT-OWN-52); see the NOTE at the top of rt-guard-06.log
# narrow_cases.sh  RT-OWN-55: the unchanged guard and narrowed copies N2, N3 on tracked-file edit cases
# limits_recheck.sh  RT-OWN-44, -46 to -50 at the guard, committed and uncommitted
# The round-6 scripts run_static_r4.sh, run_cg_r4.sh, run_cg_r5.sh, run_cg_r6.sh, rt_wrong_impls.sh, rt_rest.sh,
# gut.py, leak.py (evidence/P0-S01/redteam/round6/*.txt) and round3/test_rt3_d1.py.txt, round5/test_rt5_d1b.py.txt
# were re-run unchanged except for paths: <scratch>/rt6 -> <scratch>/rt8, c2 -> base, c3 -> g8, bin/ -> scripts/.
# rt_rest.sh's RT-OWN-29 part failed at setup (git rm emptied tests/unit, so test_noop.py could not be written);
# it was re-run by hand with mkdir -p, appended at the end of rt_rest.log.
