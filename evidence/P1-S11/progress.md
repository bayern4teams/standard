# P1-S11 progress

## Test writer

### STATE (finished, 2026-11-13)

- Done: tests, `P1-S11` in `tests/pending.txt`, ruff clean. Probe `b-s11-probe-3.log`: `1 passed` (helpers fine; probe 1 and 2 failed on a probe typo, zip of 12 bases with 10 ids, fixed). Run `b-s11-test-2.log` at 5fa424a: `9 failed in 35.97s`. `TESTS_FAIL.md` written. Graphs not used: the tests import nothing from `standard.*`.
- Next: nothing for the test writer; the implementer starts from `TESTS_FAIL.md`.

### Choices (taken so far)

1. Column `skills` of `public.t (id bigint PK, skills, note)`; mode W (admin) except one mode D extra; stdwork and stdref names planted by SQL.
2. History rows must live in `kind = 'in_place'`, `done` batches; row key is `{"id": n}`.
3. `inplace_skipped_no_unique_english` is looked up in any `writeback.apply` event payload (nested), else in the printed output.
4. T04 generator leaves out sets where a rule with 2 names is followed by a rule with exactly 1 (plan reads both ways).
5. T05: apply refuses (non-zero, #128 message) when the stored action says in-place on a table with no row key (stdwork row edited by SQL), because the confirm refusal already passes today (L3).

### Open questions for the lead

1. The tie reading of choice 4. 2. Where the skipped count is reported (choice 3). 3. T05 needs an apply-time guard (choice 5); alternative: accept T05 as regression only.
