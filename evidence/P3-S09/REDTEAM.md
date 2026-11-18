# P3-S09 red team, round 2

Head `2f3c26d` (code `0ce4c6f`; `c57f1f4e` after it changed only `HANDOFF.md`). Verdict: **not accepted**. No high finding;
three medium findings (F10, F11, F12 below). Round 1 is in `redteam/rounds.md`.
Tools: graphs not used (one module and `cli.main`, read directly). Server clone B, disk 133 GB free before and after, no
labelled container left (`std.restore-test=1`: 0; the five `std-test-argilla-*` containers are not mine). No database of the
owner was touched; the backup is of few-row test databases. Raw output: `redteam/raw-round2.txt`; probe source:
`redteam/probes/test_rt_s09_round2.py` (copied to server clone B, removed after the run). I did not re-run `verify.sh`
(the lead ordered the contract runs and probes only).

Totals: 12 pass, 6 fail, 2 limit, 1 owner, 1 deferred (local).

## Re-run (I4)

| Run | Result |
|---|---|
| `tests/contract/p3_s09` | 14 passed in 60.97s |
| `tests/contract/p3_s05` | 13 passed in 49.62s |
| `tests/contract/p3_s07` | 13 passed in 155.32s |
| `tests/unit/test_ops_backup.py` | 5 passed, 1 failed: `test_prune_deletes_old_dailies_and_reports_size_and_sha` (known: fixture has no `MANIFEST.json`; not a finding) |

## Findings (round 2)

| ID | Sev | Finding |
|---|---|---|
| F10 | medium | A `std ops backup` that waits for the exclusive lock and is killed with SIGTERM or SIGKILL leaves its Postgres backend waiting; that ghost waiter blocks every new writer until `lock_timeout` ends (default `STD_BACKUP_LOCK_WAIT_S` 3600 s). R2-06. |
| F11 | medium | The folder of a backup killed during the dumps (no `MANIFEST.json`) is never pruned and never reported: a leak of up to one dump per kill. R2-14. |
| F12 | medium | A prune error (file cannot be removed) after the dump gives a traceback, exit 1 and no `ops.backup` event, every night. R2-16. (F4 remainder of round 1, R10.) |
| F13 | low | A second `restore-test` removes the first one's container (label sweep): the first fails with "did not become ready". R2-18. |
| F14 | low | Tests of F1 cover 2 of the 7 locked command groups. R2-21. |
| F7b | low | Empty `SHA256SUMS` plus a damaged dump: `UnicodeDecodeError` traceback, no SHA-256 message. R2-13. (F7 remainder.) |

## Attacks

