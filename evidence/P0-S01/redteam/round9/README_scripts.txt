# Round 9 scripts (stored as .txt; <scratch> = this round's folder in the session scratch directory).
# fresh: git clone from GitHub at cead2e2 (RT-ALL-01); base: clone of fresh (no venv); g9, c9, e9: clones of fresh with uv sync --frozen.
# Every clone has refs/remotes/origin/main = 99cde3b (the guard base, git merge-base origin/main HEAD).
# rt_guard_06_r9.sh   RT-GUARD-06: break each guard; the round-8 narrowings N1-N7 of the working-tree check; new
#                     round-9 narrowings W1-W13; the round-7 narrowings of plugins_binding (RT-OWN-52); T06 and T12 on each
# make_narrowed.py    writes the narrowed guard copies W1, W1b, W2, W3, W8, W9, W11 (same edits as rt_guard_06_r9.sh)
# w_cases.sh          RT-OWN-56/-57/-58: the unchanged guard and each narrowed copy on the cases each copy misses
# e2e_r9_cases.sh     RT-OWN-56/-58: what pytest (as verify.sh runs it) loads for those cases, through e2e.sh
# l3_n2_n3.sh         RT-ALL-03: T12 of b720ed9 and of HEAD against the unchanged guard, N2 and N3
# t09_broken_gates.sh RT-OWN-148a: T09 against three broken copies of mutation_gate.py
# rt_all_04_05_06.sh  RT-ALL-04, -05, -06
# env_edge.sh         RT-OWN-59: empty, NUL, CR, binary and duplicate .env inputs to `std db status --verbose`
# The round-8 scripts cg.sh, u_cases.sh, e2e.sh, e2e_cases.sh, limits_recheck.sh, pyc_plant.sh, probe.py and the round-6
# scripts run_static_r4.sh, run_cg_r4.sh, run_cg_r5.sh, run_cg_r6.sh, rt_wrong_impls.sh, rt_rest.sh, gut.py, leak.py and
# round3/test_rt3_d1.py, round5/test_rt5_d1b.py were re-run with new paths only (<scratch>/rt6 -> <scratch>/rt9, bin/ ->
# scripts/, c2 -> base, c3 -> c9, e8 -> e9); rt_rest.sh got the `mkdir -p tests/unit` that round 8 added by hand. They are
# not copied again; see redteam/round8/ and redteam/round6/.
