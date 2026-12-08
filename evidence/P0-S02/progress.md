# P0-S02 progress (#158)

## Test writer

Graphs (#164): graphify (`graphify query`) located `tests/support/containers.py` (the `argilla`, `libpostal`, `refdb` fixtures, `PgServer`), `tests/support/evidence.py` and the P0-S01 tests; `containers.py`, `conftest.py`, `verify.sh` and `mutation_gate.py` were then read as raw files (exact behaviour needed). graft and codebase-memory-mcp not needed.

Done:
- `tests/contract/p0_s02/test_p0_s02_docker.py`: T01-T07 (T01-T03 parametrized per service; T06 marker `libpostal`, T07 marker `review`).
- `tests/pending.txt`: `P0-S02`.
- `tests/contract/p0_s02/MUTATE.txt`: no modules, no M tests (comments only).
- `verify.sh --cloud --step P0-S02` at `9f4d416`: exit 1; 81 passed, 12 xfailed, 0 errors; only the mutation gate fails (see the open questions). `TESTS_FAIL.md` written.
- Scratch-clone positive check of T02-T05 for refdb (see `TESTS_FAIL.md`).

The run left `evidence/P0-S02/verify.json` and `evidence/P0-S02/logs/` uncommitted (not a TEST path).

Choices made in the tests (small and local, named for the lead):
- T01 copies `docker/<x>/` without any `.env` to a temporary folder, copies `.env.example` there as `.env` verbatim, and runs `docker compose -p std-test-config-<rand> --project-directory <copy> -f <copy>/compose.yml config --quiet`.
- T04 and T05 share one module-scoped refdb stack, a copy of `docker/refdb/` with project `std-test-refdb-<rand>` (never the owner's stack). Its `.env` is `.env.example` overlaid with fresh `gen.secret()` values for `POSTGRES_PASSWORD`, `STD_APP_PASSWORD` and `STDREF_READER_PASSWORD`, `REFDB_DATA_DIR` = a pytest temporary folder, and `REFDB_PORT` = a free loopback port, not 5433, which the owner's own refdb may hold. Shell variables of the same names are removed from compose's environment. The stack is started with `pull --policy missing`, then `up -d`. The 120 s of T04 count from `up`. T05, which has no time in the plan, waits up to 180 s (`START_TIMEOUT_S` of the fixtures).
- T02 and T03 assert at least one `image:` line and one `ports:` entry per file, so neither can pass on an empty file. T02's `:latest` regex runs over every line, comments included, as the plan says ("a regex over the files"). T03 reads the YAML and requires every entry to be a string starting with `127.0.0.1:`; the long syntax fails.
- T04 also asserts that stdwork does not have `vector` or `unaccent` ("installed in the right databases", read from the init SQL).
- T06 waits for health with `up -d --wait --wait-timeout 300` (the 300 s of the `libpostal` fixture; the plan gives no time) and never pulls.
- T07 polls `/api/v1/me` for 300 s after the `argilla` fixture returns, using the header `X-Argilla-Api-Key` (Argilla's API key header). It then expects `ConnectionRefusedError` on the first non-127 address from `hostname -I` (in this cloud, 192.0.2.2) at the fixture's port.

- `TEST P0-S02` commit `562b1a4`.
- T06 narrowed to the `/parse` shape of #168 (helper `_parse_labels`): a JSON list with one object per address, each with exactly `input` (equal to the address sent) and `components`, each component exactly `{"label": <str>, "value": <str>}`; the plan's label assertion is unchanged. The `ponytail:` comment is gone. Graphs for this change: graphify (`graphify query`) located T06 in `test_p0_s02_docker.py`; the lines were then read raw. Checked: `pytest --collect-only -m libpostal` collects T06; ruff check and format pass; `check_test_quality` and `check_no_mocks` pass; the helper accepts the #168 shape and rejects six other shapes (hand-written inputs, not the service). T06 itself was not run against libpostal (no image in the cloud, #169); with `--runxfail -m libpostal` it still fails on its image precondition.

Next: nothing; wait for the lead.

Open questions: 1, 3 and 4 are resolved by owner decisions, 2 by a lead call; 5 is the lead's call.

- 1 resolved by #166 (`.env.example` placeholder `REFDB_DATA_DIR=/path/with/enough/disk/refdb`, now in the plan text); T01 is unchanged.
- 2 resolved by a lead call in `docs/implementation/cloud/HANDOFF.md` (no owner decision): the implementer adds `docker/libpostal/.env.example` (`LIBPOSTAL_PORT=8090`), since T01 copies each service's `.env.example` and 90-owner-actions.md names that file; T01 is unchanged.
- 3 resolved by #168: T06 accepts only the `/parse` shape of the normalization project's `services/libpostal/server.py` (done, see above).
- 4 resolved by #167: the mutation gate passes a step whose `MUTATE.txt` lists no module and no M test, with `"modules": []` and the reason "no modules" in `mutation.json` (gate change and T09 in `WIP TEST P0-S01` commit `993e755`, closed by `TEST P0-S01` commit `ffdabf9`).

Original questions (kept for the record):
1. T01 [refdb] cannot pass as the plan is written. `.env.example` has `REFDB_DATA_DIR=` (empty) and the volume is `${REFDB_DATA_DIR}`, so `docker compose config` fails with `invalid spec: :/var/lib/postgresql/data: empty section between colons` (checked in a scratch clone). Options: (a) `.env.example` carries a placeholder path, as reference-data-setup.md §2.1 does (`/path/with/enough/disk/refdb`); (b) the compose uses `${REFDB_DATA_DIR:?set REFDB_DATA_DIR in .env}`, but that also fails `config` when the value is empty; (c) T01 also sets `REFDB_DATA_DIR` to a temporary folder. Recommendation: (a), an owner decision because it changes the plan's `.env.example` text; the test stays literal until then.
2. T01 [libpostal] needs `docker/libpostal/.env.example`, but the P0-S02 Files list names none. Options: (a) the implementer adds one with `LIBPOSTAL_PORT=8090`; (b) T01 runs libpostal without an `.env`. Recommendation: (a), since T01 says "for all three, with their `.env.example`".
3. T06: the plan does not give the `/parse` response shape. The test accepts a label as the value of a `label` field or as a key with a string value, anywhere in the response (marked `ponytail:`). Recommendation: the owner gives the shape from the normalization project, and the test is narrowed to that path. T06 is deselected in the cloud and cannot run here (no image).
4. Mutation gate for a step without modules or M tests: `mutation_gate.py --step P0-S02` fails with `cannot read mutmut's stats` (with no module, mutmut never runs), so `verify.sh --cloud --step P0-S02` stays at exit 1 even after a correct implementation. The gate is locked (03 §6); only P0-S01's TEST may change it (60-cloud-run.md §4). Options: (a) an owner-approved TEST change to the gate: no module and no M test means pass, recorded in `mutation.json`; (b) verify P0-S02 without `--step`; (c) an owner decision that a step without modules has no MUTATE.txt and no gate. Recommendation: (a).
5. T07 requests the locked `argilla` fixture inside the test body (`request.getfixturevalue`), so that a missing compose file is a call-phase failure (xfail), not a setup error. The same applies to `ComposeStack.up` in T04-T06. The side effect is that a broken Docker also shows as xfail while the step is pending. Recommendation: accept; the alternative, the fixture as a parameter, makes T07 a setup error before IMPL, which L3 rejects.

### T08 follow-up (#172)

Graphs (#164): graphify (`graphify query`) returned only plan nodes for P0-S02; the test file and the compose files were read raw (exact helpers and settings needed). graft and codebase-memory-mcp not needed.

Done:
- `test_P0_S02_T08_static_compose_settings` in `tests/contract/p0_s02/test_p0_s02_docker.py`, reusing `_copy_service` and `_compose` (T01's copy with `.env.example` as `.env`). It collects every missing setting and fails with one line per setting.
- T08 passes on the committed compose files; each of 11 single-setting changes fails it, naming the setting (table in `TESTS_FAIL.md`, section T08). `docker/` restored after each run, never committed.
- ruff check and format, `check_test_quality`, `check_no_mocks`: pass.

Choices made (for the lead):
- The `environment:` block is read from a second `docker compose config --format json --no-interpolate` run: the interpolated output merges `env_file: .env` (which has both keys) into `environment`, so a removed block is invisible there. "Passes" a role password = the raw value references the variable of the same name (`${KEY...}` or `$KEY`).
- Argilla services are chosen by image (`argilla/` in the image), per #172; at least one must exist. The Elasticsearch service is chosen by image too (last repository component `elasticsearch`); at least one must exist. refdb and libpostal are found by their service names from the plan's Files list.
- Sizes are compared as bytes: 1 GiB = 1073741824, 3 GiB = 3221225472 (what compose v5.6.1 emits for `1g` / `3g`).

Next: nothing; wait for the lead.

Open questions: none blocking. Not in T08 (not in the plan text): the red team's RT-OWN-05 also suggested a check that `config` fails when a password key is missing; T08 as specified checks the block's presence only.

## Implementer

Graphs (#164): not used. The step writes Docker and shell files only, with no code to look up; the contract test and `tests/support/containers.py` were read raw to see how the `argilla` fixture passes `.env`.

Done:
- `docker/refdb/` (compose.yml, .env.example, init/00-vars.sh, init/01-databases.sql.in), `docker/argilla/` (compose.yml, .env.example), `docker/libpostal/` (compose.yml, .env.example).
- T01-T03 pass with `--runxfail` (the `P0-S02` line in `tests/pending.txt` is deleted only in the last commit).
- Digests resolved with `docker buildx imagetools inspect` on 2026-10-25: elasticsearch:8.17.0 `sha256:2f602552...`, postgres:14 `sha256:8ab94f61...` (full values in `docker/argilla/compose.yml`).

Choices (small, local): the Argilla database password variable is `ARGILLA_DB_PASSWORD`; `.env.example` of Argilla has `USERNAME=argilla`, `WORKSPACE=standard` and empty `PASSWORD`, `API_KEY`, `ARGILLA_DB_PASSWORD`.

- T04, T05 pass (refdb started from the compose copy, 3 s, image already local). T01-T05 and T07 pass with `--runxfail`; T06 not run (#169).
- T07 passes: Argilla starts in the cloud (37 s test). First attempt failed: Elasticsearch exited with `Unrecognized VM option 'UseSVE=0'` (the official file's ARM-only option; the host is x86_64). Fix: `-XX:+IgnoreUnrecognizedVMOptions` on both Java option lines (see open question 2). The removed memlock ulimit (#133) caused no problem.
- Docker Hub answered 429 on the first pulls; the four Argilla images were pulled with retries, pins unchanged.
- The pending line is deleted in the last commit.

Next: verify.sh, then commit evidence.

Open questions:
1. libpostal "start check" (10-phase-0.md): the plan says `image: normalization-libpostal:latest` plus a start check of image ID 99103e2b82da, but names no file for the check. I put the check command in a comment of `docker/libpostal/compose.yml` and set `pull_policy: never`. The digest form cannot be resolved here (the image is not in the cloud, #169). If the lead wants an executable check (a script under `docker/libpostal/`), that needs a plan line.
2. Argilla Elasticsearch JVM option (not in the plan): the official file sets `-XX:UseSVE=0` in `ES_JAVA_OPTS` and `CLI_JAVA_OPTS`. On x86_64 the JVM stops: `Unrecognized VM option 'UseSVE=0'`. I added `-XX:+IgnoreUnrecognizedVMOptions` before it (keeps the official ARM option, harmless on x86). Alternative: delete `-XX:UseSVE=0` from both lines. Both are one-line edits; I chose the first because it stays closest to the official file. The plan's change list for the Argilla compose does not name either; please confirm or choose.

- `bash scripts/verify.sh --cloud --step P0-S02` at `2ac920e`: exit 0; 94 passed, 0 failed, 0 xfailed, 0 skipped, 0 errors; deferral 0; mutation gate passes with "no modules". Logs and `sql/` checked for passwords and API keys (grep for `*PASSWORD=`, `API_KEY=` values and 24-character tokens: none); `verify.sh`'s own secret scan passed.
- Not verified here: T06 (libpostal, #169, local), the `docker compose up` of libpostal, the libpostal image ID start check.

## Red team

Graphs (#164): not used. The step is Docker and shell files only (no symbols in the graphs); the 8 changed files and the contract test were read raw.

Done (round 1, Sonnet, #160): `REDTEAM.md` with 23 rows: 17 PASS, 1 FAIL, 0 LIMIT, 3 OWNER, 2 DEFERRED. Clean-clone `verify.sh --cloud --step P0-S02` exit 0 (94 passed); playbook attacks RT-ALL-01..06, RT-NET-01, RT-SEC-01, RT-SEC-04 (connect part); own attacks: hostile passwords, a missing `.env` key (FAIL: half-initialised refdb), empty values, other databases, 15 mutants. Raw outputs in `redteam/`. All `rt-s02-*` containers, volumes, networks and data folders removed.

Next: nothing until the lead sends the FAIL back to the implementer; round 2 re-checks RT-OWN-02 only.

Open questions (OWNER rows): the ES JVM option (RT-PLAN-01), the libpostal start check (RT-PLAN-02), tests for `shm_size`, `restart`, `mem_limit`, HF variables (RT-OWN-05).

Red team round 1, RT-OWN-02 (fix): `docker/refdb/compose.yml` now has `environment:` entries `STD_APP_PASSWORD: ${STD_APP_PASSWORD?...}` and the same for `STDREF_READER_PASSWORD` (`?` without colon: unset refuses, empty passes, so T01 still passes). Before (throwaway stack, random port, scratch data dir, `.env` without STD_APP_PASSWORD): container Up, log `00-vars.sh: line 7: STD_APP_PASSWORD: unbound variable`, databases `postgres std template0 template1`, no stdref, stdwork or app roles. After: `docker compose up` stops with `required variable STD_APP_PASSWORD is missing a value: set STD_APP_PASSWORD in .env`; no container, data directory untouched. verify.sh --cloud --step P0-S02: exit 0, 94 passed.

Red team round 2 (Sonnet, `6c11eb6`): RT-OWN-02 closed (a missing `STD_APP_PASSWORD` or `STDREF_READER_PASSWORD`, both, or a bare key name makes `up` refuse with the fix named, no container, no data). `REDTEAM.md` round 2: 6 PASS, 0 FAIL, 0 LIMIT, 4 OWNER, 2 DEFERRED; round 1 moved to `redteam/rounds.md`. New OWNER item: a shell variable with the same name overrides `.env` (RT-OWN-06). Graphs (#164): not used. Next: nothing; the lead carries the OWNER and DEFERRED rows.


Implementer (#173 follow-up): added a 2-line comment to `docker/refdb/compose.yml` next to the `environment:` block: the refdb role passwords come from `docker/refdb/.env` through compose interpolation, so an exported shell variable of the same name overrides `.env`, as for `REFDB_PORT`. No other change. Graphs (#164): not used (one YAML comment). Docs: none, compose comment only.

## Test writer (LIBPOSTAL-2, 2026-11-07)

Graphs (#164): codebase-memory-mcp hook pointed to `tests/support/containers.py::LIBPOSTAL_IMAGE_ID`; then raw files. graphify and graft not used.

Done: `image_config_digest` in `tests/support/containers.py`, used by the `libpostal` fixture and T06; L3 in `TESTS_FAIL.md` (section "2026-11-07").

Open questions (for the lead):
- On a remote Docker, T03-T06 bring up `docker/*/compose.yml`, which publish on `127.0.0.1` (#105) and so are unreachable from this machine; the harness's `STD_TEST_DOCKER_IP` (#247) does not reach compose files. Needs an owner decision (for example a compose port-address variable, an implementer change).

## Test writer (#296 seam retarget of T06, 2026-12-08)

Graphs (#164): not used; the seam lives in `tests/support/containers.py::libpostal`, read raw.

Done: `test_P0_S02_T06_libpostal_health_and_parse` now consults the same placement seam as the
fixture (sweep-B row 2, `evidence/full/progress.md`): `STD_LIBPOSTAL_URL` (process env, else the
repo's `.env`) => the box service is primary, pinned by `/health` `model_sha256 ==
LIBPOSTAL_MODEL_SHA` (the fixture's own `_libpostal_health`; set-but-unusable => `pytest.fail`
with the fixture's message, never a silent fallback, 03 §4). Unset => the documented local
fallback runs exactly as before (config-digest pin #104/#295, `libpostal_stack` requested in the
test body, T07 pattern, so the service path starts zero containers).

Runs (all `~/std-logs/`, flock `/tmp/std-heavy-2.lock`, `df` floor 5G held at 8G; process env
carried ONLY `STD_LIBPOSTAL_URL` from `.env`, no other `STD_*`):
- RED (`p0-s02-t06-RED2.log`): pre-edit T06 fails as in sweep-B: "config digest missing ...
  image changed, ask owner (#104)".
- GREEN (`p0-s02-t06-GREEN-service.log`): T06 pass, service path, 0.08 s, zero containers; pin
  probe in the same log: service `/health` model_sha256
  `736a25416fdec0cd187777690aa6d7d3d2880d9087f4ecb92796f3a373011558` == `LIBPOSTAL_MODEL_SHA`,
  `status ok`.
- Fallback control (`p0-s02-t06-control-fallback.log`): `STD_LIBPOSTAL_URL` unset AND `.env`
  temporarily moved aside (the seam's second source; restored right after the run) => T06 FAILED
  with the documented #104 pin message (clean assertion failure, not a crash, 0.09 s).
- Full `p0_s02` suite (`p0-s02-suite-2026-12-08T06.log`): 14 passed, exit 0, 34.16 s.
- Guards: `bash scripts/guards/run_all.sh --cloud 3bd0067d38b0d01edc3860b732e2d8a78fe61ae0`
  (merge-base with origin/main) => exit 0, all 8 guards pass (first run pre-commit surfaced the
  expected "uncommitted change" FAIL of check_contract_untouched; clean tree re-run exit 0); log
  `~/std-logs/p0-s02-guards-2026-12-08.log`.

Open questions: none.
