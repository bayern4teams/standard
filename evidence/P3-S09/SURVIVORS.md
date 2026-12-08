# P3-S09 survivors (Q5 coverage cycle, deep gate rerun 3, 2026-12-08)

Deep-profile rerun after the no-mocks rewrite of `tests/unit/test_ops_backup_mutants.py`
(37 real-seam tests: real second refdb server as the throwaway container, real `docker`
executable script on `PATH`, real advisory-lock holders, real events read-back).
`src/standard/ops/backup.py`: kill_rate 0.7770 >= threshold 0.75 => gate PASS (was 0.1311
with 626 no-tests: 575 killed + timeout, 165 survived, 0 no-tests; the coverage hole this
cycle was sent to close is closed). backup.py is not core (02 §2).

Of the 17 survivors of the previous rerun, 10 are now killed (9 of the 12 `_prune`, the
`_made_by_tool` one). The remaining 7 (`prune_19/36/54`, `sums_2/7`, `retention_15`,
`sha256_of_9`) survived unchanged under both the old and the new tests: equivalent-mutant
candidates (argument-name/loop-plumbing mutations the observable folder deletion, hash
and retention behavior cannot distinguish).

The 165 survivors are all in the newly-reached (previously no-tests) mass; classes:

- `_restore_and_compare` (61) and `_dump` (8), `_wait_ready` (10): the docker/docker-exec
  command plumbing — flags and strings (`-i`, `-U postgres`, `--no-owner`, `--exit-on-error`,
  label filter, port suffix) that our docker executable records but does not interpret, and
  the 120-probe give-up of `_wait_ready` (its only real seam is 120 real seconds; the unit
  docstring says it is not exercised). Their semantics are the contract's T02, which runs a
  real throwaway container and is not in the mutmut selection (MUTATE.txt: T01/T02/T04 not M).
- `backup` (32) and `restore_test` (25): message/argument mutations whose observable text
  the tests do not quote byte-for-byte (prefix/suffix fragments of the printed lines,
  `print(f"...{folder}")` middle fields, `json.dumps(indent=)`), and the mkdir-mode/fold
  ordering plumbing of the `.new-` rename.
- `_check_disk` (16): message-format fragments beyond the asserted `{need} are needed` and
  the two fixed sentences, and the `2 *` placement inside the first-backup sum (the pass
  and refuse thresholds themselves are asserted).
- `counts` (3), `_run` (2), `_db_name` (1): SQL string fragments (COUNTS_SQL internals —
  `information_schema` filters the seam cannot mutate away) and `subprocess.run` kwarg
  spellings observable only through behavior the tests already pin.

No code or test change is pending from this rerun: the rate passes and the remaining
classes are plumbing/equivalence or belong to T02's real-container fidelity. If the lead
wants the plumbing classes killed inside the gate, the fix is owner-level (mark a
restore-test contract M), not more unit tests.
