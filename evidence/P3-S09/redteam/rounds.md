# Previous rounds

# P3-S09 red team, round 1

Head `7229f99` (IMPL code `0bec62e`, T03 fix `87f5eed`). Verdict: **not accepted**. One high and five medium findings.
Tools: graphs not used (one module, read directly). Server clone B, disk 53 GB free before and after, no leftover
container (`std-test-refdb*`, `std.rt=1`, `std.restore-test=1`: 0 each). No database of the owner was touched; every
dump is a few-row test database. Raw output: `redteam/raw-round1.txt`; the probe source:
`redteam/probes/test_rt_s09_round1.py` (runs in server clone B as a copy of the P3-S09 world).

Totals: 12 pass, 12 fail, 2 limit, 0 owner (notes only), 1 deferred (local).

## Re-run (I4)

`bash srv-test.sh rt-s09-r1 tests/contract/p3_s09`: `6 passed in 19.44s`. I did not re-run `verify.sh` or the
mutation gate (the lead ordered the contract run and probes only).

## Findings

| ID | Sev | Finding |
|---|---|---|
| F1 | high | The shared lock is not built. `grep std.global src/` finds it only in `ops/backup.py`. The plan makes every writing command hold `pg_advisory_lock_shared(hashtext('std.global'))`. Without it, a backup under a writer is not a consistent pair: R03. |
| F2 | medium | A backup that died mid-way leaves a folder that becomes "the newest": R12, R04. |
| F3 | medium | A killed `restore-test` leaks its container for good: R13. |
| F4 | medium | `prune` deletes any directory named `YYYYMMDD-HHMMSS`, made by the tool or not; a symlink so named aborts the command after the dumps: R09, R10. |
| F5 | medium | Backup folders and dumps follow the umask: world-readable dumps of personal data under the usual 022: R14. |
| F6 | medium | Test: T02 never asserts that the orphan-check ran or was 0 (plan T02: "orphan-check is 0"): R19. |
| F7 | low | The SHA-256 pre-check does not require both dumps in `SHA256SUMS`; a missing `SHA256SUMS` or a manifest without a database is a traceback and records no event: R04, R05, R07. |
| F8 | low | `Fix:` text of the CLI says "start docker/refdb" for every `psycopg` or dump error (disk full, bad lock value): R21, R22. |
| F9 | low | Two backups started together: the second dies with `FileExistsError` when the first ends in the same second (folder name has a 1 s resolution): R20. |

## Attacks

