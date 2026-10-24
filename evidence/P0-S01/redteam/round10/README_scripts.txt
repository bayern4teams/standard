# Round 10 scripts (stored as .txt; <scratch> = this round's folder in the session scratch directory).
# v1: git clone from GitHub at 2e656ea (RT-ALL-01). n1, n2, rt10/e10: local clones of v1 with uv sync --frozen; rt10/c2: clone of v1 (no venv).
# Every clone has refs/remotes/origin/main = 99cde3b (the guard base), except the branch-mode cases (origin/main = HEAD, as T06).
# rt_guard_06_r10.py    RT-GUARD-06 (break: each guard exit 0 / 1), the round-8/9 narrowings N1-N7, W1-W12 (replay), and the new
#                       round-10 narrowings X1, X1w, X1b, X1c, X2w, X2b, X2c, X3, X4, X5, X6, X8, X9 (new); T06 and T12 on each; run in n1
# make_narrowed_r10.py  writes the narrowed copies X1, X1w, X1b, X1c, X3, X4, X6 (same edits as rt_guard_06_r10.py)
# x_cases.sh            RT-OWN-60/-61: the unchanged guard and each narrowed copy on Y00-Y09 (cloud and branch mode)
# e2e_r10_cases.sh      RT-OWN-60/-61: what pytest (as verify.sh runs it) loads for those files, through round 8's e2e.sh (in e10)
# branch_cases.sh       RT-GUARD-04 in branch mode on impl/P9-S99
# rt_all_04_05_06.sh    RT-ALL-04, -05, -06 (round 9's script, ranges moved to 221077f..HEAD); one line appended by hand at the end
# env_edge.sh           RT-OWN-59 (round 9's script, new paths)
# Re-run with new paths only (<scratch>/rt6 or <scratch> -> <scratch>/rt10, c3 -> n2, base -> c2, e8/e9 -> e10): round 6's
# run_static_r4.sh (round 5 copy), run_cg_r4.sh, run_cg_r5.sh, run_cg_r6.sh, rt_rest.sh (with round 8's mkdir -p tests/unit),
# rt_wrong_impls.sh, gut.py, leak.py, guardcase.sh; round 8's cg.sh, e2e.sh, probe.py; round3/test_rt3_d1.py, round5/test_rt5_d1b.py.
# They are not copied again; see redteam/round6/, round8/, round9/.
