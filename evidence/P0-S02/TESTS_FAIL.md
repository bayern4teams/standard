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
