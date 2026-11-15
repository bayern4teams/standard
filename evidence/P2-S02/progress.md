# P2-S02 progress

## Test writer

- Graphs: not used (small step; read the plan, `cli.py`, `config.py`, P2-S01 and P1-S03 test helpers directly).
- Done: `tests/contract/p2_s02/` (T01-T06 gpu in `test_p2_s02_gpu.py`, T07 and T08 in `test_p2_s02_queue.py`, T09 in `test_p2_s02_backoff.py`, `p2_s02_world.py`, `MUTATE.txt`), `tests/support/slow_server.py`, `P2-S02` in `tests/pending.txt`, `TESTS_FAIL.md`. Failure run on the server with `--runxfail`.
- Names the plan does not fix (the tests use the smallest surface; documented in `p2_s02_world.py`):
  1. Package name: `standard/models.py` (P2-S01) clashes with `standard/models/`. Tests import `standard.models.client|systemone|gpuqueue` as the plan says.
  2. Client API: `ModelClient(settings)` with `health(role)`, `models(role)`, `engine(role)`, `embed(texts)`, `rerank(query, documents) -> list[float]` (document order), `chat(messages, schema=None) -> message dict`; roles `embed|rerank|decision|llm`.
  3. System-One: `systemone.ask(client, state, questions) -> {id: {option: probability}}`; the plan says only `answers[id].probabilities`.
  4. T07/T08 command: `std model send --role llm --binding ID` (new; the plan names none). Assumes one batch for 3 values (so 2 `gpu.retry` and 1 `gpu.queue` event) and prints "3 values queued".
  5. T01 `dims`: no source in the plan; the test checks equal length in 1..4000.
  6. Endpoints are read with `support.containers.repo_env` (the existing helper) and built into the project's `Settings` by keyword; nothing is printed.
- T09 is M: `MUTATE.txt` lists `src/standard/models/gpuqueue.py` and `P2-S02-T09`; the implementer adds the test to `pyproject.toml` `[tool.mutmut]` as in earlier steps.
