# P3-S09 red team, round 3

Head `3b5ceaf` (code `021068d`; probes at `e7fa65d`). Verdict: **not accepted**. No high finding. F10 and F12 (the order and
the `error` key) are fixed. F11 is still open (OWNER, round 3), and the F12 fix leaves two failure classes (F15 medium,
F16 and F17 low). Round 1 and round 2 are in `redteam/rounds.md`.
Tools: graphs not used (one module, read directly). Server clone B. No labelled container (`std.restore-test=1`) and no
probe folder left; no owner database touched (few-row test databases). Raw output: `redteam/raw-round3.txt`; probe source:
`redteam/probes/test_rt_s09_round3.py` (run with `-s <probe> tests/support` so that `tests/conftest.py` registers the markers).
I did not re-run `verify.sh` (the lead ordered the regression runs and probes of the round-2 fixes only).

Totals: 6 pass, 3 fail, 4 limit, 1 owner, 1 deferred (local).

## Re-run (I4)

| Run | Result |
|---|---|
| `tests/contract/p3_s09` + `p3_s05` + `p3_s07` + `tests/unit/test_ops_backup.py` (one invocation, tag `s09r3reg`) | 49 passed, 1 failed in 304 s: `test_prune_deletes_old_dailies_and_reports_size_and_sha` (known: fixture has no `MANIFEST.json`; owner item, not a finding) |

## Findings (round 3)

| ID | Sev | Finding and reproducer |
|---|---|---|
| F11 | medium, OWNER | The round-2 fix never deletes the folder of a killed backup in a real backup directory. `prune` takes a marked folder only when `f.name < min(keep)`. `retention` keeps the first backup of every month for good, so `min(keep)` is the first backup ever made; a partial folder from last month or yesterday is never older than that. The round-2 locked test passes because its directory holds only today's backup (then `min(keep)` is the new backup). Reproducer: `test_F11_partial_folder_with_old_monthly_kept`: plant a tool-made `20200101-000000`, plant `20200315-000000` and `20260101-000000` holding `.incomplete` and a dump; run `std ops backup` twice: both partial folders are still there. Control: the same partial without the old monthly is removed. Every SIGTERM/SIGKILL/SIGINT of a backup in the dump phase (cron `timeout`) leaves up to one dump for good. (`except Exception` does not catch SIGINT either.) The same holds for a complete folder that a kill left with the marker (see R3-07). The fix needs a rule (age, or: any marked folder that is not the running backup's) = plan change, OWNER. |
| F15 | medium | A prune failure that is not an `OSError` bypasses the F12 fix: no `ops.backup` event, a traceback, exit 1, and retention stops. Reproducer: `test_F12_prune_errors_other_than_oserror`: an old tool-made folder whose `SHA256SUMS` holds a byte `0xff` (bit rot): `std ops backup` rc=1 `UnicodeDecodeError ... 0xff`, new events `[]`, the new backup is complete on disk, second night the same, and an ordinary old daily that sorts after the damaged folder stays on disk (so the disk fills while every night fails). Cause: `prune` calls `sums()` (`read_text`, UTF-8) and the `except OSError` in `backup` does not cover `ValueError`. |
| F16 | low | A file with a non-UTF-8 name inside an old tool-made folder: the folder is deleted, then the event insert fails (`invalid input syntax for type json ... Unicode low surrogate`), so neither `ops.backup` nor `ops.backup_prune` is written, exit 1, and the error text says "run `std db migrate`" (wrong fix). Reproducer: `test_F12_non_utf8_file_name_in_old_folder` (file `b"caf\xe9.txt"`). Needs a stray file with such a name, so low. |
| F17 | low | A prune error half-way is under-reported and then forgotten. Reproducer: `test_F12_event_order_error_key_and_underreport`: old tool-made folder with `a.dump`, `z.dump` and an undeletable `m_sub/`: the `ops.backup_prune` event reads `{"error": "PermissionError ...", "deleted": []}` but `a.dump`, `z.dump`, `MANIFEST.json` and `SHA256SUMS` are gone (folder entries after: `['m_sub']`). The folder has no `MANIFEST.json` now, so `made_by_tool` skips it: the next run exits 0 without an `error` key (observed: rc=0 and no error key; the stuck folder itself was not printed, by code it stays) and the leftover is never reported again. The "every night" loudness that F12 asked for lasts one night. |

## Attacks

