# Test strategy: tests that prove the real system works

Decisions: #100 (written first and locked; mutation testing; real services; red team), #101 (containers + read-only acceptance), #106 (kill rates), #107 (GPU), #108 (where tests run), #109 (versions), #111 (two branches), #116 (real releases), #131–#135 (cloud run, [60-cloud-run.md](60-cloud-run.md)).

## 1. Principles

1. **Black box first.** Contract tests drive the system the way a user does, through the `std` CLI in a subprocess (`uv run std …`). They check the outcome **directly** in the database with their own SQL (AGENTS.md D1), not through the app's code.
   - Python-level contract tests are only for pure functions such as `norm_value`, `clopper_pearson_upper` and identifier quoting, which have no CLI.
2. **Independent oracle.** The expected result is computed by the test itself, from the input it generated and from authoritative data. It is never taken from the implementation.
   - Example: a tier-0 test computes "which values have exactly one trusted entity name" with its own SQL on `stdref`, then compares that with `value_mapping`.
3. **Randomized inputs.** Fixture source tables are generated per run from a random seed. The seed is printed and stored in the evidence, so a failure can be reproduced.
   - An implementation can't hard-code answers, because the values change every run.
   - Hypothesis covers the pure functions.
4. **Real services only.** PostgreSQL 17 + pgvector, PostgreSQL 16, ClickHouse 26.8.2.7, Argilla 2.8.0, libpostal, and the owner's GPU endpoint. Mock libraries are banned (§4).
5. **Locked before code.** Contract tests are merged before the implementation exists, and they must fail first (§2).
6. **Every claim has evidence.** Each run writes machine-readable evidence (§8). The red team re-runs everything itself (I4).

## 2. Pending steps and the "must fail first" rule

`tests/pending.txt` has one step ID per line. It is locked; the only allowed change is described in 00-README stage 4.

`tests/conftest.py` (written in P0-S01, then locked) does this for every test collected under `tests/contract/p<x>_s<yy>/`:

- If the test's step ID is in `pending.txt`, it adds `pytest.mark.xfail(strict=True, reason="pending step")`.
  - The test **must fail**. If it passes, strict xfail turns it into a failure, which proves a test that passes without code is worthless and must be rewritten.
  - An **error** (a fixture or setup failure) is not an xfail, so CI fails. This proves the test infrastructure works.
- If the step is not pending, the test runs normally and must pass.

Contract tests import `standard.*` **inside the test body**, never at module top level, so that collection works before the code exists.

The test writer must show in the PR, for every test, the failure reason: a missing command, module, table or column, or a wrong value. A test that fails only because of a typo in the test is rejected by the owner.

## 3. Containers (`tests/support/containers.py`, locked)

