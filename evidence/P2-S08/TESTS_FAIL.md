# P2-S08 tests: why each fails before the implementation

Run on the server with `--runxfail` at the TEST head (`p2s08c`, `p2s08d`): 10 failed, 0 errors. `std run` has `--phase {tier3}` only and no `--db`; `P2-S08` is in `tests/pending.txt` (strict xfail).
Scope (owner, 2026-11-15): `rerank`, `tier2` and the plan's T01 (gpu) are not written. No test needs a real model, so none is blocked-owner.

| Test | Failure reason (missing behaviour) |
|---|---|
| T02 tier3 LLM down | `AssertionError: expected exit 5, got 0` (the run queues the values and exits 0: "3 values queued as gpu_unavailable: llm endpoint did not answer") |
| T02 tier1 vector type, embedder down | `AssertionError: expected exit 5, got 2` (`argument --phase: invalid choice: 'tier1' (choose from 'tier3')`) |
| T03 tier1 and tier3 re-run, 0 model calls | `AssertionError: tier1 exited 2` (`--phase` has no `tier1`) |
| T03 tier1 re-run rewrites nothing | `AssertionError: tier 1 exited 2` (same) |
| X01 tier1 selects open values without a current set | `AssertionError: tier 1 exited 2` (same) |
| X02 `--phase tier0` | `AssertionError: tier 0 exited 2` (`invalid choice: 'tier0'`) |
| X03 a phase the policy does not enable is skipped | `AssertionError: the summary does not say the type was skipped` (tier 3 ran; open item F4 of P2-S06) |
| X04 `--db NAME` | `AssertionError: exited 2` (`std run` has no `--db`/phase `tier1`) |
| X05 queued values first | `AssertionError: the queued value (job 3) was not asked first: order [0, 0, 1, 1, 2, 2, 3, 3]` |
| X06 tier3 phase events paired and counted | `AssertionError: the phase events are not start/end pairs: []` (no `phase.start`/`phase.end` written) |
