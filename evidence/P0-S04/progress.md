# P0-S04 progress (#158)

## Test writer

Graphs (#164): graft cards (`graft/tests/support/*.md`, `graft/tests/conftest.md`) and the graphify report (`graphify-out/GRAPH_REPORT.md`) located `refdb`, `work_db`, `env_file`, `PgServer`, `WorkDb`, `write_env`, `_start_refdb`, `run_std` and `save_sql`. I then read `tests/support/containers.py`, `cli.py`, `evidence.py`, `tests/conftest.py` and `src/standard/cli.py` as raw files for their exact behaviour. codebase-memory-mcp was not needed.

Done:
- `tests/contract/p0_s04/test_p0_s04_migrate.py`: T01, T02, T03.
- `tests/contract/p0_s04/test_p0_s04_schema.py`: T04-T08.
- `tests/contract/p0_s04/MUTATE.txt`: module `src/standard/db/migrate.py`; M test T02.
- `tests/pending.txt`: `P0-S04`.

Next: verify.sh run, `TESTS_FAIL.md`, positive check in a scratch clone.