| Fixture | Scope | Image (02 §1.2) | Notes |
|---|---|---|---|
| `refdb` | session | pgvector pg17 | runs `docker/refdb/init/01-databases.sql`, then `std db migrate` |
| `refdb_loaded` | session | same, on a named volume `std-test-refdb-<manifest_sha8>` | full load of every active release in `STD_DATA_DIR` (§9). Reused across sessions while the manifest hash is unchanged; rebuilt otherwise |
| `src_pg` | session | postgres 16.15 | source fixture database |
| `src_ch` | session | ClickHouse 26.8.2.7 | source fixture database |
| `argilla` | session, marker `review` | compose stack from `docker/argilla/compose.yml` with a test project name | |
| `libpostal` | session, marker `libpostal` | `normalization-libpostal` (local) | the fixture checks the image ID is `99103e2b82da`; if not, it stops with "image changed, ask owner" (#104) |
| `work_db` | function | a fresh `stdwork_<rand>` database created on `refdb` and migrated | per-test isolation of the work state |
| `env_file` | function | writes a temporary `.env` (mode 600) pointing at the containers | |

Rules:

- Every container is started with its pinned digest, including testcontainers' Ryuk reaper: the fixtures start the pinned Ryuk (02 §1.2) themselves, bound to 127.0.0.1, with testcontainers' own reaper off (#142, refined by #144). The fixture asserts the running image digest and records it in the evidence.
- Ports bind to 127.0.0.1 only.
- Containers use labels `std.test=1`. Teardown removes only containers and volumes with that label, except the cached `std-test-refdb-*` volume (B4).
- Before starting `refdb_loaded`, the fixture checks free disk (G2). Below 3× the release folder size, it fails with a message naming the free and needed space.

## 4. Guards (`scripts/guards/`, locked, run by `verify.sh` and CI)

| Guard | Fails when |
|---|---|
| `check_no_mocks.py` | an AST import of `unittest.mock`, `mock`, `pytest_mock`, `responses`, `respx`, `vcr`, `httpretty`, `pytest_httpx`, `freezegun` or `time_machine` anywhere in `src/` or `tests/`; the `monkeypatch` or `mocker` fixture used in `tests/`; a class named `Fake*`/`Stub*`/`Dummy*` in `src/` |
| `check_contract_untouched.sh` | on `impl/*`: any change vs `origin/main` under `tests/contract/`, `tests/support/`, `tests/conftest.py`, `tests/acceptance/`, `scripts/guards/`, `scripts/verify.sh`, `scripts/mutation_gate.py` or `.github/`; adding or changing any `conftest.py` outside `tests/unit/` and `tests/property/`, `pytest.ini`, `tox.ini`, `setup.cfg`, the `[tool.pytest.ini_options]` table of `pyproject.toml`, or any `.py` or `.pth` file in the repository root (#145); the `[build-system]` and `[tool.uv]` tables of `pyproject.toml` (#148); any change under `.githooks/`, or to `scripts/refresh_graphs.py`, `scripts/check_docs.sh` or `scripts/check_docs_line.sh` (#149; one exception: commit `37a0f05` on `impl/phases-0-3` may change `scripts/refresh_graphs.py`, with a C5 comment in the guard, review 2027-04-24, #151); any change to `tests/pending.txt` other than deleting exactly the line of the branch's step. On `test/*`: any change under `src/` |
| `check_test_quality.py` | in `tests/contract/` and `tests/acceptance/`: a test function without `assert` or `pytest.raises`; `assert True`, `assert <constant>`, or an assert whose expression contains `or True`; a `try:` whose `except` body is `pass`; `pytest.skip`, `skipif`, `xfail` or `importorskip` written by hand |
| `check_skips.py` | anywhere in `tests/`, a skip or xfail marker without a comment on the same line in the form `# C5: reason=<text>; approved=<owner, YYYY-MM-DD>; review=<YYYY-MM-DD>` |
| `check_sql_building.py` | in `src/`, a call to `execute`, `executemany`, `copy`, `query` or `command` whose SQL argument is an f-string, a `%` format, `.format()` or a string concatenation. SQL text is either a literal or a `psycopg.sql.Composed` built through `db/ident.py` (02 §6) |
| `check_no_secrets.py` | a staged file named `.env`; a line `*_PASSWORD=<non-empty>` or `*_API_KEY=<non-empty>` outside `*.example`; any value from the current `.env` found in the git diff |
| `check_new_todos.sh` (exists) | C4 |
| `check_contract_untouched.sh --cloud <base>` | in a cloud run (60-cloud-run.md §4, #132): any commit since `<base>` whose subject has no allowed prefix, or that changes a path its prefix may not change; any commit that changes `docs/implementation/*.md`, `docs/design.md`, `docs/decision-log.md` or `AGENTS.md`; without `<base>` it exits 2 naming the missing base (#199) |
| `check_cloud_deferred.py` | in `verify.sh --cloud`: a failed test in pytest's JUnit XML that is not in a deferral class of 60-cloud-run.md §5 (#131) |
| `check_evidence.py --cloud <base>` | in a cloud run: for a step with an `ACCEPT <step>:` commit since `<base>`, `evidence/<step>/TESTS_FAIL.md`, `verify.json` or `REDTEAM.md` missing, or a FAIL verdict in `REDTEAM.md` (#152) |
| `check_evidence.py` | on `impl/*`: `evidence/<step>/verify.json` missing, its `git_sha` not an ancestor of HEAD, or `REDTEAM.md` missing or with a FAIL verdict (#152) |

FAIL verdict (#152): the latest round of `REDTEAM.md` is the text before the first `## Round <n>` heading (older rounds are kept below it). It has a FAIL verdict when a table row's verdict cell is `FAIL`, when its `**Result:**` line has a FAIL count above 0, or when it has no `**Result:**` line. The word `FAIL` in a legend, in prose or in an older round is not a verdict.

## 5. GPU tests (marker `gpu`, decision #107)

- They read `STD_*_URL`, `STD_*_MODEL` and `STD_GPU_API_KEY` from `.env`. If a key is empty or `/health` does not return 200, the test **fails** with: "GPU endpoint <role> unreachable or not configured; owner must start <model> (90-owner-actions.md §5)". They never skip.
- `verify.sh` always runs them. GitHub Actions deselects them with `-m "not gpu and not refdata"` (#108). That is selection by marker in the CI file, which is locked, not a skip in a test.
- The fixture records the model IDs returned by `/v1/models` in the evidence.
- GPU tests don't assert model quality. They assert contracts:
  - response shapes
  - that retries and queueing happen
  - determinism settings (temperature 0, seed) are sent
  - the results are stored with the model ID and the prompt hash

Quality is the benchmark's job (P2-S09).

## 6. Mutation gate (`scripts/mutation_gate.py`, decision #106)

- Each step's contract folder contains a locked file `MUTATE.txt`, listing the source modules the step creates or changes and the test IDs marked **M** (mutation-eligible) in the step's test table.
  - M tests are fast tests: generated small inputs, no full reference load. Slow tests (full loads, GPU) are not M.
  - Each step also lists the unit and property tests the implementer added for those modules.
- The script runs `mutmut run` limited to the listed modules. Configuration lives in `pyproject.toml` `[tool.mutmut]`:
  - `source_paths = ["src/standard"]`
  - `pytest_add_cli_args_test_selection` = the M test IDs plus `tests/unit` and `tests/property`
- Then it parses `mutmut results` and computes per module: `kill_rate = (killed + timeout) / (killed + timeout + survived + no_tests + suspicious)`.
- It fails if a core module (02 §2) is below 0.90 or another module is below 0.75.
- Every **surviving mutant in a core module** must be listed in `evidence/<step>/SURVIVORS.md` with:
  - the mutant ID
  - the diff
  - why it is equivalent or harmless

  The owner reads this file before merging. The script fails if a core survivor is missing from it.
- **Spike in P0-S01:** prove that mutmut 3.8.0 runs tests that use containers. Mutants are forked, so DB connections opened in session fixtures may hang.
  - The README documents `process_isolation`. P0-S01-T09 must pass with the setting that works.
  - If no documented setting works, stop and ask the owner. Don't switch tools on your own.
- **CLI tests under mutation (#143).** mutmut records which test reaches which function only inside the pytest process, so a `std` subprocess is invisible to it. While mutmut drives the run (`MUTANT_UNDER_TEST` is set), `tests/support/cli.py::run_std` calls `standard.cli.main(argv)` in the test process instead: same arguments and `.env`, the working directory and environment restored afterwards, `SystemExit` turned into the return code, stdout and stderr captured. Every other run keeps the subprocess (§1).
  - `mutation_gate.py` fails, naming the test, when an M test in `MUTATE.txt` reaches no mutated function.
  - A step whose `MUTATE.txt` lists no module and no M test (for example P0-S02, which creates only `docker/` files) passes the gate without running mutmut, and `mutation.json` records `"modules": []` with the reason "no modules" (#167). A `MUTATE.txt` with modules but no M tests, or M tests but no modules, still fails. T09 covers both cases.
  - Trial first, in P0-S01: show that T01 and T10 now kill at least one mutant of `config.py` or `cli.py`. If they don't, stop and ask the owner.

## 7. Property tests (Hypothesis)

They go in `tests/property/`, written by the implementer. Contract steps also list required properties, which the test writer implements in `tests/contract/`. Settings:

- profile `ci`: `max_examples=200`, `deadline=None`
- profile `deep`: `max_examples=5000`, used by the red team
- `print_blob=True`

Every failing example is added as an explicit `@example`.

## 8. Evidence

`evidence/<step>/` is committed. It holds only counts, hashes, IDs, timings and statuses: never values from source rows or reference data (B6), and never credentials.

| File | Written by | Content |
|---|---|---|
| `verify.json` | `verify.sh` | step, git SHA, start and end time, host, image digests in use, random seed, per-suite counts (passed, failed, errors; skipped must be 0), guard results, mutation summary, GPU model IDs |
| `mutation.json` | `mutation_gate.py` | per module: totals, kill rate, threshold, survivors (IDs) |
| `SURVIVORS.md` | implementer | the justification per surviving core mutant |
| `sql/<name>.txt` | contract tests (via the helper `support.evidence.save_sql(name, sql, rows)`) | the SQL the test used and the resulting counts |
| `REDTEAM.md` | red-team verifier | one row per attack: ID, what was tried, the command, the expected result, the observed result (excerpt), PASS/FAIL |

## 9. Reference data in tests (#116)

- Loader contract tests read the **real** files from `STD_DATA_DIR/releases/<source>/<version>/`. Marker: `refdata`.
  - If a needed release is missing, the test fails with "release <source>/<version> missing: run `std refdata fetch --source <source>` (or the manual ESCO download, 90-owner-actions.md §2)".
- Facts asserted come from the verified examples in [ground-truth-guide.md](../ground-truth-guide.md) §6.3 and from the files themselves. Counts are recomputed by the test straight from the file with its own minimal parser (e.g. Python `csv`) and compared with the database.
- Edge cases (broken rows, wrong encodings, BOMs, duplicate keys, truncated archives) are written by test code into a temporary release folder, in each source's real format. They are generated, never copied from real data.
- GitHub Actions has no releases, so `refdata` tests are deselected there (#108); `verify.sh` runs them.

## 10. Acceptance on the real databases (#101, #110)

- `tests/acceptance/` (locked, marker `acceptance`) runs only with `verify.sh --acceptance`. It needs at least one `SRC_*` block in `.env`. The owner fills it ([90-owner-actions.md](90-owner-actions.md) §3).
- Every acceptance run uses **write mode R**, with the owner's read-only users. Proof that nothing was written:
  - **PostgreSQL:** take `pg_stat_user_tables` (`n_tup_ins`, `n_tup_upd`, `n_tup_del`) and `information_schema.columns` for the touched schemas before and after the run. Both must be identical.
  - **ClickHouse:** `system.query_log` for the app's user during the run window must contain 0 queries whose `query_kind` is `Insert`, `Alter`, `Create`, `Drop` or `Delete`. If the user has no access to `system.query_log`, compare `system.parts` (rows, bytes) and `system.columns` before and after instead.
  - The app's own check: in mode R, every write path raises `WriteModeError` before connecting with write intent. A contract test in P1-S04 proves this on containers.
- Results go to `evidence/acceptance-<date>/`: per database, profile counts, binding suggestions (IDs and counts), tier-0 resolution counts, and the no-write proof.

## 11. `scripts/verify.sh` (locked after P0-S01)

```text
verify.sh [--step ID] [--acceptance] [--no-gpu | --cloud]
  1. guards (all)                           → stop on failure
  2. ruff check, ruff format --check, mypy --strict src/
  3. pytest tests/contract tests/unit tests/property -n auto --timeout 3600 -m "not full_verify"
     (--no-gpu adds -m "not gpu"; it is only allowed in CI, and verify.json records it
      --cloud: the markers and the deferral check of 60-cloud-run.md §5, and the guards in --cloud mode
      with <base> = git merge-base origin/main HEAD; only in a cloud run (#131); verify.json records it)
  4. if --step: mutation_gate.py --step ID
  5. if --acceptance: pytest tests/acceptance
  6. only without --no-gpu and --cloud, and only when STD_VERIFY_NESTED is unset: pytest -m full_verify
     with STD_VERIFY_NESTED=1 (these tests run verify.sh themselves; the nested run skips this stage, #139)
  7. write evidence/<step or "full">/verify.json
     and copy the run's logs into evidence/<step or "full">/logs/ with every value in secrets.txt
     replaced by *** (#201); the secret scan of the run's own logs still fails the run
```

Plugin autoload (#148): every pytest run started by `verify.sh`, `tests.yml` or `mutation_gate.py` sets `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1` and loads with `-p` exactly the pytest plugins of the dev group in 02 §1.1 (pytest-xdist, pytest-timeout, hypothesis), under the names in each package's `pytest11` entry point. A new plugin needs a `TEST` commit.

Memory cap (G1): pytest runs under `systemd-run --user --scope -p MemoryMax=<half of RAM>` when available, otherwise `ulimit -v`. Containers have `mem_limit` set in their fixtures.

## 12. GitHub Actions (`.github/workflows/tests.yml`, added in P0-S01)

- Trigger: pull request, push to `main`, and `workflow_dispatch` (#135; the cloud lead starts it at each phase end, 60-cloud-run.md §7).
- Jobs:
  - guards (on `impl/phases-0-3`, in `--cloud` mode with `<base>` = `git merge-base origin/main HEAD`, #132; the checkout uses `fetch-depth: 0`)
  - lint and types
  - `pytest -m "not gpu and not refdata and not acceptance and not review_browser and not libpostal and not full_verify"` with Docker on `ubuntu-latest`. Containers are started by testcontainers, the same code as local runs.
- Private-repo minutes may cost money (B9). The owner accepted this with #108.
