# P1-S11 progress

## Test writer

### STATE (stopped for limit, 2026-11-12)

- Done: `tests/contract/p1_s11/` (conftest, p1_s11_world, test_p1_s11_replace T01 T02 T03 + 2 extras, test_p1_s11_name_sets T04 x3 types, test_p1_s11_refuse T05, MUTATE.txt), `P1-S11` in `tests/pending.txt`, ruff clean.
- Server clone B at 68ddffbc. First run `~/std-run/b-s11-test-1.log` (at cbaec73): `9 failed in 35.84s`, all at the value assertions (IDs and status as expected, values unchanged); T05 fails at "apply exited 0 for in-place without a key".
- Running: probe `~/std-run/b-s11-probe-1.log` (exit file `b-s11-probe-1.exit`): `tests/contract/p1_s11/probe_s11_1.py` (untracked, on the server only; local copy in the session scratchpad) simulates the in-place step by hand to check the history, audit and skip-count helpers the failing run did not reach.
- Next: read `std-server run 'cat ~/std-run/b-s11-probe-1.exit; tail -n 30 ~/std-run/b-s11-probe-1.log'`; fix helpers if it fails; rerun `tests/contract/p1_s11` (log `b-s11-test-2`); write `evidence/P1-S11/TESTS_FAIL.md`, finish this file (Choices, Open questions, What the implementer must know); run `bash scripts/guards/run_all.sh --cloud "$(git merge-base origin/main HEAD)"`; final `TEST P1-S11` commit.

### Choices (taken so far)

1. Column `skills` of `public.t (id bigint PK, skills, note)`; mode W (admin) except one mode D extra; stdwork and stdref names planted by SQL.
2. History rows must live in `kind = 'in_place'`, `done` batches; row key is `{"id": n}`.
3. `inplace_skipped_no_unique_english` is looked up in any `writeback.apply` event payload (nested), else in the printed output.
4. T04 generator leaves out sets where a rule with 2 names is followed by a rule with exactly 1 (plan reads both ways).
5. T05: apply refuses (non-zero, #128 message) when the stored action says in-place on a table with no row key (stdwork row edited by SQL), because the confirm refusal already passes today (L3).

### Open questions for the lead

1. The tie reading of choice 4. 2. Where the skipped count is reported (choice 3). 3. T05 needs an apply-time guard (choice 5); alternative: accept T05 as regression only.
