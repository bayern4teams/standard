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