| # | Attack | Result | Evidence |
|---|---|---|---|
| R2-01 | Re-run of contract p3_s09, p3_s05, p3_s07 and unit file | PASS | see table above; p3_s05 runs `entity merge` and `events apply`, p3_s07 runs propagate, all through the locked `cli.main` |
| R2-02 | F1 shared vs exclusive: two writers at once | PASS | another process holds `pg_advisory_lock_shared`; `std events apply` rc=0 in 0.3 s, no wait line: shared locks do not exclude each other |
| R2-03 | F1 backup waits for a writer and blocks new writers; ordering | PASS | holder with shared lock, `ops backup` (wait 120 s): blocked, `pg_locks` = `ExclusiveLock granted=False, ShareLock granted=True`; a new `events apply`: blocked behind the backup and printed `std: waiting for std ops backup to finish...`. After the holder ends: backup rc=0 at +0.3 s, writer rc=0 at +0.5 s (backup first). One `ops.backup` event |
| R2-04 | F1 starvation of the backup / of queued writers: backup lock wait 8 s with a shared holder that never ends | PASS | backup rc=6 `a run is active; backup skipped`, no folder; the writer queued behind it ran rc=0 at +6.3 s while the holder still held the lock. The waiting backup does not starve (new writers queue behind it) and a timed-out backup frees the queue |
| R2-05 | F1 crashed holders release; message on wait | PASS | SIGKILL of an exclusive holder: `locks=[]`; `events apply` and `refdata seed` under an exclusive lock: blocked, stderr holds the waiting line; SIGINT to a waiting backup: rc=130, no ghost, next writer rc=0 in 0.3 s; killed waiting writers leave a `ShareLock granted=False` row that ends when the holder ends (`locks=[]` after release) |
| R2-06 | F1 SIGTERM / SIGKILL of a waiting backup, then a writer | FAIL (F10, medium) | SIGTERM: rc=143, `locks=[ExclusiveLock granted=False, ShareLock granted=True]`; the next `events apply` TIMEOUT after 25 s (also 40 s after SIGKILL). Postgres does not see the dead client while the backend waits for a lock, so the exclusive request stays queued and the shared-lock queue rule keeps all new writers behind it until `lock_timeout`. With the default 3600 s a cron `timeout` (SIGTERM) on a backup that waits for a long `std run` stops every writer for an hour, with the one waiting line only |
| R2-07 | F1 re-entrancy: nested writing paths (review pull -> propagate, release apply -> propagate, entity merge -> events apply, run -> everything) | PASS | by code: `grep std.global src/` finds it only in `ops/backup.py`; no `subprocess`, `Popen` or `cli.main` call in `src/standard` outside `ops/backup.py`; one lock connection per process (`writer_lock` in `main`), `dispatch` does not take it again, so no command waits on its own lock. Run: `entity merge` under the lock (merge, then `events apply`): rc=0 in 0.6 s, `pg_locks` empty afterwards; p3_s05 and p3_s07 pass. `run`, `release apply`, `review pull` not run end to end by me (the P3-S06/S07 contract paths are in the regression run) |
| R2-08 | Read-only commands do not take the lock | PASS | with an exclusive lock held: `db status`, `ops orphan-check`, `refdata status`, `entity at --help`, `release daily --dry-run`, `bindings list` all return in under 1 s with no wait line. `release diff`, `release impact`, `writeback plan` wait (locked "all", low: they may be read-only) |
| R2-09 | Writing commands that are not locked | OWNER | `writes()` over 41 command lines: not locked: `refdata fetch|prune|register-manual`, `review push`, `audit draw|pull|resume|report`, `vocab load|approve`, `bindings suggest|confirm|reject|set-context`, `writemode confirm`, `actions confirm`, `policy approve`, `model register`, `profile run`, `bench run`, `db migrate`, `ops orphan-check` (repair). Most write stdwork or stdref. The plan lists only 7 groups and the code comment says the same (`ponytail: review push, bindings, vocab write too; the plan omits them`), so the code follows the plan; the plan needs the list extended (or a rule "every command except the read-only list") |
| R2-10 | F1 probe of round 1, count against dump, with a writer that follows the lock (shared lock per batch of 10 inserts) | PASS | backup rc=0, `manifest rt_conc=30`, `restore-test` rc=0 `ok` |
| R2-11 | F1 probe of round 1 unchanged (raw SQL inserter every 2 ms, no lock) | LIMIT | manifest 87, restored 162, `restore-test` rc=1 `row count differs`. The lock is advisory: `psql`, a script or an unlocked command (R2-09) is not stopped. The counts still come from separate statements before the dumps (no single snapshot). Only deliberately outside code, plus the R2-09 owner item |
| R2-12 | F2 incomplete folders: newest is empty / has MANIFEST only / has SHA256SUMS and dumps but no MANIFEST; none complete | PASS | the first three: `restore-test` rc=0 and tests the older complete folder; only incomplete folders: rc=1 `BACKUP_DIR holds no complete backup. Fix: run std ops backup first`, no event (note: no event when none is complete; the run says "ok" about an older folder without naming the skipped one) |
| R2-13 | F2 event on failure; F7 remainder | FAIL (F7b, low) | a flipped byte in a dump: rc=1, one `ops.restore_test` event, `SHA-256 mismatch: ...dump differs from SHA256SUMS`, no container left. An empty `SHA256SUMS` plus the flipped byte: rc=1 with `UnicodeDecodeError ... subprocess.py _translate_newlines` traceback and no SHA-256 message (the pre-check is off for an empty file) |
| R2-14 | F4/F2 a backup killed during the dumps; later backups | FAIL (F11, medium) | SIGKILL after the folder appears: folder left (here no file yet). Renamed to `20200301-000000` and a new backup run: the old partial folder is still there (`prune` takes only folders with `MANIFEST.json`, which is written after the dumps). `restore-test` ignores it, nothing lists it. Each kill leaves up to one full dump on disk for good (40 GB for the real refdb), and the disk check does not count it |
| R2-15 | F4 symlink to a folder with `MANIFEST.json`, dangling symlink, plain file, all named like a backup | PASS | backup rc=0, the target outside is intact, nothing deleted |
| R2-16 | F4 prune cannot remove an old tool-made folder (`sub/` mode 0500 with a file) | FAIL (F12, medium) | backup rc=1 `PermissionError ... 20200215-000000/sub`, `ops.backup` events added 0; the new folder is complete on disk (`complete folders now` lists it). The prune runs before the event, so any prune error loses the event and exits 1 on every following night. The first of a month is kept: my first test used `20200201` and deleted nothing |
| R2-17 | F3 label sweep after SIGKILL of `restore-test` | PASS | after the kill 1 labelled container; after the next `restore-test` rc=0: 0 |
| R2-18 | F3 sweep vs a concurrent legitimate `restore-test` of another run | FAIL (F13, low) | second run started 0.2 s and 1 s after the first one's container appeared: first rc=1 `the throwaway container did not become ready`, second rc=0. At 2 s and 4 s both rc=0 (the sweep ran before the second container existed and the first was already past its wait). Code comment admits it (`ponytail: two runs at once...`); a manual run during the weekly cron is an accidental trigger. Needs a per-run label value or a lock |
| R2-19 | F3 sweep scope | LIMIT | a container of another project that carries `std.restore-test=1` is removed too; the label is this tool's own name, so only hostile or copied labels |
| R2-20 | F5 modes under umask 077 / 022 / 000 | PASS | folder 0700 and `*.dump`, `MANIFEST.json`, `SHA256SUMS` 0600 in all three. `BACKUP_DIR` itself follows the umask (0755 under 022, 0777 under 000); the dumps inside stay unreadable |
| R2-21 | Test quality: tests of F1 against a wrong implementation | FAIL (F14, low) | `test_..._F1_a_writing_command_waits...` runs `events apply` and `refdata seed` only. Removing `run`, `writeback`, `release`, `review pull`, `entity merge|split` from `LOCKED_GROUPS` or `LOCKED_COMMANDS` keeps every test green (by reading; I did not edit `src/`). No test of `release daily --dry-run` not locking. No hidden skip or `xfail` in `test_p3_s09_redteam1.py` (read the F1 test and the docstring only) |
| R2-22 | DEFERRED (local): backup and restore of the real 40 GB refdb, restore-test disk and memory use | DEFERRED | unchanged from round 1 (R27). Command for the owner after a `df`: `cd <project folder> && std ops backup && std ops restore-test` with `BACKUP_DIR` on a disk of at least 2x the last dump |
