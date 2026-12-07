# P0-S04 surviving mutants in core modules (03 §6)

Module `src/standard/db/migrate.py`, deep-profile gate rerun of 2026-12-07 (`mutation.json`:
170 killed, 12 survived, 17 with no covering test; kill_rate 0.8542 — the "no tests" mutants count
against the rate). Mutant numbers shifted because `migrate.py` grew since the 0.94 run: the old
`x_applied` keyword-case survivors (4) are now killed, and `x_applied`/old-number entries below are
renumbered or gone. Every survivor below is (draft reason — verifier + owner judgment) equivalent or
observable only on a branch no accepted test drives.

| Mutant | Change | Draft reason (equivalence / untested path) |
|---|---|---|
| standard.db.migrate.x_migrate__mutmut_30 | `lockwait.key_holder("std.migrate")` becomes `"STD.MIGRATE"` | the holder string is the advisory-lock pg_locks descriptor, informational only; no accepted test asserts it (draft reason — verifier + owner judgment) |
| standard.db.migrate.x_migrate__mutmut_53 | `split("\n", 1)` becomes `split("\n")` | only `[0]` is used; the first element is the same for any limit (draft reason — verifier + owner judgment) |
| standard.db.migrate.x_migrate__mutmut_56 | `split("\n", 1)` becomes `split("\n", 2)` | only `[0]` is used; the first element is the same for any limit above 0 (draft reason — verifier + owner judgment) |
| standard.db.migrate.x_migrate__mutmut_69 | `_lock_timeout_error(None, m, lock_timeout)` | the call runs only when `psycopg.errors.LockNotAvailable` fires (lock_timeout under a competing holder); no test in the accepted selection drives a lock timeout, so the branch never executes (draft reason — verifier + owner judgment) |
| standard.db.migrate.x_migrate__mutmut_70 | `_lock_timeout_error(conn, None, lock_timeout)` | same untested LockNotAvailable branch; would crash formatting `m.version` only when that branch runs (draft reason — verifier + owner judgment) |
| standard.db.migrate.x_migrate__mutmut_71 | `_lock_timeout_error(conn, m, None)` | same untested branch; only the message would embed `None` as the timeout text (draft reason — verifier + owner judgment) |
| standard.db.migrate.x_migrate__mutmut_72 | `_lock_timeout_error(m, lock_timeout)` (conn dropped) | same untested branch; the arity shift would TypeError inside the except handler only if that branch ran (draft reason — verifier + owner judgment) |
| standard.db.migrate.x_migrate__mutmut_73 | `_lock_timeout_error(conn, lock_timeout)` (m dropped) | same untested branch; TypeError inside the except handler only if that branch ran (draft reason — verifier + owner judgment) |
| standard.db.migrate.x_migrate__mutmut_74 | `_lock_timeout_error(conn, m)` (timeout dropped) | same untested branch; TypeError inside the except handler only if that branch ran (draft reason — verifier + owner judgment) |
| standard.db.migrate.x_status__mutmut_7 | `autocommit=True` becomes `None` | `status` runs one read query and closes the connection; with or without a transaction block it returns the same rows (draft reason — verifier + owner judgment) |
| standard.db.migrate.x_status__mutmut_9 | the `autocommit` argument is removed | same as above (draft reason — verifier + owner judgment) |
| standard.db.migrate.x_status__mutmut_10 | `autocommit=True` becomes `False` | same as above (draft reason — verifier + owner judgment) |

The 17 "no tests" mutants (mutmut status no-test, not survivors) are all
`standard.db.migrate.x__lock_timeout_error__mutmut_1..17`: stats found no covering test for the
helper because no test drives `LockNotAvailable`. That untested lock-timeout path is the whole
shortfall (17 no-test + the six `_lock_timeout_error(...)` call-site survivors); restoring >= 0.90
is a test-writer task (drive a real lock timeout), not an equivalence-judgment task; see
progress.md 2026-12-07 rerun note.
