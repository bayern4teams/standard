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

## Implementer

- Graphs: not used (small step; read the plan, tests, `cli.py`, `config.py`, `events.py` and `0011_ai.sql` directly).
- Built: `src/standard/models.py` became the package `src/standard/models/` (`__init__.py` is the old file, unchanged: `register`, `ModelError`); `client.py` (`ModelClient`, `GpuUnavailable`, pure parsers `detect_engine`, `response_format`, `parse_embeddings`, `parse_rerank`), `systemone.py` (`ask`), `gpuqueue.py` (`backoff`, `send`: tenacity retries, `gpu.retry` per retry, then `gpu.queue` and `work.work_queue`). `std model send --role embed|llm --binding ID` in `cli.py`. Unit tests `tests/unit/test_models_client.py` (parsers) and `tests/unit/test_gpuqueue.py` (real Postgres, real closed port). T09 added to `[tool.mutmut]` in `pyproject.toml`. Line `P2-S02` removed from `tests/pending.txt`. No dependency change (httpx 0.28.1 and tenacity 9.2.1 were already pinned), no new migration (`gpu.retry`, `gpu.queue` and `work_queue` exist).
- Choices the plan did not make (small, local): the queue phase of a role (`embed` tier1, `rerank` rerank, `decision` tier2, `llm` tier3); `send` supports the roles `embed` (embeddings of the values) and `llm` (one chat message of the values); `next_try_at` keeps its default `now()`; HTTP 501 is not retried (not implemented); engine detection checks `owned_by` and the fields `architecture` (llama.cpp) and `max_model_len` (vLLM), and T03 passed on the LLM endpoint.
- Measured on the server (`-p no:randomly -n 4 tests/contract/p2_s02 tests/contract/p2_s01 tests/unit`): `4 failed, 512 passed in 53.42s`. T03, T05, T07, T08, T09 pass. T01, T02, T04 fail with "GPU endpoint embed/rerank unreachable or not configured" and T06 with the same for decision (the owner has not started those servers).
- Not done: the thread pool of the concurrency rule (the client limits requests in flight per endpoint with a semaphore; the pool arrives with the first multi-batch caller); processing queued values first at the next `--phase` command (no `--phase` command exists yet); the rerank and System-One request shapes are untested against a live server; the mutation gate was not run (the lead ran the tests on the server only).

## Red team

- Graphs: not used (3 small modules, read directly).
- Round 1 done: step check re-run on the server (`4 failed, 512 passed`, as claimed), 11 probes in `redteam/test_rt_p2s02.py` (raw: `redteam/raw/`), `REDTEAM.md` written. Verdict FAIL: S02-RT1 (unconfirmed binding processed, blocking), S02-RT2 to S02-RT7 non-blocking.
- Next: round 2 re-checks only the round-1 FAILs after the implementer's fixes.
- Open for the lead: the thread pool and "queued values first at `--phase`" are deferrals; C5 needs a recorded approval for the thread pool. Mutation gate and `verify.sh` not run.
