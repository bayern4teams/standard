# P0-S02 test failures before implementation

Step P0-S02 is in `tests/pending.txt`, so every test carries a strict xfail (03-test-strategy.md §2). All tests are in `tests/contract/p0_s02/test_p0_s02_docker.py`; T01-T03 are parametrized per service (`refdb`, `argilla`, `libpostal`).

Commands, at `9f4d416`, with output in logs outside the repository (#159):

- `bash scripts/verify.sh --cloud --step P0-S02`: exit 1. Guards, lint, deferral check, contract-ran check and secret scan pass. pytest: 93 tests, `81 passed, 12 xfailed`, 0 errors, 0 skipped (seed 2422338150). The 12 xfails are the P0-S02 tests below, minus T06. The only failing stage is the mutation gate: `mutation_gate: FAIL: cannot read mutmut's stats .../mutants/mutmut-stats.json: [Errno 2] No such file or directory` (MUTATE.txt lists no module and no M test; see the open questions in `progress.md`).
- The reasons below come from `uv run --frozen pytest tests/contract/p0_s02 --strict --runxfail --tb=line -m "not libpostal"`, which gives `12 failed, 1 deselected`. Every failure is in the call phase; no setup or teardown error.

| Test | Outcome in verify.sh | Class | Reason (exception and message excerpt) |
|---|---|---|---|
| P0-S02-T01 [refdb] | XFAIL | missing compose file | `Failed: docker/refdb/compose.yml missing: it is created in P0-S02 (10-phase-0.md)` |
| P0-S02-T01 [argilla] | XFAIL | missing compose file | `Failed: docker/argilla/compose.yml missing: it is created in P0-S02 (10-phase-0.md)` |
| P0-S02-T01 [libpostal] | XFAIL | missing compose file | `Failed: docker/libpostal/compose.yml missing: it is created in P0-S02 (10-phase-0.md)` |
| P0-S02-T02 [refdb] | XFAIL | missing compose file | `AssertionError: docker/refdb/compose.yml missing: it is created in P0-S02` |
| P0-S02-T02 [argilla] | XFAIL | missing compose file | `AssertionError: docker/argilla/compose.yml missing: it is created in P0-S02` |
| P0-S02-T02 [libpostal] | XFAIL | missing compose file | `AssertionError: docker/libpostal/compose.yml missing: it is created in P0-S02` |
| P0-S02-T03 [refdb] | XFAIL | missing compose file | `AssertionError: docker/refdb/compose.yml missing: it is created in P0-S02` |
| P0-S02-T03 [argilla] | XFAIL | missing compose file | `AssertionError: docker/argilla/compose.yml missing: it is created in P0-S02` |
| P0-S02-T03 [libpostal] | XFAIL | missing compose file | `AssertionError: docker/libpostal/compose.yml missing: it is created in P0-S02` |
| P0-S02-T04 | XFAIL | missing compose stack | `Failed: docker/refdb/compose.yml missing: it is created in P0-S02 (10-phase-0.md)` (raised by `ComposeStack.up` in the test body) |
| P0-S02-T05 | XFAIL | missing compose stack | `Failed: docker/refdb/compose.yml missing: it is created in P0-S02 (10-phase-0.md)` |
| P0-S02-T06 | deselected (marker `libpostal`) | not run in the cloud (60-cloud-run.md §5) | Not run by verify.sh. With `--runxfail -m libpostal` it fails on its precondition: `AssertionError: normalization-libpostal:latest: image ID missing is not 99103e2b82da: image changed, ask owner (#104)`, since the image is local only (re-checked after the #168 change: `1 failed, 12 deselected`). The missing compose file and the `/parse` shape check (#168: only `[{"input", "components": [{"label", "value"}]}]`) are not reached; the shape check has never run against a libpostal service (no image, #169; local verification) |
| P0-S02-T07 | XFAIL (marker `review`; selected, because HANDOFF does not say `Argilla in cloud: no`) | missing compose file | `Failed: docker/argilla/compose.yml or docker/argilla/.env.example missing: they are created in P0-S02`. This message comes from the locked `argilla` fixture (`tests/support/containers.py`), which the test requests in its body with `request.getfixturevalue("argilla")` |

Positive check (scratch clone, not committed, no `docker/` file in the repository): a `docker/refdb/` written literally from the P0-S02 text (pinned image, `127.0.0.1:${REFDB_PORT:-5433}:5432`, `${REFDB_DATA_DIR}` volume, `init/00-vars.sh` with `01-databases.sql.in`, `.env.example` with the listed keys) gave T02 [refdb], T03 [refdb], T04 and T05 passed. T01 [refdb] failed with `invalid spec: :/var/lib/postgresql/data: empty section between colons`, because `.env.example` leaves `REFDB_DATA_DIR=` empty (an open question, see `progress.md`). With the `REVOKE ... FROM PUBLIC` line removed, T05 failed with `DID NOT RAISE OperationalError`.

## T08 (#172, added after cloud acceptance)

P0-S02 is cloud-accepted and not in `tests/pending.txt`, so T08 runs normally. On the committed compose files (base `625a6bf`) it passes: `uv run pytest tests/contract/p0_s02 -k "T01 or T02 or T03 or T08"` gave `10 passed, 4 deselected`.

The "must fail first" proof (L3): each setting below was changed alone in the working tree's `docker/` (never committed; `git checkout -- docker/` after each run), and T08 was run. Every run gave `1 failed, 13 deselected`; the failure line names the setting.

| Setting changed | T08 failure line |
|---|---|
| refdb `shm_size: 1g` removed | `refdb: shm_size is None, expected 1 GiB (1073741824)` |
| refdb `restart: unless-stopped` removed | `refdb: restart is None, expected 'unless-stopped'` |
| refdb `environment:` block removed (both keys and its comment) | `refdb: environment: block does not pass STD_APP_PASSWORD (got None, expected a reference to ${STD_APP_PASSWORD})` and the same line for `STDREF_READER_PASSWORD` |
| refdb `STDREF_READER_PASSWORD` line of the block removed | `refdb: environment: block does not pass STDREF_READER_PASSWORD (got None, expected a reference to ${STDREF_READER_PASSWORD})` |
| refdb `:ro` of the init mount removed | `refdb: ./init at /docker-entrypoint-initdb.d is not read-only: [{'type': 'bind', 'source': '<tmp>/interp/refdb/init', 'target': '/docker-entrypoint-initdb.d', 'bind': {}}]` |
| refdb init mount line removed | `refdb: volume ./init mounted at /docker-entrypoint-initdb.d is missing` |
| Argilla service `argilla`: `HF_HUB_DISABLE_TELEMETRY: 1` removed | `argilla/argilla: HF_HUB_DISABLE_TELEMETRY is None, expected 1` |
| Argilla service `worker`: `HF_HUB_OFFLINE: 1` removed | `argilla/worker: HF_HUB_OFFLINE is None, expected 1` |
| Elasticsearch `ulimits: memlock: {soft: -1, hard: -1}` added back | `argilla/elasticsearch: ulimits.memlock is set (removed by #133)` |
| libpostal `mem_limit: 3g` removed | `libpostal: mem_limit is None, expected 3 GiB (3221225472)` |
| libpostal `pull_policy: never` removed | `libpostal: pull_policy is None, expected never` |

What `docker compose config --format json` emits (Docker Compose v5.6.1, checked on copies with `.env.example` as `.env`): `shm_size` `"1073741824"` and `mem_limit` `"3221225472"` (bytes, as strings; `1g` and `3g` are binary units), `HF_HUB_*` as `"1"`, and the init mount as `{"type": "bind", "source": "<copy>/init", "target": "/docker-entrypoint-initdb.d", "read_only": true}`. The interpolated output merges `env_file: .env` into `environment`, and `.env` has both password keys, so a removed `environment:` block is not visible there. T08 therefore reads the block from a second `config --format json --no-interpolate` run, which keeps `env_file` apart and shows `${STD_APP_PASSWORD?set STD_APP_PASSWORD in .env}`.

## 2026-11-05: libpostal image ID re-pinned to 673d476e6c91 (local run)

Owner 2026-11-05: "Use normalization's" (recorded in `docs/implementation/cloud/HANDOFF.md`, Next action item 0). The image was built locally from `~/Projects/normalization/services/libpostal/Dockerfile`. `docker image inspect normalization-libpostal:latest` gives ID `sha256:673d476e6c91ce20ccd177be48be31bfb1d6336ca7d2ddfa2324d6e6314dd7eb`, tags `[normalization-libpostal:latest]`, created `2026-11-05T03:41:51-05:00`. So `LIBPOSTAL_IMAGE` resolves to this image. Nothing was retagged, rebuilt or deleted.

Change: `tests/support/containers.py::LIBPOSTAL_IMAGE_ID` from `99103e2b82da` to `673d476e6c91`; its comment cites the owner acceptance. Command: `PYTEST_XDIST_AUTO_NUM_WORKERS=1 uv run pytest tests/contract/p0_s02 -k T06`.

| Run | Result | Failure line |
|---|---|---|
| before (pin `99103e2b82da`) | `1 failed, 13 deselected` | `AssertionError: normalization-libpostal:latest: image ID sha256:673d476e6c91ce20ccd177be48be31bfb1d6336ca7d2ddfa2324d6e6314dd7eb is not 99103e2b82da: image changed, ask owner (#104)` |
| after (pin `673d476e6c91`) | `1 passed, 13 deselected` | none |

The only failing assertion before the change was the image ID check; health and parse ran only after it, and they pass with the new pin.

## 2026-11-07: libpostal image checked by config digest (LIBPOSTAL-2)

Owner 2026-11-07: "Check the config digest (Recommended)" (`docs/implementation/cloud/HANDOFF.md`, LIBPOSTAL-2). The server's Docker 29.2.0 uses the containerd image store, where `docker image inspect .Id` is the manifest digest `sha256:46bd74b69bcd…`; the config digest in that manifest is `sha256:673d476e6c91…dd7eb`, the laptop's classic-store ID. Change: `tests/support/containers.py::image_config_digest` returns the image ID when `inspect` has no `Descriptor` (classic store), else the `config.digest` of the manifest blob read from the `docker save` stream (stopped at that blob; on the server about 113 MB and 1 s before it). The `libpostal` fixture and T06 compare its value with `LIBPOSTAL_IMAGE_ID` (`673d476e6c91`); the fixture still starts the container by the inspected ID. Helper by hand: `sha256:673d476e6c91ce20ccd177be48be31bfb1d6336ca7d2ddfa2324d6e6314dd7eb` on both the laptop's store and the server's.

L3 on the server's Docker. Command: `uv run --frozen pytest tests/contract/p0_s02 -k T06 -p no:cacheprovider` with the server's `DOCKER_HOST` and `STD_TEST_DOCKER_IP`; logs outside the repository.

| Run | Result | Failure line |
|---|---|---|
| before (`625a057`) | `1 failed, 13 deselected` | `AssertionError: normalization-libpostal:latest: image ID sha256:46bd74b69bcd515c676c1fb8cc84a5f0d4322dfb94b1108922382a078f7c487e is not 673d476e6c91: image changed, ask owner (#104)` |
| after | `1 failed, 13 deselected` | the config-digest assertion passes; the next one fails: `AssertionError: GET /health returned 0`, while the container's own log shows `"GET /health HTTP/1.1" 200 OK`. `docker/libpostal/compose.yml` publishes on `127.0.0.1` (#105), which on a remote Docker is the server's loopback, not this machine's (owner question; the compose file is the implementer's). |
