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

## Implementer, fix round 1 (S02-RT1..RT7)

- Graphs: not used (3 small modules, read directly). Regression tests were committed first (`67f6120fd`) and run on the server before any fix: `25 failed, 46 passed in 13.91s` (`test_models_http.py`, `test_gpuqueue.py`, `test_config.py`; each failure was the missing behaviour: DID NOT RAISE, raw KeyError/IndexError/InvalidURL, HTTP 507 not retried).
- Final run (`-p no:randomly -n 4 tests/contract/p2_s02 tests/contract/p2_s01 tests/unit evidence/P2-S02/redteam/test_rt_p2s02.py`): `5 failed, 563 passed in 81.46s`. The failures are T01, T02, T04, T06 (endpoints down) and the red-team probe `test_d8_concurrency`, which sets `STD_GPU_MAX_CONCURRENCY=0` and now gets the new `ValidationError` (the behaviour S02-RT4 asked for).

| Finding | Status | Test (fails before, passes after) |
|---|---|---|
| S02-RT1 | fixed: `gpuqueue.send` calls `require_confirmed` after the role check and before reading values; `std model send` also catches `BindingError` (exit 1, same message as `std run`) | `test_gpuqueue.py::test_a_binding_that_is_not_confirmed_sends_and_queues_nothing[suggested\|rejected]` (DID NOT RAISE BindingError), `::test_std_model_send_on_an_unconfirmed_binding_exits_1_with_the_confirm_error` |
| S02-RT2 | fixed: `client.retryable(status)` is 429 and 500-599 except 501 | `test_models_http.py::test_status_429_and_5xx_except_501_are_retryable[505..599]` (ModelError instead of GpuUnavailable), `test_gpuqueue.py::test_send_retries_a_507_after_the_backoff_wait_and_records_the_retry` |
| S02-RT3 | fixed: `parse_embeddings(body, n)` checks the count; `parse_rerank` checks finite scores; one helper `client.shaped` turns KeyError/IndexError/TypeError/ValueError/AttributeError of a 200 body into `ModelError` with a Fix line (embed, chat, models, engine); `httpx.InvalidURL` becomes `ModelError` naming `STD_<ROLE>_URL` | `test_models_http.py::test_a_malformed_200_body_is_a_model_error_with_a_fix[10 cases]`, `::test_an_unparsable_url_is_a_model_error_that_names_the_setting`, `test_gpuqueue.py::test_embeddings_that_do_not_match_the_values_are_an_error_and_not_queued` |
| S02-RT4 | fixed in `Settings` (`field_validator` on `std_gpu_max_concurrency`, so the CLI refuses at start) | `test_config.py::test_gpu_concurrency_below_one_is_refused_with_a_fix[0\|-1]` |
| S02-RT5 | fixed: tests for request bodies (embed, rerank, chat plain and vLLM schema, systemone), Bearer header, connect and read timeout from settings, the retry status set, the real backoff wait (0.45 s to 2 s gap between two requests) and the `gpu.retry` payload; real stdlib server in `tests/unit/model_server.py` | `tests/unit/test_models_http.py`, `tests/unit/test_gpuqueue.py` (new tests; those that passed before the fix guard the behaviour the red team found untested) |
| S02-RT6 | fixed: `ENGINES` removed from `client.py` (nothing used it) | none needed (ruff, no reference left) |
| S02-RT7 | no change: `work_queue.attempts` has no documented meaning in `0011_ai.sql`, `30-phase-2.md` or `design.md` (only the column name); the unit test follows the implementation (retries per failed batch). Owner decision needed before a consumer relies on it | n/a |

- Not done (recorded as owner/limit items by the lead): the thread pool, "queued values first" at `--phase`, a batch size in `send`.

## Red team, round 2

