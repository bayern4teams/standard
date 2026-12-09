# P2-S06 progress

## Test writer (tier 3 only)

- Graphs: not used (the code is small; `match/tier1.py`, `match/pipeline.py`, `models/client.py`, the P2-S02/S03/S10 tests read directly).
- Done: `tests/contract/p2_s06/` (T03 `test_p2_s06_family.py`, T05 and T06 `test_p2_s06_tools.py`, T02 and T04 `test_p2_s06_gpu.py`, `p2_s06_world.py`), `P2-S06` in `tests/pending.txt`, `TESTS_FAIL.md`. Tier 2 (T01) skipped by the owner's scope.
- Questions for the lead (the plan names no surface; all documented at the top of `p2_s06_world.py`):
  1. `call_tool(ref, client, name, arguments) -> {"result": ...} | {"error": str}` in `standard.match.tier3`; list results hold dicts with `entity_id`. Recommended: keep.
  2. `std run --binding ID --phase tier3`; the refusal exits non-zero. Today `std run` ignores `--phase`.
  3. `evidence["transcript"]` = `[{tool, arguments, result}]`; stderr JSON lines `{"event": "tool_call", value_id, tool, arguments}` and, with `STD_LOG_PROMPTS=1`, `{"event": "request", phase, value_id, prompt}`.
  4. Tier-3 input = `value_mapping` (current, `needs_review`) plus `candidate_set` for `pipeline.fingerprint(ref, work, policy_version)`; the gpu tests plant these.
  5. T04 reads "no tier-2 probability or answer string" as: no stored tier-2 probability (repr and 4 decimals), no tier-2 model name, no "p(exact)" or "tier 2". The tier-2 answer is an entity ID that is in the top k anyway.
  6. T05 also asserts the error for an unknown tool names the tool; `limit` above 50 gives 50 and `limit` 7 gives 7.
- T02 and T04 run only with the real endpoints (`gpu`); T04 is blocked on the decision model (owner 2026-11-15, review 2026-11-30).

## Implementer (tier 3 only)

- Graphs: not used (small code, read directly: `match/tier1.py`, `pipeline.py`, `policy.py`, `models/client.py`, `models/gpuqueue.py`).
- Done: `match/tier3.py` (tools, `call_tool`, the LLM loop, `run`), `std run --phase tier3`, family rule shared with `policy.py` (`FAMILY_RULE`, `same_family`), `tool_choice` in `ModelClient.chat`, `retrying_for` and `queue` extracted from `gpuqueue.send` (D28 reuse), `STD_TIER3_MAX_TOOL_CALLS` and `STD_LOG_PROMPTS` in `Settings` and `.env.example`, `tests/unit/test_tier3.py`.
- Server run (--runxfail) of p2_s06 + test_tier3: 7 passed (T02 with the real LLM, T03, T05, T06, 3 unit), T04 failed only with the decision-endpoint-down message. Next: final run of p2_s06, tests/unit, tests/contract/p2_s02; `P2-S06` deleted from tests/pending.txt.

## Red team (round 1, tier 3 only)

- Graphs: not used (one module and its callers read directly).
- Done: probe script `evidence/P2-S06/redteam/test_rt_p2s06.py` run through `srv-test.sh`; `REDTEAM.md` with 31 pass, 2 fail (F1, F2 medium), 3 limit, 1 owner, 2 deferred; 3 real LLM requests; step tests 56 passed plus the known T04 failure; guards 8 of 8.
- Next: the fix cycle for F1 (run row stays `running` for exceptions outside `ModelError`/`psycopg.Error`) and F2 (a NUL or `NaN` in a model output aborts the whole run); round 2 re-runs only the round-1 FAILs.
- Open for the owner: F4 (tier 3 runs when not in `enabled_tiers`), F9 (no vector search in tier 3).

## Round: #294 registry gate off — Test writer (2026-12-05)

Graphs: not used (two world helpers and one gate read directly).

