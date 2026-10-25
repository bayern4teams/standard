# P0-S02 progress (#158)

## Test writer

Graphs (#164): graphify (`graphify query`) located `tests/support/containers.py` (the `argilla`, `libpostal`, `refdb` fixtures, `PgServer`), `tests/support/evidence.py` and the P0-S01 tests; `containers.py`, `conftest.py`, `verify.sh` and `mutation_gate.py` were then read as raw files (exact behaviour needed). graft and codebase-memory-mcp not needed.

Done:
- `tests/contract/p0_s02/test_p0_s02_docker.py`: T01-T07 (T01-T03 parametrized per service; T06 marker `libpostal`, T07 marker `review`).
- `tests/pending.txt`: `P0-S02`.
- `tests/contract/p0_s02/MUTATE.txt`: no modules, no M tests (comments only).
- Direct run with `--runxfail`: 13 failed, all on the missing compose files or the missing libpostal image, none in setup.

Next: `verify.sh --cloud --step P0-S02`, `TESTS_FAIL.md`, `TEST` commit.

Open questions: see the lead report (T01 empty `REFDB_DATA_DIR`, missing `docker/libpostal/.env.example`, T06 `/parse` response shape, MUTATE.txt without modules).
