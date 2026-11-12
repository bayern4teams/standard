# P1-S06 tests fail before the implementation (L3)

Run on the server clone `standard-b` at 215095ad2 (the tests as committed; `std run` on a confirmed
binding still prints "not implemented"): `pytest -q -p no:randomly --runxfail tests/contract/p1_s06`,
10 failed in 14.87 s. Log: `~/std-run/b-s06-test-1.log`.

The fixtures and the setup of every test ran without error before the failing line: the container
fixtures (`refdb`, `src_pg`, `work_db`), the generated source table, the confirmed binding, the
planted `skill` entities (the binding passes `require_confirmed`, so the command reaches its
"not implemented" line). Each test fails at its first `std run`, for the missing behaviour only.

| Test | Failure |
|---|---|
| T01 first run N calls, second run none | `AssertionError: std run exited 2: std run: not implemented in this version` (first `w.run_ok()`) |
| T02 seven new values | same |
| T03 new alias, only non-final values run again | same |
| T04 two concurrent runs | `AssertionError: the first run ended without holding the lock: std run: not implemented in this version` (`pg_locks` never shows the lock of step 2) |
| T05 one event per mapping row | `AssertionError: std run exited 2: ...not implemented` |
| T06 mapping as of t1 | same |
| X01 counts per state | same |
| X02 fingerprint follows alias and policy | same |
| X03 `--tiers 1-3` | `AssertionError: std run: not implemented in this version` / `assert 'tier 1 arrives in Phase 2' in 'std run: not implemented in this version\n'` (exit code is non-zero already; the message is missing) |
| X04 held lock | `assert 'run already active for binding' in 'std run: not implemented in this version\n'` |

## What a red run cannot show, and the checks made instead

The assertions after the first `std run` never execute in a red run. Two scratch checks on the
server (files outside the repository, `~/std-run/scratch-s06/`, not committed) covered them:

1. A helper check: `world` (source rows, 150k-style `bulk` insert, planted entities), `plant_alias`
   (event above every ID of `ref.applied_event`, sequence moved past it), `new_policy_version`,
   `clock`, `lock_held` with a session holding `pg_try_advisory_lock(hashtext('std.run'), id)`, and
   the cleanup of `ref.entity` and `ref.applied_event`: 1 passed.
2. A stand-in for the run (scratch code: the real P1-S02 `stream_binding`, then a plain Python
   decision loop written to the plan's steps 5-7 over the same tables) patched in place of
   `World.run_ok`, with the test bodies of T01, T02, T03, T05, T06, X01 and X02 run unchanged against
   it: 7 passed. So the post-run assertions are consistent with an implementation of the plan. The
   stand-in is not code of the repository and proves nothing about `std run` itself.
