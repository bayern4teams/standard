# P2-S02 tests: failure before the implementation

Run on the server clone at commit a9047c6 (re-run after the guard fixes: the same 9 failures) with `--runxfail` (the step is in `tests/pending.txt`):
`9 failed`. The GPU endpoints other than the LLM are down on the server for now, so T01, T02, T04
and T06 would fail on "endpoint down" once the module exists; today they stop earlier, at the
missing module, which is the missing behaviour of the step.

| Test | Failure reason |
|---|---|
| `test_P2_S02_T01_embeddings_for_three_inputs` | `ModuleNotFoundError: No module named 'standard.models.client'; 'standard.models' is not a package` |
| `test_P2_S02_T02_rerank_puts_the_query_text_first` | same (`standard.models.client`) |
| `test_P2_S02_T03_models_lists_the_configured_model_and_the_engine_is_known` | same (`standard.models.client`) |
| `test_P2_S02_T04_rerank_response_shape` | same (`standard.models.client`) |
| `test_P2_S02_T05_chat_with_a_json_schema_returns_valid_content` | same (`standard.models.client`) |
| `test_P2_S02_T06_systemone_probabilities_sum_to_one` | `ModuleNotFoundError: No module named 'standard.models.systemone'; 'standard.models' is not a package` |
| `test_P2_S02_T07_closed_port_is_retried_then_queued` | `AssertionError: std model send exited 2: ... invalid choice: 'send' (choose from 'register')` |
| `test_P2_S02_T08_slow_endpoint_times_out_then_queues` | same (`invalid choice: 'send'`), after the real slow server started |
| `test_P2_S02_T09_backoff_schedule_is_exponential_with_jitter_and_capped` | `ModuleNotFoundError: No module named 'standard.models.gpuqueue'; 'standard.models' is not a package` |
