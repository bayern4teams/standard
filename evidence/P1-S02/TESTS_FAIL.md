# P1-S02: why every contract test fails before the code exists

Run on the server clone at commit 85b6ca7 (tests only, no `src/standard/values/`):
`pytest -q -p no:randomly --runxfail --tb=line tests/contract/p1_s02` gave `47 failed in 22.88s`
(`exit 1`). 93 lines of the log say `ModuleNotFoundError: No module named 'standard.values'`
(one per failing test, from the call and from Hypothesis' replay); the one other failure is T05
below. The fixtures ran: each test built its source database (PostgreSQL 16.15 or ClickHouse
26.8.2.7), its `work_db` and its binding first; the import is the first call into the code.

| Test | Count | Failure |
|---|---|---|
| T01 `[po-atomic-join, po-json_array, po-delimited, po-native_array, cl-atomic, cl-native_array, cl-delimited]` | 7 | `ModuleNotFoundError: No module named 'standard.values'` at `p1_s02_helpers.py:402` (`from standard.values.stream import stream_binding`, in `Run.stream`) |
| T02 (same seven cases) | 7 | same, same line |
| T03 (`split_cell`: plan examples, P1-Q1 cases, delimited, properties) | 27 | `ModuleNotFoundError: No module named 'standard.values'` at `test_p1_s02_split.py` (`from standard.values.split import split_cell`) |
| T04 `[pg-atomic, pg-json_array, ch-atomic]` | 3 | same as T01, at the first `run.stream()` |
| T05 (2,000,000 rows, 500,000 distinct) | 1 | fixture and `VACUUM ANALYZE` ran; the child process failed: `AssertionError: the stream run exited 1` with `File ".../p1_s02_runner.py", line 13 ... from standard.values.stream import stream_binding / ModuleNotFoundError: No module named 'standard.values'` (the wrapper printed `MAXRSS_KB=33996` for the failed start) |
| T06 (`context_hash`: fixed contexts, order property, difference property) | 3 | `ModuleNotFoundError: No module named 'standard.values'` at `test_p1_s02_context_hash.py` (`from standard.values.stream import context_hash`) |

Pending: `P1-S02` is in `tests/pending.txt`, so without `--runxfail` each of these is an expected
failure (strict xfail).

## Long values (hash-based keys)

Run on the server clone at commit 0ffcf71 (test added, no fix):
`pytest -q -p no:randomly --runxfail tests/contract/p1_s02/test_p1_s02_long_values.py` gave
`3 failed in 7.96s` (exit 1, log `~/std-run/a-p1s02-long-fail.log`). All three show the missing
behaviour, not a typo or fixture error:
`psycopg.errors.ProgramLimitExceeded: index row requires 10328 bytes, maximum size is 8191`
(a btree unique key that holds the 10 KB value itself).

| Test | Count | Failure |
|---|---|---|
| `test_P1_S02_long_atomic_values_are_kept_apart_and_merged` | 1 | index row size error above |
| `test_P1_S02_long_multi_value_cells_are_kept_apart_and_merged[delimited, json_array]` | 2 | same |

## Round 2 — per-value failure of unstorable cells/values (owner decision 2026-12-03, RT-1/RT-2)

`tests/contract/p1_s02/test_p1_s02_bad_value_failure.py` (9 tests, 3 fixtures × assertions).
Local run at head 451a97a (no fix, `tests/pending.txt` not yet reopened):
`PYTEST_XDIST_AUTO_NUM_WORKERS=1 .venv/bin/python -m pytest
tests/contract/p1_s02/test_p1_s02_bad_value_failure.py -q --timeout=600` → `9 failed in 16.80s`
(exit 1, log `~/std-logs/q1-p1s02-rt-red-1.log`). Every failure is the RT-1/RT-2 defect itself —
`stream_binding` raises out of the run — not an import, typo or fixture error (the containers,
`work_db` migrations and the rt2 clean first run all executed).

| Test | Failure |
|---|---|
| `test_P1_S02_rt1_bad_json_cells_fail_only_themselves` | `psycopg.DataError: PostgreSQL text fields cannot contain NUL (0x00) bytes` at `run.stream()` (COPY of the `a\u0000b` part; the lone-surrogate cell in the same fixture is never reached) |
| `test_P1_S02_rt2_clickhouse_nul_value_fails_only_its_own_row` | same DataError — the clean first run passed, the run with the NUL value aborted |
| `test_P1_S02_rt2_clickhouse_nul_context_fails_only_its_own_pair` | `psycopg.errors.UntranslatableCharacter: unsupported Unicode escape sequence / \u0000 cannot be converted to text` (context JSON `{"country": "D\u0000E"}`) |
| `test_P1_S02_after_a_partial_failure_the_0018_guards_still_hold[rt1, rt2-nul-value]` | DataError NUL at the scenario's stream |
| `test_P1_S02_after_a_partial_failure_the_0018_guards_still_hold[rt2-nul-context]` | UntranslatableCharacter at the scenario's stream |
| `test_P1_S02_second_clean_run_marks_nothing_new_failed[rt1, rt2-nul-value]` | DataError NUL at the scenario's stream |
| `test_P1_S02_second_clean_run_marks_nothing_new_failed[rt2-nul-context]` | UntranslatableCharacter at the scenario's stream |

Pending: `P1-S02` is back in `tests/pending.txt` with this commit, so without `--runxfail` each
of these is an expected failure (strict xfail). The tests read the marker mechanism recommended
in `progress.md` (stdwork 0019: `split_status` CHECK +`'failed'`, `raw_variant.save_status`
default `'ok'`); with no 0019 they could not pass even if the run returned.