| # | Attack | Result | Evidence |
|---|---|---|---|
| R01 | Contract tests of the step, once, on the server | PASS | `6 passed in 19.44s` |
| R02 | Backup holds the data: backup, restore the dumps into my own container (label `std.rt=1`), compare count and md5 of every row text of all 48 tables with the source | PASS | `stdref: tables=17 differing=[]`; stdwork: 31 tables, only `work.decision_event` differs, 18 live vs 17 restored: the live copy holds the `ops.backup` event written after the dump (expected, plan order dump, then event) |
| R03 | Backup under concurrent writes: a writer inserts every 2 ms into a stdwork table while `std ops backup` runs, then `restore-test` (D1: both numbers from SQL in the manifest and the restored copy) | FAIL (F1, high) | manifest `rt_conc=52`, live after 147; `restore-test` rc=1 `row count differs in stdwork public.rt_conc: manifest 52, restored 124`. Harm: the counts come from one statement, each dump from its own snapshot, the two databases at three different moments; a production run that writes during the backup gives a false restore-test failure now and a cross-database inconsistency (stdref vs stdwork) that no check sees. The lock that prevents it is the unbuilt half (implementer report item 7; code comment `ponytail: the writing commands do not take the shared lock yet`) |
| R04 | `SHA256SUMS` deleted from the newest folder, `restore-test` | FAIL (F7) | rc=1, `FileNotFoundError ... SHA256SUMS` traceback, `ops.restore_test` events added: 0 |
| R05 | `SHA256SUMS` emptied and one byte flipped in a dump, `restore-test` | FAIL (F7) | rc=1 only because `pg_restore` choked (`pg_catalog.retval ... does not exist`); no SHA-256 message. An empty or partial `SHA256SUMS` turns the pre-check off |
| R06 | Dump truncated to 60 %, `SHA256SUMS` lists only MANIFEST | PASS | rc=1 `pg_restore: error: could not read from input file: end of file`, one `restore of ... failed` problem, container removed |
| R07 | `MANIFEST.json` without one database (sums rewritten) | FAIL (F7) | rc=1, `KeyError: 'stdwork_...'` at `backup.py::_restore_and_compare` (line 316), events added 0, no container left |
| R08 | `MANIFEST.json` with all counts removed (sums rewritten) | PASS | rc=1, `row count differs ... manifest None, restored 0` for each table |
| R09 | Prune: two folders `20200101-120000`, `20200102-120000` made by me with `holiday.jpg`, no `SHA256SUMS`, then a backup | FAIL (F4) | first-of-month kept; the second one (not made by the tool, no `SHA256SUMS`, no `MANIFEST.json`) `kept=False`: deleted. The playbook line "deleting only files this tool created" is not met: nothing tests that a folder is a backup before `rmtree`. A BACKUP_DIR shared with camera or log folders named by date would lose them. The event lists it (`sha256: null`) |
| R10 | Prune: symlink `20200102-000000` to a folder outside, then a backup | FAIL (F4) | rc=1, `OSError("Cannot call rmtree on a symbolic link")`, `ops.backup` events added 0, new folder `20261118-023921` complete on disk; the target was not touched. Prune runs before the event, so any prune error (permission, immutable file) loses the `ops.backup` event and fails every night after the dump. Not LIMIT: any `OSError` in prune takes the same path |
| R11 | Retention boundary and edges (pure function, my own dates) | PASS | today 2026-11-18: `20261112` kept (today-6), `20261111` dropped (today-7), `20261101` kept (first of month) = the owner item 3 reading. `retention([], t)` = empty set. The newest backup is made today, so `prune` never drops it. Note: names `99999999-999999` and `00000000-000000` match the folder pattern and are kept forever (see R09) |
| R12 | `SIGTERM` to the process group mid-backup, then `restore-test` and another backup | FAIL (F2, medium) | folders `[023759 (good), 023800 (empty)]`; `restore-test` rc=1 `FileNotFoundError ... 023800/SHA256SUMS`, no event: the good backup is never tested while the empty folder is newest; next backup rc=0 and the empty folder stays. By code reading (not run): `_check_disk` sizes from `old[-1]`, an empty folder gives need 0, so the free-space check passes on any disk; a partial folder that is the first of its month is kept forever by `retention`. Lock was free after the kill (`pg_try_advisory_lock` true): PASS part. `except Exception` cleans only exceptions, not `SIGTERM`/`SIGKILL` |
| R13 | `SIGKILL` to the process group of `restore-test` once the throwaway container exists, then run `restore-test` again | FAIL (F3, medium) | `labelled containers left=1` after the kill; after the next successful run `still left=1`. Plan step 5 says "Remove the container (label-scoped)"; the code removes only the ID it started (`docker rm -f -v <id>` in `finally`), no sweep by `std.restore-test=1`. A cron timeout would leak one Postgres with a copy of the data and a published port each week. I removed my own leaked container |
| R14 | Permissions of the backup tree | FAIL (F5, medium) | umask 022: `b` 0755, folder 0755, `*.dump`, `MANIFEST.json`, `SHA256SUMS` 0644 (server umask 002 gives 0775/0664). The code sets no mode. Dumps hold names and addresses (personal data, ARCHITECTURE security row). Any local user can read them; no `chmod 0700`/`0600`, no `os.umask` |
| R15 | Hostile `BACKUP_DIR` `x y; touch PWNED $(id)` | PASS | rc=0, no `PWNED` file anywhere; every `docker`/`pg_dump` call is an argument list, no shell |
| R16 | Secrets: the admin password in stdout, `MANIFEST.json`, events `ops.backup`, `ops.backup_prune`, `ops.restore_test`, restore-test output | PASS | all `False` (checked as booleans, nothing printed) |
| R17 | The restore password is on the command line: `docker run -e POSTGRES_PASSWORD=<random>` | LIMIT | visible in `ps -eo args` during the run (`True`); random per run, bound to `127.0.0.1` on an ephemeral port, gone with the container. Another local user could read the restored copy during the test window. Needs a second local user, so not a finding on a one-user server |
| R18 | Orphan planted in stdref (`ref.applied_event 9200001`) before the backup, then `restore-test` | PASS | rc=1 `orphan-check of the restored pair: applied_event.event_id: 1`; the code works. The test does not prove it: R19 |
| R19 | Test check: T02 against a wrong implementation that skips the orphan check | FAIL (F6) | T02 asserts exit 0, one event, create/destroy actions, no container left. Nothing reads an orphan result, and it never plants an orphan; the plan T02 says "orphan-check is 0". An implementation without step 4 passes T02, T02a, T04 (the mutation gate has only T03, so it cannot see this). Needs a test that plants an orphan before the backup and expects non-zero (what R18 does) |
| R20 | Two `std ops backup` started at once | FAIL (F9, low) | rcs `[0, 1]`, second `FileExistsError ... /b/20261118-023818`, one folder; first ended in the same second as the second got the lock (small test databases). Folder name is `%Y%m%d-%H%M%S`, `mkdir()` has no retry |
| R21 | `STD_BACKUP_LOCK_WAIT_S` = 0, -1, abc, 3000000 | FAIL (F8, low) | 0/-1/abc: clean validation error rc=1. 3000000 (above 2147483 s): rc=1 `Fix: start docker/refdb, run std db migrate ... Detail: invalid value for parameter "lock_timeout"`; the fix text is wrong for this error |
| R22 | A failed write mid-dump (`ulimit -f 40`, a disk-full stand-in) | PASS | rc=1, `pg_dump of stdref... exited 1: write /dev/stdout: file too large`, `left=[]`: the half folder is removed. The `Fix:` text still says "start docker/refdb" (F8) |
| R23 | Restore never overwrites a non-test target (`--target`, hostile names) | PASS | no `--target` exists (`cli.py` `ops` has only `orphan-check`, `backup`, `restore-test`); `restore-test` always starts a new container, and its only write to a live database is the `ops.restore_test` event on stdwork |
| R24 | Database name from `STD_REF_URL` as an `pg_dump` argument; the dump server (compose project of the working directory) is not checked against the server of `STD_ADMIN_URL` | LIMIT | code read, not run: argument list, no shell; a name starting with `-` would be taken as an option, but the URLs come from the owner's `.env` (hostile code only). The two servers can differ if the cron runs in another folder: counts from one server, dump from the other, found only at `restore-test` |
| R25 | Global lock exit: backup while a holder has the shared lock | PASS | contract T01 (passes, `rc == 6`, no files written); `lock free after kill` also true |
| R26 | Test quality of T01-T04 | PASS | T03 expected set is the test's own calculation (first-of-month, last 7 days), shuffled input; T04 asserts the container was never made; no skip, no `xfail`; T03 fix `87f5eed` only changed the comment and the expected name (`20260820-030000` is in the input, `range(91)`) |
| R27 | DEFERRED (local): backup and restore of the real 40 GB refdb, restore-test disk and memory use | DEFERRED | `restore-test` has no disk check and no memory cap, and puts the data in an anonymous volume under the Docker root; with a 40 GB database this needs about the size of the dump decompressed on that disk. Command for the owner after a dry look at `df`: `cd <project folder> && std ops backup && std ops restore-test` with `BACKUP_DIR` on a disk of at least 2x the last dump |

## Owner notes (not counted)

- Day 7 back is out of "the last 7 days" (`20261111` is dropped on 2026-11-18). Owner item 3 of the implementer; the test writer chose the same.
- `prune` runs right after the new backup is written and before anything checks it; older dailies beyond 7 days go even if the new backup is bad. The plan orders it so; a `pg_restore --list` of the new dumps before prune would close it.
- The dumps hold no roles or grants (`pg_dump` per database, restore with `--no-owner --no-acl`): a disaster restore needs the role setup of `docker/refdb/init` run first, and `restore-test` does not exercise it.
- Concurrent backups, a failed run's folder, and kill-mid-run are not in the plan; F2, F3, F9 follow from it.
