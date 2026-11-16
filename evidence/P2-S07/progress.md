# P2-S07 progress

## Test writer

- Graphs: not used (the code is small: `cli.py`, `events.py`, `match/tier0.py`, `match/tier1.py`, `review/argilla_adapter.py`, the stdwork and stdref migrations, read directly).
- Done: `tests/contract/p2_s07/` (`conftest.py`, `p2_s07_world.py`, `p2_s07_t01.py`, `test_p2_s07_review.py` T01 and T02, `test_p2_s07_queue.py` T04, T05, T06, X01, X02, X03, `test_p2_s07_bulk.py` T03), `P2-S07` in `tests/pending.txt`, `TESTS_FAIL.md`.
- Owner scope (embedder, reranker and decision model not available): no test of this step needs a model, so none is `gpu` or blocked-owner. Tier-1 candidates and the tier-2 and tier-3 suggestions are rows the tests write into `work.suggestion` and `work.candidate_set`; the tier-1 output in T05 is `standard.match.tier1.retrieve` (lexical).
- T03 (Playwright) needs Chromium system libraries that the test server lacks (the state of P1-S13 T02 and T05); it fails at `std review push` today, so it shows the missing behaviour; once the command exists it can only pass where Chromium starts. Environment block, not an owner-model block.
- Questions for the lead (recommended answer first). The plan names no function, output text or column for these; the tests lock the smallest reading (also at the top of `p2_s07_world.py`):
  1. CLI for the two suggestion datasets: `std review push|pull --type relation_suggest` and `--type merge_suggest`, dataset names `std_relation_suggest` and `std_merge_suggest`, one label question with the labels `accept` and `reject` (found by its labels, not its name). Recommended: keep.
  2. `std review pull` may or may not apply the outbox; the tests run `std events apply` after it. Recommended: keep.
  3. Candidates are the lines `c<n>: <text>` of the `candidates` field and the occupation candidates the lines `o<n>: <text>` of any field, `<text>` holding the entity's name; the tests find a candidate by its name. Recommended: keep.
  4. The labels of the `seniority` and `job_function` questions are the planted entities' names (the plan: "the approved vocabulary"). If the approved vocabulary lives only in `ref.external_concept` and not as entities, T01 needs another plant. Recommended: entity names.
  5. The "global blocked: name not unique" message: in the reason, evidence or payload of the value's review event or of the `alias.add` event of the chosen entity, or in the output of `std review pull`. The plan says "the item's result" and `work.review_item` has no result column. Recommended: keep.
  6. The "Argilla timestamps": in the evidence or payload of the review event, or the event's own `at` (within 1 s of the response's `inserted_at` or `updated_at`). Recommended: keep.
  7. Counts in T01: exactly 32 events with an action `review.%` (30 values and 2 relation suggestions; one of them per response), 15 `alias.add` (one per `exact` response), 5 `entity.propose`, 5 `entity.approve` by the reviewer (human); at least 2 `relation.add`. The action of an `invalid` or `new_entity` response is any `review.*`; `exact`, `global` and `none` give `review.approve`. The mapping of a `new_entity` is `resolved`, method `review`; its match type is not asserted.
  8. T02 and every setup run use `std run --binding ID --tiers 0`, not the plan's `--phase tier0`: `--phase` accepts only `tier3` today (P2-S06 built it, P2-S08 owns `tier0`), so `--phase tier0` would fail the setup of every test for a reason outside this step. Tier 0 is the same code. Question: keep `--tiers 0` (recommended), or move `--phase tier0` into this step. The "values equal to the 10 approved aliases" are twin values (same text, another `country` context column of the same binding) added to the source after the pull: a value that has a current `resolved` mapping is never re-evaluated, so only a new decision unit can show alias growth. Expected: method `tier0.alias`, entity = the approved one, `matcher_calls` has no tier 1.
  9. T04 has no marker in the plan (no Argilla); the tests read the priority and the order from the pushed Argilla records, so it carries `review`. Order = the records sorted by `inserted_at` (ties keep the server's order); priority metadata `priority` compared as text.
  10. Tier-1 rank 1 is the last pre-fill source ("else tier 1 rank 1", X02 asserts the choice `c1` attributed to the reranker's model key; the match type of a tier-1 row is NULL, so none is asserted). The tier-2 answer is the row with the highest `probability`; the tests give tier 2 and tier 3 the same probability for the agreeing values.
  11. `none` is "not pushed again until the reference data changes": X01 checks only the first half (a second push with no change does not push it again); the second half (it comes back after a reference change) is not tested because the plan names no way to cause it without a run.
  12. Not tested: the `ambiguous` response (the plan does not say how a reviewer selects the candidates), the `other_entity` ID of an entity that does not exist, a response for a value whose mapping changed after the push.
- T01 and T02 share one world (job titles) and the lock below, so they never run together. The other tests use their own entity type (technology, industry, field_of_study, language, country, seniority), so the Argilla datasets `std_review_<type>` of tests that run side by side do not meet; the two suggestion datasets are guarded by a file lock (`/tmp/std-p2s07-suggestion-datasets.lock`). Each test deletes only its own datasets.
- Server: `tests/contract/p2_s07` with `--runxfail` on clone B; see `TESTS_FAIL.md`.

## Implementer

- Graphs: not used (the code is small and was read directly: `cli.py`, `events.py`, `audit/sample.py` as the pattern, `match/tier0.py`, `match/tier1.py`, `review/argilla_adapter.py`).
- Done (WIP): migration `stdwork/0013_review.sql` (plan name 0008 is taken), `review/queue.py`, `review/handlers.py` (outbox handlers of `alias.add`, `entity.propose`, `entity.approve`, `relation.add`, registered in `stage.register`), adapter extensions (job-title layout, suggestion datasets, `record_ids`, per-record agent and priority), `std review push|pull --type` in `cli.py`.
- Done: server run of `tests/contract/p2_s07` (9 passed), `p1_s13` + `p1_s14` (27 passed), `tests/unit` (557 passed); guards 8 of 8; `tests/pending.txt` line removed; report in `.handoff/P2-S07.impl.md`.
- Not done: `scripts/verify.sh --cloud --step P2-S07` and the mutation gate (left to the lead).

## Red team

- Graphs: not used (about 1,000 lines read directly).
- Round 1 done: probes `evidence/P2-S07/redteam/test_rt_p2s07.py` (13 pass on the server), `std review` contract and guard tests (23 pass), `REDTEAM.md`: 33 pass, 10 fail, 1 deferred. Findings F1 and F2 high, F3 to F5 medium (fix cycle), F6 to F9 low.
- Open: mutation gate (DEFERRED, local), `verify.sh --cloud` not run by the red team (lead's rule: `srv-test.sh` only). Round 2: re-run the FAIL probes (`-k rt2 or rt3 or rt4 or rt5 or rt7 or rt9` as separate runs, quoting breaks in `srv-test.sh`: run the whole file).

## Red team round 3 (narrow, after IMPL 2b0dcdd)

Done: round-2 probes re-run (F10, F11 closed), new probe file `redteam/test_rt3_p2s07.py`, contract suite 31 passed. Result in `REDTEAM.md` "Round 3": 16 pass, 0 fail, 4 limit, 0 owner, 1 deferred (mutation gate). New low observation F15 (alias in an earlier pull, `new_entity` in a later one: two global holders, LIMIT). Graphs not used.
