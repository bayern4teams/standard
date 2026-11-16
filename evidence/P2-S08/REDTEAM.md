# P2-S08 red team, round 1

Scope: phases `tier0`, `tier1` (lexical), `tier3`; `rerank`/`tier2` skipped (owner, 2026-11-15). Commits TEST 92bb88e, IMPL 51d9aed.
Method: code read (`src/standard/match/phases.py`, `cli.py::run_command`, `match/tier3.py`, `match/tier1.py`) plus probes in `evidence/P2-S08/redteam/test_rt_p2s08.py`, run on the server (clone B) against real Postgres and fake HTTP model servers (no real model). Raw lines: `redteam/raw/probes_a.txt` (all probes), `redteam/raw/probes_b.txt` (re-run of the four probes with probe bugs). Graphs: not used (small files). The step's contract tests were not re-run by me; the 10 tests are the implementer's claim. Verdict: **PASS with 4 low findings, no FAIL on a guarantee.**

## Findings

| ID | Severity | Where | Finding |
|---|---|---|---|
| F1 | Low (FAIL: events "with counts") | `match/phases.py` `except BaseException` in `run` | A failing phase records `phase.end` with `processed: 0` even when work was stored. RT-03: tier3 fails on value 3 (HTTP 400): `work.suggestion` has 2 rows, `phase.end` says `{'error': 'ModelError', 'processed': 0}`. Same code path for tier1 (rows saved one by one). Fix: count what was stored (tier3.run/`_tier1` return the count via the exception or a counter). No test covers it. |
| F2 | Low (J11) | `cli.py::main` (`built` for `group == "run"`) | `std run --db NAME` (no phase) and `std run --phase tier1` (no target) print "std run: not implemented in this version", exit 2, no Fix. They are usage errors, not missing features. |
| F3 | Low | `cli.py::run_command` (`ids = [args.binding] if args.db is None ...`) | `--db X --binding N` silently ignores `--binding`; `--phase tier1 --tiers 5` fails on `--tiers` although tiers is ignored with a phase. Harmless, inconsistent. |
| F4 | Info | `models/gpuqueue.py` `QUEUE_SQL`, `phases.py` | Queue rows never leave: after the LLM came back and all 5 values had suggestions, `work.work_queue` still holds 5 `gpu_unavailable` rows (RT-07). They do not grow (one row per value and phase, `ON CONFLICT`), nothing reads them except the ordering. Documented as a `ponytail:` comment (std_app has no DELETE). |

## Attacks