- Graphs: not used (fix diff is 9 files, read directly).
- Done: step check re-run on the server (`4 failed, 553 passed`, as claimed); probes `redteam/test_rt2_p2s02.py` (R1 to R4, R6) and in-memory mutants (`redteam/mutants_plugin.py`, R5), raw in `redteam/raw/probes_run2a.log` and `mutants_run2b.log`; round 1 probe `test_d8_concurrency` updated to the new refusal. Guards 8 of 8. `REDTEAM.md` has a "Round 2" section (round 1 stays above it at the lead's request).
- Verdict round 2: PASS. RT1 to RT6 closed. New LOW non-blocking: S02-RT8 (embed indexes and vector values unchecked), S02-RT9 (System-One probabilities unchecked), S02-RT10 (`httpx.DecodingError` raw). S02-RT7 and the thread pool stay OWNER; "queued values first" and the batch size stay LIMIT.
- Not checked: live endpoints, mutation gate, `verify.sh`, `mypy`.

## Test writer, Q3 retarget (System-One live wire, 2026-12-03)

- Graphs: not used (three small files read directly, per the earlier sections).
- Owner-authorized by `docs/implementation/local/EXECUTE-2026-12-03.md` Q3. Re-probed the live
  decider from this laptop the same day: `GET /health` -> 200 `{"ok":true,...}`;
  `POST /decide` with `{state, questions:{id:{type,criteria}}}` -> 200, choice answers carry
  `probabilities` + `type`/`choice`/`confidence` and top-level `usage`; `type:"noul"` questions
  answer `{"type":"noul","noul":<score>}` (no probabilities); the body also tolerates the
  current `model` key; `/systemone` and `/v1/decide` -> 404; `/models` -> 404.
- Done: `tests/unit/test_models_http.py` replaces `test_systemone_request_is_the_plan_body`
  with three live-contract pins — `test_systemone_request_is_the_live_decide_body` (mock must
  receive `POST /decide`, body `{model, state, questions}` with questions-as-dict keyed by id,
  no `id` inside; Bearer header), `test_systemone_choice_answer_keeps_only_the_probabilities`
  (live extra fields must not break parsing and must not leak into the result),
  `test_systemone_noul_answer_stays_an_ask_owner_error`. `p2_s02_world.gpu_client` no longer
  calls `models("decision")` (the decider serves no `/models`; the 404 failed T06 and P2-S06
  before `ask` ran) and records that service fact instead. `ask`'s public list surface and
  T06's body are unchanged (accepted P2-S02 semantics; the list->dict conversion is the
  adapter's job).
- Noul decision pinned: current `ask` raises `ModelError` "systemone answer shape differs: ask
  owner" on a noul answer; the accepted surface is `{id: {option: probability}}` and the plan
  names only `answers[id].probabilities`, so nothing accepted says how to answer noul — the
  refusal is pinned verbatim; deciding the noul surface belongs to the step that first needs it.
- Base-URL resolution (flag for the implementer): with the current `.env`
  `STD_DECISION_URL=http://10.10.9.45:8003/v1`, client base+path joining makes `/decide`
  unreachable (and even `/health` -> `/v1/health` 404, so T06 reports the endpoint down).
  Proposed resolution: the decision service's base is its **origin** — set
  `STD_DECISION_URL=http://10.10.9.45:8003` (the owner's connection sheet, EXECUTE §4 "decider:
  http://10.10.9.45:8003 — POST /decide"; the `/v1` suffix comes from the old
  MODEL-SUGGESTION template). If the lead keeps `/v1` in `.env`, the code must resolve the
  decision base to the origin (strip a trailing `/v1` for role `decision`). The unit pin uses
  base = mock origin and asserts path `/decide`, consistent with either fix.
- Red proof (`~/std-logs/q3-systemone-red.log`, current adapter):
  `test_systemone_request_is_the_live_decide_body` fails
  `('POST', '/systemone') == ('POST', '/decide')`;
  T06 fails with the 03 §5 message because `/v1/health` is 404; extra-field and noul pins are
  already green (they pin behaviour to keep).
- `tests/pending.txt` is empty — no pending line exists for these files, so none was added:
  these updated accepted-step tests go red->green with the IMPL commit in the same batch.

## Implementer, Q3 retarget (System-One live wire, 2026-12-03)

- Graphs: not used (one small module, read directly, as in the earlier sections).
- Done: `src/standard/models/systemone.py` `ask` keeps its accepted list surface and converts
  to the live wire: `POST /decide` on the service root, `questions` as a dict keyed by
  question id (inner `id` dropped); the `model` key stays (the live service tolerates it and
  the locked unit pin asserts it). Choice parsing unchanged (extra live fields
  `type`/`choice`/`confidence` and top-level `usage` are simply not read); a noul answer
  still raises the verbatim `ModelError` "systemone answer shape differs: ask owner".
  `client.py` unchanged: base+path joining already works with the origin base
  (`rstrip("/")`), no `/v1`-stripping hack (the locked tests do not demand tolerance).
  `.env` `STD_DECISION_URL=http://10.10.9.45:8003` (origin) was already correct.
- Environment note: the dev shell exports a stale `STD_DECISION_URL=...:8003/v1` which
  pydantic-settings prefers over `.env`; unset for the probe. Contract tests are immune
  (`repo_env` reads `.env` and passes values as constructor kwargs).
- No non-locked test pinned the old `/systemone` wire (`test_models_client.py` covers only
  the pure parsers), so none needed updating.
- Runs (logs `~/std-logs/p2s02-impl-run1.log`, `p2s02-live-probe.log`):
  `tests/unit/test_models_http.py tests/unit/test_models_client.py tests/contract/p2_s02`
  -> `57 passed in 30.80s` (all three live pins green; T06 live decision test passed).
  `ruff check` + `ruff format --check` clean; `mypy --strict src/` clean; guards 8/8.
- Live probe via the repo client (`.env` loaded, key never printed):
  `ask -> {'q1': {'yes': 0.9929468354737999, 'no': 0.007053164526200086}}`.
