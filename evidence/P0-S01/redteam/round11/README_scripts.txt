# Round 11 scripts (stored as .txt; <scratch> = this round's folder in the session scratch directory).
# c1: git clone from GitHub at 9632979 (RT-ALL-01). n1, n2, e11, d1, c3, v2: local clones of c1 with uv sync --frozen; c2: clone of c1 (no venv).
# Every clone has refs/remotes/origin/main = 99cde3b (the guard base), except the branch-mode cases (origin/main = HEAD, as T06).
# rt_guard_06_r11.py    round 10's rt_guard_06_r10.py plus: optional ENV=VAL arguments for the pytest run (locale), an ONLY=<label prefixes>
#                       filter, and the round-11 narrowings Z1-Z12 ("r11"). break, replay, new (round 10's X*) ran in n1; r11 in n2
# make_narrowed_r11.py  writes the narrowed copies Z3all, Z6, Z9b, Z10, Z12 (same edits as rt_guard_06_r11.py) for h_cases.sh
# h_cases.sh            hostile path names H00-H14 for a pytest_plugins binding: the unchanged guard and each narrowed copy, four modes
#                       (cloud working tree, cloud IMPL commit, impl branch committed, impl branch untracked); run from the cloud shell (POSIX locale)
# e2e_r11_cases.sh      what pytest (as verify.sh runs it) loads for hostile names, through round 8's e2e.sh (in e11, new paths only)
# rt_all_04_05_06.sh    RT-ALL-04, -05, -06 (round 10's script, ranges moved to fe22f17..HEAD, two lines added at the end)
# rt-own-63_verify_e2e.log: v2 with the Z12 copy committed as a scratch-only "TEST P0-S01:" commit (never pushed), an untracked
#                       tests/unit/test_größe.py binding the anyio plugin and round 8's probe test, then bash scripts/verify.sh --cloud --step P0-S01
# rt-own-60_fix_x1_detail.log: round 10's X1 narrowing at one site at a time (inline python edit), T06/T12 with --tb=short, in n1
# Re-run with new paths only (<scratch>/rt6 or <scratch>/rt10 -> <scratch>, c3/e10 -> c3/e11, base -> c2): round 6's run_static_r4.sh,
# run_cg_r4.sh, run_cg_r5.sh, run_cg_r6.sh, rt_rest.sh (with mkdir -p tests/unit after git rm), rt_wrong_impls.sh, gut.py, leak.py,
# guardcase.sh; round 8's cg.sh, e2e.sh, probe.py; round 10's branch_cases.sh, env_edge.sh; round3/test_rt3_d1.py, round5/test_rt5_d1b.py.