| ID | Attack | Verdict | Evidence |
|---|---|---|---|
| A1 | AI tiers only suggest: grep for writes to `value_mapping` in `phases.py`, `tier1.py`, `tier3.py` | PASS | only SELECT joins. RT-10: after tier0 (paused) and tier1, `resolved` rows with tier > 0: `[{'n': 0}]` |
| A2 | tier0 phase obeys tier-0 rules and the pause (P1-S14) | PASS | RT-10: policy `tier0_paused` True (new version via `NEW_VERSION_SQL`): `{'ambiguous': 3, 'invalid': 1, 'needs_review': 8, 'unresolved': 6}`, 0 resolved; `pipeline.run` is called unchanged |
| A3 | `--phase` unknown, empty, `TIER1`, `tier-1` | PASS | RT-01: argparse `rc=2 invalid choice`, no state or event change (`state_same=True events_same=True`) |
| A4 | `--phase rerank` / `tier2` | PASS | RT-01: `rc=2 error: the phase rerank is not built in this version. Fix: use --phase tier0\|tier1\|tier3` |
| A5 | `--phase` repeated | PASS | `--phase tier1 --phase rerank`: last wins, rejected with the Fix |
| A6 | `--db` alone / unknown / `x' OR '1'='1` / `--binding` missing, negative, text / no target | PASS (F2, F3) | rc 2 (usage), rc 1 `no confirmed binding for database ... Fix:`, rc 1 `no binding 999999. Fix:`; SQL injection value is a bound parameter |
| A7 | Unconfirmed binding: `--binding` of a suggested one; `--db` with one suggested and one confirmed | PASS | RT-02: `rc=1 binding not confirmed: binding 1 is suggested. Fix: ...`, no events; `--db` runs only binding 2 (`confirmed: 2` sets, `suggested: 0`) |
| A8 | Re-run after completion: 0 model calls, nothing rewritten (T03) | PASS | RT-07 re-run `0 tier-3 suggestions`; RT-05 delta 0 calls; the contract test checks the request log |
| A9 | Re-run after a failed run | PASS | RT-03: re-run processes the 3 missing values, total 5 suggestions, no duplicate |
| A10 | Policy change (new version, new fingerprint) | PASS | RT-05: tier3 before tier1: `0 tier-3 suggestions`, 0 calls (silent, exit 0); tier1 again: 6 sets (2 fingerprints); tier3 again: 3 new suggestions, 6 in total over 2 fingerprints, mappings untouched |
| A11 | Concurrent `std run --phase` (3 processes) | PASS | RT-06: tier3: one `rc=0`, two `rc=1 run already active ... Fix:`, 3 suggestions, 3 chat answers, no duplicate. RT-06b tier1: same, 3 sets, no duplicate. The losers still record a `phase.start` and `phase.end` (with `error`): noise only |
| A12 | kill -9 mid-phase (process group, tier3, killed after 2 suggestions) | PASS (LIMIT) | RT-04: 2 suggestions stored, run row `running`, orphan `phase.start`. Re-run: STALE_SQL marks the old run `failed`, processes only the other 3 (6 POSTs), 5 suggestions, 0 duplicates. The orphan start can never get its end: unavoidable, LIMIT |
| A13 | Queued values first, mix, other phase's queue row | PASS | RT-07b: queue rows for values 1 and 4 (tier3) and 5 (tier1): job order `[1,4,0,2,3,5]` (each twice: 2 POSTs); the tier1 row does not count |
| A14 | Queue growth with failed runs | PASS (F4) | RT-07: 3 runs with chat answering 503: `/models` fine, exit 0, `5 values queued`, queue stays 5 rows (attempts 0 with retries 0); no growth |
| A15 | Endpoint check: /models 503, closed port | PASS | RT-08: `rc=5 start <model> on the GPU (90-owner-actions.md §5), then re-run`; zero events, zero model calls, state same |
| A16 | /models 404, HTML, JSON list, wrong model, 302 redirect | PASS | rc=1 with a Fix each (the server is up, the config is wrong: not exit 5); redirect is not followed |
| A17 | /models hangs | PASS (LIMIT) | read timeout 2 s: rc=5 after 2.4 s. At the default `STD_GPU_READ_TIMEOUT_S=120` the check takes 2 minutes before exit 5 (no short health timeout). LIMIT |
| A18 | /models body of 60 MB | LIMIT | rc=1; the error line `endpoint serves AAAA..., expected X` echoes the whole 60 MB id (`models/client.py::models`, P2-S02). Needs a hostile endpoint the owner configured |
| A19 | Events: skipped phase | PASS | RT-09: `tier3 skipped for entity type organization: ...`, rc=0, no events |
| A20 | Events: counts on failure | FAIL (F1) | RT-03 above |
| A21 | Events append-only | PASS | RT-09: `std_app` UPDATE/DELETE of `decision_event` and DELETE of `work_queue`: `InsufficientPrivilege`; events carry `actor std/system`, `subject_kind binding`, payload `phase`, `processed` |
| A22 | Hostile values in tier1: `''`, `%`, `_`, `'; DROP TABLE ...;--`, 100 000 chars, Turkish `İ`, Hebrew, RTL override, `\`, emoji, spaces | PASS | RT-11: `12 values with tier-1 candidates`, 12 sets, tables alive |
| A23 | Tests: weaker than the plan, hidden skip, copied expected values | PASS | `grep skip/xfail` in `tests/contract/p2_s08`: none. T02 asserts exit 5 and message, T03 asserts the request log. Gap: no test for the event count on failure (F1) |
| A24 | `--db` + tier0 with two bindings | DEFERRED (local) | not probed: needs the source world twice; `phases.run` calls `pipeline.run` per binding unchanged. Command: `pytest tests/contract/p2_s08 -k X04` |
| A25 | tier1 of a vector type with the embedder up | LIMIT | by design (`ponytail:` in `phases.py`): only lexical candidates, the embedder is only checked; P2-S04 skipped |

D1 checks with my own SQL: `SELECT count(*) FROM work.suggestion` = 2 against `phase.end processed 0` (RT-03); `work.work_queue` count = 5 after success (RT-07); `candidate_set` rows per fingerprint = 3 + 3 (RT-05).

Exit codes: 0 ok or skipped, 1 error (with Fix), 2 usage / not built, 5 endpoint down; consistent with `cli.py` constants.
