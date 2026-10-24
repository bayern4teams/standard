# Round 12 scripts (stored as .txt; <scratch> = this round's folder in the session scratch directory).
# c1: git clone from GitHub at a0dddf2 (RT-ALL-01). n1, n2, c3, d1, v2: local clones of c1 with uv sync --frozen; c2: clone of c1 (no venv).
# Every clone has refs/remotes/origin/main = 99cde3b (the guard base), except the branch-mode cases (origin/main = HEAD, as T06).
# n2 carries one scratch-only commit "scratch: pre-fix tests (never pushed)" = the test file of 9632979 (before 2eb7d1d), to show
#   which narrowings the 2eb7d1d tests newly catch. v2 carries one scratch-only "TEST P0-S01:" commit with the Z12 guard copy (never pushed).
# rt_guard_06_r12.py    round 11's rt_guard_06_r11.py plus: TB=1 (short tracebacks), --tb=no otherwise, group "r12" (Y0b-Y12, own locale
#                       and encoding narrowings of the plugin check) and group "r12b" (V1-V4, [[:print:]] filters in the other checks).
#                       break, replay, new, r11, r12, r12b ran in n1 (2eb7d1d tests); r12, r12b and Z6/Z9b/Z9w/Z12 also in n2 (pre-fix tests)
# make_narrowed_r12.py  writes the narrowed copies V1, V3, V4 (same edits as r12b) for v_cases.sh
# enc_cases.sh          hostile file contents (latin-1 with a coding cookie, BOM, 0xff, CRLF, NUL, non-ASCII string) and non-ASCII
#                       config paths on the unchanged guard: three modes (cloud working tree, cloud IMPL commit, impl branch untracked),
#                       two locales (POSIX: LANG/LC_* unset, as verify.sh in this cloud; LC_ALL=C.UTF-8)
# enc_cases_paths.sh    enc_cases.sh with the path cases only, plus a non-ASCII file under tests/contract/; GUARD=<copy> runs a narrowed copy
# v_cases.sh            enc_cases_paths.sh for the unchanged guard and V1, V3, V4
# rt_all_04_05_06.sh    round 11's script, ranges moved to 9879cb9..HEAD
# rt-own-63_verify_e2e.log: v2 with the Z12 copy committed, an untracked tests/unit/test_größe.py binding the anyio plugin plus round 8's
#                       probe test, then bash scripts/verify.sh --cloud --step P0-S01
# Re-run with new paths only (<scratch>/rt6 or <scratch>/rt10 -> <scratch>, e10 -> c3): round 6's guardcase.sh, cg.sh, run_static_r4.sh,
# run_cg_r4.sh, run_cg_r5.sh, run_cg_r6.sh, rt_rest.sh, rt_wrong_impls.sh, gut.py, leak.py; round 10's branch_cases.sh, env_edge.sh;
# round 8's probe.py; round3/test_rt3_d1.py, round5/test_rt5_d1b.py (copied into tests/integration/ of d1, one pytest session each,
# removed afterwards). rt_rest.sh ran without round 11's "mkdir -p tests/unit after git rm", so its RT-OWN-29 part failed in setup
# (tests/unit/test_noop.py: No such file or directory); RT-OWN-29 was re-run with the mkdir (rt-own-29_rerun.log) and only that run counts.
