# P0-S04 progress (#158)

## Test writer

Graphs (#164): graft cards (`graft/tests/support/*.md`, `graft/tests/conftest.md`) and the graphify report (`graphify-out/GRAPH_REPORT.md`) located `refdb`, `work_db`, `env_file`, `PgServer`, `WorkDb`, `write_env`, `_start_refdb`, `run_std` and `save_sql`. I then read `tests/support/containers.py`, `cli.py`, `evidence.py`, `tests/conftest.py` and `src/standard/cli.py` as raw files for their exact behaviour. codebase-memory-mcp was not needed.

Done:
- `tests/contract/p0_s04/test_p0_s04_migrate.py`: T01, T02, T03.
- `tests/contract/p0_s04/test_p0_s04_schema.py`: T04-T08.
- `tests/contract/p0_s04/MUTATE.txt`: module `src/standard/db/migrate.py`; M test T02.
- `tests/pending.txt`: `P0-S04`.

- WIP commit `e278b9a`. `verify.sh --cloud --step P0-S04` at that commit: 95 passed, 15 xfailed (7 P0-S03, 8 P0-S04), 0 errors; only the mutation gate fails, as expected (see `TESTS_FAIL.md`).
- Positive check in a scratch clone with a plan-literal implementation: 8 passed (see `TESTS_FAIL.md`).
- `TESTS_FAIL.md`.

The run left `evidence/P0-S04/verify.json` and `evidence/P0-S04/logs/` uncommitted, because they are not a TEST path.

Small choices I made in the tests (for the lead):
- T01 and T03 need a refdb with nothing migrated. The locked `refdb` fixture migrates in its setup, so they start their own container in the test body through the locked helper `support.containers._start_refdb(volume=None)` (pinned digest, loopback, `std.test=1`, docker/refdb/init) and stop it at the end. The other tests request `refdb` or `work_db` in the body with `request.getfixturevalue`, as P0-S02 T07 does, so a missing `std db migrate` fails the test, not its setup.
- T01 also checks `public.schema_migrations` directly: the version-1 row is `(1, 'core', <sha256 of the file>)` in both databases, and the second `migrate` leaves every row unchanged (including `applied_at`), which is how "applies nothing" is checked.
- T02 copies `src/standard/migrations` to a temporary folder, runs `std db migrate --target stdwork` with `STD_MIGRATIONS_DIR` on the test's own `work_db` (precondition: exit 0 with the unchanged copy), appends a SQL comment line to `stdwork/0001_core.sql`, and expects a non-zero exit with "edited after it was applied" in stdout or stderr, and `schema_migrations` unchanged.
- T03 starts both processes through `run_std` in two threads behind a `threading.Barrier`. "Exactly one row per version" is checked against the versions of the migration files on disk, so it still holds when later steps add migrations.
- T04 inserts its own action type (`test.p0_s04_t04_<hex>`) and one event as `std_admin`, so it does not depend on T08's seed. For `std_app` it expects `InsufficientPrivilege` (permission denied) for UPDATE, DELETE and TRUNCATE, not just any error, because D35 says "no UPDATE/DELETE rights" and the plan's SQL revokes them. For `std_admin` it expects an error matching "append-only" for UPDATE and DELETE, and checks the row is unchanged afterwards. It also checks that `std_admin` is a superuser.
- T05 and T06 write to the shared session `stdref` inside one transaction that they roll back. T06 takes `max(authority_id) + 1`, inserts version v1 `active`, and expects `UniqueViolation` on v2 `active` with `diag.constraint_name == 'authority_release_one_active'` (the index name in the plan's SQL), so the failure is the partial index, not `UNIQUE (authority_id, version)`.
- T08's list is the 29 codes for the actions D35 names, taken from the plan's migration comment (D35 names them in prose; each group in the test quotes its D35 phrase).
- Evidence: T01, T03, T04, T07 and T08 save their SQL with counts, versions, slugs and hashes only through `save_sql`.

Next: wait for the lead (open questions below).

Open questions (the tests keep the plan's literal reading):

1. **`std db status` output format.** The plan says only that status "lists `stdref 0001` and `stdwork 0001` as applied with SHA-256 checksums". T01 requires: each database name in stdout, and a line that holds the full 64-hex SHA-256 of the file together with "0001" and "applied" (case-insensitive). The checksum is the SHA-256 of the raw file bytes; 02 §5 does not say which bytes. Options: (a) keep this reading; (b) the plan fixes one line per migration, e.g. `<db> <NNNN> <slug> applied <sha256>`, and T01 checks that exact form. I recommend (a).
2. **`STD_MIGRATIONS_DIR` meaning.** T02 reads it as the folder that replaces `src/standard/migrations`, holding `stdref/` and `stdwork/`. Options: (a) that; (b) one folder per database. I recommend (a), the layout of 02 §5.
3. **T03 finds a missing advisory lock only by chance.** In the scratch clone without the lock, T03 failed 2 of 3 runs. Options: (a) accept, as the plan names two processes, and leave the lock to the red team; (b) a plan change: more processes or repeated rounds. I recommend (a).
4. **T08 scope.** It checks the 29 D35 codes only, not the 8 further codes of the plan's comment (`entity.seed`, `relation.add`, `writeback.undo`, `audit.pause`, `audit.resume`, `release.reject`, `merge.suggest`, `vocab.approve`), and not `applies_to_ref`. Options: (a) keep the literal T08; (b) also check the full comment list with its flags. I recommend (a).
5. **MUTATE.txt modules.** It lists only `src/standard/db/migrate.py`. 03 §6 says "the source modules the step creates or changes", and the step also changes `cli.py` (and may create `db/pg.py`). P0-S01 did not list `cli.py`. Options: (a) keep `migrate.py` only; (b) add `cli.py`. I recommend (a).

Follow-up for owner decisions #179, #181, #182 (2026-10-28, fresh test writer, Opus):

Graphs (#164): not used. The changes touch only the existing T04-T06 in `test_p0_s04_schema.py`, read raw; the grants and triggers were found with a text search of the two migration files (E3).

Done:
- T04 (#181): `std_admin` TRUNCATE fails; `TRUNCATE ... CASCADE` fails with "append-only".
- T05 (#179): `std_app` INSERT and UPDATE on `ref.entity_type`, `ref.authority`, `work.action_type` fail with "permission denied"; renamed to `..._T05_std_app_cannot_delete_entities_or_write_lookups`.
- T06 (#182): a `staged` and a `superseded` release coexist beside the active one.
- `TESTS_FAIL.md` section "T04, T05, T06 follow-up": T05 fails on the missing REVOKE; T04 and T06 pass on HEAD and fail on scratch-clone mutants; a scratch clone with the REVOKE in new migration files gives 8 passed.
- `tests/pending.txt` unchanged: the step is accepted, and a pending line would turn the passing T01-T03, T07, T08 into strict XPASS failures (as for the P0-S01 and P0-S02 follow-ups).

Next: the implementer adds the REVOKE in new migration files (stdref and stdwork); nothing else for the test writer.

Open question 6 (continues the list above). **T04 TRUNCATE as `std_admin` (#181).** A plain `TRUNCATE work.decision_event` as the superuser fails on the foreign keys from `outbox_state` and `source_db` (`cannot truncate a table referenced in a foreign key constraint`) before the trigger fires, so it can never fail with "append-only". The test checks that the plain form fails (any error) and that `TRUNCATE work.decision_event CASCADE` fails with "append-only". Options: (a) keep this; (b) the plan names `TRUNCATE ... CASCADE` explicitly in T04. I recommend (a) now and (b) in the next plan revision.

## Implementer

Graphs (#164): not used. The step creates new files (`db/migrate.py`, two SQL files) and changes `cli.py`, which I read in full as a raw file; the test-writer section above names the support helpers I read.

Done:
- `src/standard/migrations/stdref/0001_core.sql` and `stdwork/0001_core.sql`, extracted from the plan's SQL blocks by script (no retyping). The only addition to `stdwork`: the plan gives the action types as a comment, so I turned its 37 `(code,flag)` pairs into one `INSERT INTO work.action_type`.
- `src/standard/db/migrate.py`: runner as in 02 §5 (`public.schema_migrations`, advisory lock `hashtext('std.migrate')`, checksum check before anything runs, `-- no-transaction`).
- `src/standard/cli.py`: `std db migrate [--target stdref|stdwork|all] [--verbose]` and `std db status [--verbose]`. Both connect with the `STD_ADMIN_URL` login to the database named in `STD_REF_URL` (stdref) and `STD_WORK_URL` (stdwork), so the `work_db` fixture's `stdwork_<rand>` works.
- `tests/unit/test_migrate.py` (runner, real Postgres), one new case in `tests/unit/test_cli.py`; removed the `["db","migrate"]` row from `test_unbuilt_commands_exit_2` (that command is built now).
- `pyproject.toml [tool.mutmut]`: added T02.
- `README.md`: status line and quickstart.
- `tests/contract/p0_s04 --runxfail`: 8 passed. `tests/unit`: all pass. `ruff` and `mypy --strict src` clean.

- `verify.sh --cloud --step P0-S04` run 1: pytest green, mutation gate FAIL: kill rate 0.921 but 10 core survivors not listed. 9 are equivalent mutants (SQL keyword case, `split` limit, `autocommit` on a read), listed in `SURVIVORS.md`; 1 (`rsplit`) was real, and `test_the_marker_counts_only_on_the_first_line` now kills it.
- Run 2 after the fix: passed, kill rate 0.929 (117 killed, 9 survived, all listed). Evidence committed.

Open questions: none that block. The docker daemon was down at the start of the session; I restarted it with `dockerd` as `scripts/cloud_setup.sh` does.

## Red team (round 1)

Graphs (#164): not used; the step is one 135-line module and two SQL files, read raw.

Done: `verify.sh --cloud --step P0-S04` re-run (116 passed, 7 xfailed = P0-S03 pending, mutation 0.929, same 9 survivors with profile `deep`); privilege matrix and trigger attacks; one-active index; RT-DATA-01; 8-process concurrent migrate (10 trials, 0 broken); runner attacks (edit, transaction, no-transaction, file set, SIGKILL, raw bytes); 20 wrong implementations on a scratch clone; SURVIVORS.md equivalences checked with own SQL; `REDTEAM.md` written: 18 PASS, 2 FAIL, 3 LIMIT, 6 OWNER, 1 DEFERRED.
Round 2 (re-check of RT-S04-12 and RT-S04-13 at `e1a2062`): both PASS; `REDTEAM.md` now holds round 2 (2 PASS, 0 FAIL, 3 LIMIT, 6 OWNER, 1 DEFERRED, the last three groups carried from round 1); round 1 is in `redteam/rounds.md`. Removed the `STD_REF_READER_PASSWORD` literal from the two other attack scripts.
Open questions: none (the OWNER rows carry their options in `REDTEAM.md`).

## Implementer (follow-up #179, #181, #182)

Graphs (#164): not used; two new SQL files, plus one renamed file in a unit test, read raw.

Done:
- New migrations `stdref/0003_lookup_read_only.sql` (`REVOKE INSERT, UPDATE ON ref.entity_type, ref.authority FROM std_app`) and `stdwork/0002_lookup_read_only.sql` (same on `work.action_type`). 0001 files untouched (checksummed). #181 (T04) and #182 (T06) needed no code: both tests pass on the existing schema.
- `tests/unit/test_migrate.py`: the CLI failing-migration test used `stdwork/0002_bad.sql`, which now collides with the real 0002; it uses 0003.
- `pytest tests/contract/p0_s04 tests/contract/p0_s05 tests/unit`: 295 passed (T05 passes).

Next: `verify.sh --cloud --step P0-S04` once with P0-S05 (see `.handoff/`). Open questions: none.

## Implementer (#291 Q3 follow-up, 2026-12-05)

Graphs (#164): none for this cwd; raw files (the P0-S12 brief carried the scope).

Done: T07's `ENTITY_TYPES` pin widened 12 -> 13 with the one added line `"employment_type": False`
(cites `#291 owner 2026-12-03 Q3`), alongside the new `stdref/0011_employment_type_entity.sql` row,
in the P0-S12 IMPL commit (`pytest tests/contract/p0_s04 -q`: 8 passed). The forced p1_s01 T04
fallout and the stdwork match_policy decision are recorded in `evidence/P0-S12/progress.md`
(question 18). Open questions: none for P0-S04 itself.


## Mutation gate rerun 2026-12-05 (RT-ALL-02-style refresh): BLOCKED, environment

Gate runs for this step (`scripts/mutation_gate.py --step P0-S04`, sequential, gate lock respected):

- Deep profile (the RT-ALL-02 mechanism is `pytest_add_cli_args = ["--hypothesis-profile=deep"]` in
  `[tool.mutmut]`, applied temporarily and reverted; there is no env-based selection — the gate
  deliberately strips `PYTEST_*`, P0-S01 harness): three attempts, each killed by the gate's own
  300 s no-progress rule inside `mutmut run`'s `Running stats`. Cause: the `std-test-*` volumes were
  purged after earlier steps and today's migrations (stdref 0011, stdwork 0020) changed
  `refdb_cache_key`, so the `refdb_loaded` fixture reloaded every active release — 38 min of silent
  `std refdata load` (warm probe afterwards: `1 passed in 2296 s`, `~/std-logs/q5-refdb-warm.log`).
  After that the volume is loaded and reusable.
- `ci` profile (pyproject as committed): stats reached `107 passed, 1 error in 67.37s` — error at
  setup of `tests/contract/p1_s07/test_p1_s07_recovery.py::test_P1_S07_T03_1201_values_make_exactly_3_http_calls`:
  `normalization-libpostal:latest: config digest missing is not 673d476e6c91: image changed, ask
  owner (#104)`. The owner-local, never-pull libpostal image (#104) is absent from this machine's
  docker store (last complete stats: `~/std-logs/impl-p3s07-gate.log`, 2026-12-03). `mutmut run`
  exits 1, stats never completes, so no verdict for `db/migrate.py` can be produced here.
  `evidence/P0-S04/mutation.json` was NOT rewritten (a failed run writes nothing); the previous
  evidence stands.

Owner items: restore the #104 libpostal image; after that, keep the loaded
`std-test-refdb-<key>` volume in place (or pre-warm it) before any gate run — purging it makes the
stats phase exceed the 300 s stall rule again. Logs: `~/std-logs/q5-gate-P0-S04*.log`,
`~/std-logs/q5-sel-diag.log`.


## Mutation gate rerun 2026-12-07 (deep profile; remote libpostal #296): BLOCKED, harness — the stats selection does not pass under deep

Both Dec-05/-06 blockers are cleared: libpostal now runs REMOTE (decision #296, `STD_LIBPOSTAL_URL`;
the local #104 image is deleted by owner order and any fallback path fails by design), and
`std-test-refdb-357229ba` survived the reboot warm and reusable (reuse probe `1 passed in 1.53 s`,
`~/std-logs/q7-refdb-warm.log`).

Gate runs with the deep profile (RT-ALL-02 mechanism, `pytest_add_cli_args = ["--hypothesis-profile=deep"]`
applied temporarily in pyproject, reverted, never committed): two clean attempts
(`~/std-logs/q7-gate-P0-S04.log`, `~/std-logs/q7-gate-P0-S04-retry1.log`), each killed by the 300 s
no-progress rule inside `Running stats`.

Root cause, py-spy stacks taken mid-hang (`~/std-logs/q7-pyspy-T06-evidence.txt`): mutmut's stats
pytest sits in `tests/contract/p0_s16/test_p0_s16_profile.py::test_P0_S16_T06_json_array_and_delimiter_shares`
— since 4de9882 T06 is an inner Hypothesis function that runs the DB-backed `std profile run`
(`run_std`) once per example, and deep raises `max_examples` to 5000 — under the gate's trampoline it
never finishes inside 300 s. The deadline that stops it in plain pytest does not help either, because
`deep` is registered without `deadline=None` (unlike `ci`): the deep selection already fails outside
the gate — `1 failed, 713 passed in 495 s`, T06 DeadlineExceeded (`~/std-logs/q7-sel-deep-diag.log`).
With T06 failing fast, the rest of the selection is healthy even under coverage.py
(`1 failed, 713 passed in 588 s`, slowest node 81 s, `~/std-logs/q7-cov-diag.log`), so stats would
otherwise complete. The same hang was reproduced for P0-S09 and P0-S12 (shared stats selection).

Owner/lead items (every fix touches a locked file): in `tests/conftest.py` register `deep` with
`deadline=None` (mirroring `ci`) or pin T06 with `@settings(deadline=None, max_examples=...)`; or drop
T06 from `[tool.mutmut] pytest_add_cli_args_test_selection`; or raise `STALL_S` in the LOCKED
`scripts/mutation_gate.py`. Until then no real-module gate run can complete stats under deep and no
verdict is producible on this harness.

`evidence/P0-S04/mutation.json` NOT rewritten (a failed run writes nothing); the previous evidence
stands (`db/migrate.py` kill_rate 0.94 PASS, core threshold 0.90, 9 equivalent survivors named in
SURVIVORS.md). Logs: `~/std-logs/q7-gate-P0-S04*.log`, `q7-sel-deep-diag.log`, `q7-cov-diag.log`,
`q7-refdb-warm.log`, `q7-pyspy-T06-evidence.txt`.


## 2026-12-07 deep rerun (RT-ALL-02, lead decision: T06 pin, commit ca3eb7f) — GATE RAN, BELOW THRESHOLD

The T06 deep-hang root cause is fixed (inner `@given` pinned to `@settings(max_examples=200,
deadline=None)`, ci-equivalent; `evidence/P0-S04/progress.md` Owner/lead items above are resolved).
Deep was injected as the RT-ALL-02 `pytest_add_cli_args = ["--hypothesis-profile=deep"]` in
`[tool.mutmut]` (temporary, reverted, never committed). refdb volume `std-test-refdb-357229ba`
pre-warmed and kept. Full log: `~/std-logs/q8-gate-P0-S04.log` (~23 min total).

Result (`mutation.json` rewritten by the gate): `src/standard/db/migrate.py` core,
**kill_rate 0.854 below 0.90 => FAIL** — totals killed 170, survived 12, no-tests 17.
12 survivors named with draft reasons in `SURVIVORS.md` (numbers renumbered vs the 0.94 run;
the four old `x_applied` keyword-case survivors are now killed under the wider deep selection).
Root of the shortfall is one untested path: the 17 no-test mutants are all
`x__lock_timeout_error__mutmut_1..17` and six survivors are its call-site mutations — no accepted
test drives `LockNotAvailable`, so the helper and its raise never execute. 170/182 (killed+killed-
or-survived only) = 0.934; covering the lock-timeout path is a test-writer follow-up, after which
the gate is expected back above 0.90. `TESTS_FAIL.md` untouched (that file records the pre-impl RED
phase; this run completed stats and mutmut cleanly — the failure is a kill-rate verdict, captured by
`mutation.json` + this note per the rerun convention). Gate process left no orphan mutmut children
(swept); stats' evidence sql side effects reverted before commit.
## 2026-12-07 test-writer follow-up: the lock-timeout path (RT-ALL-02 survivor class)

Graphs (#164): not used; raw files (`db/migrate.py`, `db/lockwait.py`, `cli.py`,
`tests/support/containers.py`, the p0_s04 contract tests) plus the SURVIVORS.md list above.

Done:
- `tests/contract/p0_s04/test_p0_s04_mutants.py` (T90-T92, house pattern of the p0_s03/p0_s16/
  p1_s04 `*_mutants.py` and their T9x IDs; new tests only):
  - T90: two competing sessions hold ACCESS EXCLUSIVE on their own user tables while one pending
    stdwork migration (own `STD_MIGRATIONS_DIR` root, `0099_lock_probe.sql`) runs through the
    runner with `lock_timeout="0.4s"`; the test compares the coded message in full (file, timeout
    text, every holder as `pid <p> (user <u>, application <a>, <state>)` from live
    `pg_stat_activity`, the Fix sentence), asserts the error is raised from
    `psycopg.errors.LockNotAvailable` and that `schema_migrations` is unchanged. This executes the
    whole `_lock_timeout_error` helper and its call site: the 17 no-test mutants and the six
    call-site survivors (mutters 69-74) get covering tests, and the full-message compare kills the
    message/format/holder-query mutants.
  - T91: a competing session holds `pg_advisory_lock(hashtext('std.migrate'))` on the stdwork
    database; `std db migrate` with `STD_LOCK_WAIT_S=1` prints the coded give-up line (#285-9) and
    exits 1; nothing is recorded.
  - T92: the same blocked-table scenario end to end through the CLI with the production default
    `lock_timeout` (10 s): `std db migrate` exits nonzero and writes the coded error line naming
    the holder pid to stderr (exit path).
  - Directory choice (lead asked): `tests/contract/p0_s04/`, not `p3_s07` — the card puts a step's
    tests under that step, and this is P0-S04's module and mutation evidence (p0_s04 `MUTATE.txt`
    lists `db/migrate.py`; this step's earlier follow-ups #179/#181/#182 also landed in p0_s04);
    p3_s07's contract dir covers the shared wait in its own command paths, not the migrate runner.
- `pyproject.toml [tool.mutmut]` selection: the 3 node ids added in a separate
  `IMPL P0-S04: mutmut selection for the new M tests` commit — a TEST commit may not change
  pyproject (`check_contract_untouched.sh` cloud mode), and every prior selection edit was an IMPL
  commit (244944e, 3ee7fb8, 03fd6c0).
- `pytest tests/contract/p0_s04/test_p0_s04_mutants.py -q`: 3 passed (`~/std-logs/q9-p0s04-mutants2.log`).
  The only waits are the real 0.4 s and 10 s lock timeouts the tests drive — no sleeps.

Lead/owner item (found while writing T91, `src/` is off-limits here): the holder predicate of
`lockwait.key_holder` matches `pg_locks` rows with `classid = 0`, but `pg_advisory_lock(k)` stores
the sign-extended bigint key split over (classid, objid): `hashtext('std.migrate')` = -893010330,
so the granted row has `classid = 4294967295`, `objid = 3401956966` (probed on the refdb image —
the predicate returns [] while the row is there). The migrate advisory give-up line therefore
always says "pid unknown (it may have just ended)": the holder pid can never be named for this
key, and `x_migrate__mutmut_30` (`key_holder("std.migrate")` -> `"STD.MIGRATE"`) is equivalent
under the current predicate — both give [], no test can tell them apart. T91 pins the observable
line and says in its docstring to name the real pid once the predicate is fixed. Suggested fix for
the owner: compare the full split key (`classid::bigint = ((hashtext(k)::bigint >> 32) & 4294967295)`
next to the existing objid arm) in `lockwait.key_holder`.

Next: the P0-S04 deep gate rerun (lead's schedule); the split-limit (53, 56) and x_status
autocommit (7, 9, 10) equivalences and mutter 30 remain the named survivors.

## 2026-12-07 — RT-ALL-02 deep rerun: PASS after T90-T93 (test-writer + lead)

- Gate (`scripts/mutation_gate.py --step P0-S04`, deep profile, `~/std-logs/q9-gate-P0-S04-d.log`):
  `src/standard/db/migrate.py: kill_rate=0.955 threshold=0.9 PASS` — 190 killed, 9 survived,
  `evidence/P0-S04/mutation.json`. The previous 0.854 shortfall (17 no-test mutants of
  `_lock_timeout_error` + the six call-site survivors) is closed: T90-T92 (test commit b6b20ad)
  drive the real table-lock timeout, the bounded advisory wait and the CLI exit path, and T93
  (5504afe) drives the `none found (they may have just ended)` arm through a pure advisory
  blocker that `_HOLDERS` cannot see. `pytest tests/contract/p0_s04/test_p0_s04_mutants.py -q`:
  4 passed in 16.3 s (`~/std-logs/q9-p0s04-mutants4.log`).
- Gate note for the owner: three back-to-back reruns of the SAME inputs listed different survivor
  NAMES (`x_migrate__mutmut_29` vs `30`, `x_applied__mutmut_9` in/out) while the rate stayed
  0.955 — mutmut 3.8's string-variant enumeration is not run-stable. SURVIVORS.md therefore lists
  every variant seen across the reruns, which the one-directional gate check accepts.
- Residual survivors (all listed and justified in SURVIVORS.md): the informational key/url
  arguments of the advisory wait (19, 28-30 — pinned by T91/T92 as the holder is unnameable until
  the `key_holder` predicate lead above lands), the lowercased SQL keyword (36, plus 9 in the
  first rerun), the `split("\n", 1)` limits (53/56) and the `status` autocommit arms (7/9/10).