- Done: `p2_s06_world.owner_run`/`register` retargeted — `std model register` is run with NO typed
  confirmation (#294 owner 2026-12-03: registry gate disabled, see decision-log); world docstring
  no longer pins "key equals served name". Added
  `test_p2_s06/test_p2_s06_registry_off.py::test_P2_S06_T03_tier3_accepts_models_that_are_not_registered`:
  tier-3 with policy models that have no `work.model` rows and `STD_LLM_MODEL` from .env — no
  "not registered" / "STD_LLM_MODEL is" refusal, a `work.run` row is written, `work.model` stays
  empty. `test_p2_s06_family.py` assertions unchanged (the D26 family rule is not a #294 gate).
  No test deleted; `tests/pending.txt` untouched (accepted-step tests, red->green with the IMPL
  commit of #294 in the same batch).
- Proof (local): `~/std-logs/q1-registry-off-red.log` — `4 failed, 2 passed in 8.27s`; the two
  failures here are the live confirmation gate and the live tier-3 "not registered" refusal
  (rows in TESTS_FAIL.md), not fixture errors.
- Note: `p2_s08/p2_s09` worlds import `register` from `p2_s06_world`: their setup registrations go
  red on the current code too and turn green with the same IMPL commit. `p2_s10_world` has its own
  auto-typing helper and pins no registry refusal, so it stays green in both states; the
  `std policy approve` model_key check has no accepted refusal test (its approve tests register
  first and stay green) — noted for the lead.
- Next: IMPL comments out the three gates (models/__init__.py, policy.py MODELS_SQL check,
  tier3.py served_name lookup), keeping the code as comments with a note naming #294.

Test-writer (lead, 2026-12-05): T03 retargeted from CLOSED_PORT to local /models stubs — the
accepted P2-S08 T02 pin (closed endpoint => exit 5, no work.run row) made the closed-port
variant unsatisfiable; preflight passes on the stub, no model is ever called. Gates still pinned.

## Q5 mutation gate deep rerun (2026-12-08, lead-directed)

Graphs (#164): not used. Gate rerun attempted; the gate cannot start:
`tests/contract/p2_s06/MUTATE.txt` does not exist (never existed on this branch;
`git log --all --` finds no such path). mutation_gate.py exits 1 with
"MUTATE.txt missing: the test writer adds it with the step's contract tests" before
running mutmut, so no mutation.json is produced (none existed for this step before
either) and there are no survivors to name. Superseded same day: the test writer
authored `tests/contract/p2_s06/MUTATE.txt` locked-trivial (dcf5ab4: Modules none /
Tests none — the contract table marks no test M, 03 §6), the gate rerun exits 0 —
trivial pass, owner item (see HANDOFF MUT-M): mutation.json is {modules: [], reason:
"no modules"} without running mutmut, no SURVIVORS.md (no survivors to name);
match/tier2.py and match/tier3.py stay mutation-uncovered until the owner marks a
test M. Log: `~/std-logs/p2s06-gate-rerun.log`. Note for the
lead: the moved code touching this area (`review/` via the shared lock-wait helper,
c474122) includes `review/queue.py`, a core module (02 §2, 0.90 threshold) that has no
M-test/MUTATE input anywhere, so this step has zero mutation coverage.

Next: nothing here; the owner item (HANDOFF MUT-M) decides whether a tier2/tier3
test gets an M mark.

## OWNER: MUT-M — T01 + T02 marked M, gate OWNER-pending (2026-12-08)

Graphs (#164): not used (MUTATE.txt stub and progress read raw).

Owner decisions #297/#299 (2026-12-08): "P2-S06: Mark T01 + T02 (gpu) M; gate runs on the box
after prune" — the owner explicitly overrides the 03 §6 slow-tests-are-not-M convention for this
step. Done: the plan's P2-S06 contract table rows T01/T02 now read "M (gpu)" (aa35e1c, allowlisted
in 2ae1b5d, lead vehicles the plan edit after); `tests/contract/p2_s06/MUTATE.txt` rewritten from
the "Modules: none" stub to `match/tier2.py` + `match/tier3.py` + T01/T02, its header recording
the owner override.

OWNER: the gate is OWNER-PENDING — NOT run here (needs the box pruned state, #299) and no kill
score is claimed; `evidence/P2-S06/mutation.json` still holds the earlier trivial pass
(`{"modules": [], "reason": "no modules"}`), not a result for this selection. Facts the box run
must resolve first: `src/standard/match/tier2.py` and the T01 contract test do not exist on this
branch yet (tier 2 unimplemented, owner scope), and `[tool.mutmut]` selection does not yet name
the two M node IDs (03 §6).

Next: nothing here; the box gate run is the owner's after the prune.