| # | Attack | Result | Evidence |
|---|---|---|---|
| R3-01 | Regression: contract p3_s09, p3_s05, p3_s07 and the unit file | PASS | 49 passed, 1 known failure (table above) |
| R3-02 | F10: holder with shared lock (a run), backup waiting (X queued), a writer (`events apply`) queued behind the backup; kill the backup with SIGKILL, SIGTERM, SIGINT | PASS | `locks=[ExclusiveLock False, ShareLock False, ShareLock True]` before the kill; after SIGKILL: queue cleared in 0.98 s, queued writer rc=0 at +1.1 s while the holder still holds; SIGTERM 0.99 s / rc=0 at +1.1 s; SIGINT 0.22 s / rc=0 at +0.3 s; `locks=[ShareLock True]` (own SQL on `pg_locks`). No ghost, writers not blocked, the kill takes about one `client_connection_check_interval` (1 s) |
| R3-03 | F10: two waiting backups, kill the first, end the holder | PASS | after SIGKILL `waiting=1` (only the second), `locks=[ExclusiveLock False, ShareLock True]`; second backup rc=0 and made its folder after the holder ended: no starvation, queue order kept |
| R3-04 | F10: SIGSTOP of the waiting backup (the process lives, the socket stays open), then a writer | LIMIT | writer blocked 8 s, `waiting=2`, writer rc=0 after SIGKILL of the stopped backup. Postgres sees a connected client, so the request stays until `lock_timeout`; only a frozen process or a dead network path does it, not a kill |
| R3-05 | Backup killed (SIGKILL) while it holds the exclusive lock: after the lock before the folder, in the dump phase, after `MANIFEST.json` | PASS | each time `waiting=0 locks=[]` 2 s after the kill, `events apply` rc=0, the next `ops backup` rc=0, `restore-test` rc=0 `ok`. States left: marker-only folder `{'20261118-070107': ['.incomplete']}` (dump phase), complete folder (after manifest: kill hit after the files were written); the folder-before-lock window was not hit (the backup was faster than the 2 ms poll) |
| R3-06 | F11: partial folder in the real retention shape (old monthly kept) | FAIL (F11, OWNER) | `entries=['20200101-000000', '20200315-000000', '20260101-000000', '20261118-070008']` after run 1, and the same plus a new one after run 2; control without the old monthly: `entries=['20261118-070009']` |
| R3-07 | F11: kill between the SHA256SUMS write and the marker removal (the state planted exactly as the code writes it: complete dumps, MANIFEST, SHA256SUMS, `.incomplete`) | LIMIT | window of microseconds. Fail-safe: `restore-test` ignores the folder and tests the older complete backup (`tested=['20261118-070010']`); with no other backup: rc=1 `BACKUP_DIR holds no complete backup. Fix: run std ops backup first` (right fix, wrong cause). The folder is a good dump that stays for good through F11 |
| R3-08 | F11: kill before the rename leaves `.new-<name>` | LIMIT | by code (`folders()` matches only `\d{8}-\d{6}`): never listed, pruned or tested; planted copy `.new-20200301-000000` was still there after two backups. The implementer's own `ponytail:` note; an empty folder and a marker; window of microseconds (not hit by the stage-2 poll) |
| R3-09 | F11: two backups that start in the same second (name collision with the folder that exists) | LIMIT | one run in 3: run 2 rc=1 and `.new-20261118-065941` left beside `20261118-065941` (rename onto a non-empty folder). Needs two backups within 1 s, which a real dump never allows; the tests wait 1.1 s for it |
| R3-10 | F12: event order and `error` key | PASS | own SQL on `work.decision_event`: ids 19 `ops.backup` then 20 `ops.backup_prune` with `{"error": "PermissionError: ... m_sub", "deleted": []}` (rc=1); success path: 21 `ops.backup`, 22 `ops.backup_prune`, no `error` key (rc=0). Same transaction, identity ids, order holds |
| R3-11 | F12: prune error that is not an `OSError` (damaged `SHA256SUMS`) | FAIL (F15, medium) | rc=1, `new events=[]`, `UnicodeDecodeError ... 0xff`; second night the same; ordinary old daily still on disk |
| R3-12 | F12: non-UTF-8 file name in an old tool-made folder | FAIL (F16, low) | rc=1, `new events=[]`, `old folder deleted=True`, `DataError ... Unicode low surrogate must follow a high surrogate` with the "run `std db migrate`" hint |
| R3-13 | F12: prune error half-way: what the event says against what is gone | FAIL (F17, low) | `deleted: []` while the folder holds only `['m_sub']` afterwards |
| R3-14 | D1: two claims with my own SQL against the containers | PASS | `pg_locks` for the advisory locks of the stdwork database (R3-02, R3-03, R3-05) and `work.decision_event` ids and payloads (R3-10); not taken from the code's own output |
| R3-15 | DEFERRED (local): backup and restore of the real 40 GB refdb, restore-test disk and memory use | DEFERRED | unchanged. Command for the owner after a `df`: `cd <project folder> && std ops backup && std ops restore-test` with `BACKUP_DIR` on a disk of at least 2x the last dump |

Test quality: the locked round-2 F11 test builds its world with one backup, so the old-monthly case of F11 is not covered
(a test that passes on the wrong rule "older than the oldest kept backup"). The locked F12 test plants an `OSError` only.
