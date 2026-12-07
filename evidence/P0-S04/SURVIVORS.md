# P0-S04 surviving mutants in core modules (03 §6)

Module `src/standard/db/migrate.py`, deep-profile gate rerun of 2026-12-07 after the lock-path
tests (`evidence/P0-S04/mutation.json`: 190 killed, 9 survived, kill_rate 0.955 vs the step's
0.90; the survivor NAMES shift between reruns because mutmut samples a varying number of
string-literal variants — the listing below covers every variant observed across the reruns, the
kill_rate does not move). The 17 `x__lock_timeout_error` no-test mutants and the six `_lock_timeout_error(...)`
call-site survivors of the previous rerun are killed: T90 drives a real table-lock timeout with
two named holders (one with the empty `application_name`, rendering `-`) and compares the whole
coded message, T93 drives the no-relation-holder arm through a pure advisory blocker
(`none found (they may have just ended)`), T91/T92 drive the bounded advisory wait and the CLI
exit path. Every survivor below is (draft reason — verifier + owner judgment) equivalent or
observable only on a branch no accepted test drives.

| Mutant | Change | Draft reason (equivalence / untested path) |
|---|---|---|
| standard.db.migrate.x_applied__mutmut_9 | `SELECT version, sha256 ...` becomes lowercase (observed surviving in the first rerun; equivalent either way) | SQL keywords and identifiers here are case-insensitive; the same rows come back (draft reason — verifier + owner judgment) |
| standard.db.migrate.x_migrate__mutmut_19 | `lockwait.acquire(..., url=url)` becomes `url=None` | the url only feeds the holder-naming lookup of the bounded wait; with the accepted `key_holder` predicate that lookup never finds a row for this advisory key (progress.md 2026-12-07 lead — src fix), and T91/T92 pin the resulting line, which the mutant produces identically (draft reason — verifier + owner judgment) |
| standard.db.migrate.x_migrate__mutmut_28 | `lockwait.key_holder("std.migrate")` becomes a different key string (also `key_holder(None)`, `"STD.MIGRATE"`, `"XXstd.migrateXX"` — the string-literal mutants of this call; numbers 28-30 shift between runs because the number of sampled string variants shifts) | same informational path: the holder string selects which pg_locks descriptor is named in the give-up line; T91 pins the `unknown (it may have just ended)` line every variant produces while the predicate lead stands (draft reason — verifier + owner judgment) |
| standard.db.migrate.x_migrate__mutmut_29 | a `key_holder` string-variant mutant (see the 28/30 line; the numbering of the variants shifts between gate runs) | same as that line (draft reason — verifier + owner judgment) |
| standard.db.migrate.x_migrate__mutmut_30 | a `key_holder` string-variant mutant (see the 28/29 line) | same as that line (draft reason — verifier + owner judgment) |
| standard.db.migrate.x_migrate__mutmut_36 | `SELECT set_config('lock_timeout', ...)` lowercased | SQL keywords are case-insensitive; the same GUC is set (draft reason — verifier + owner judgment) |
| standard.db.migrate.x_migrate__mutmut_53 | `split("\n", 1)` becomes `split("\n")` | only `[0]` is used; the first element is the same for any limit (draft reason — verifier + owner judgment) |
| standard.db.migrate.x_migrate__mutmut_56 | `split("\n", 1)` becomes `split("\n", 2)` | only `[0]` is used; the first element is the same for any limit above 0 (draft reason — verifier + owner judgment) |
| standard.db.migrate.x_status__mutmut_7 | `autocommit=True` becomes `None` | `status` runs one read query and closes the connection; with or without a transaction block it returns the same rows (draft reason — verifier + owner judgment) |
| standard.db.migrate.x_status__mutmut_9 | the `autocommit` argument is removed | same as above (draft reason — verifier + owner judgment) |
| standard.db.migrate.x_status__mutmut_10 | `autocommit=True` becomes `False` | same as above (draft reason — verifier + owner judgment) |
