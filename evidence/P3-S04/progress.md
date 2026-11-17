# P3-S04 progress

## Test writer

- Graphs: not used (surface read from `refdata/stage.py`, `release/daily.py`, `release/impact.py`, `review/queue.py`, `cli.py` and the
  P0-S07, P1-S03, P1-S13, P2-S07, P3-S02 and P3-S03 test helpers directly).
- Scope (owner, 2026-11-15): embedder, reranker and decision model are not available. No test of this step needs a model (apply, the
  Argilla decisions, tier 0 and prune are lexical or plain), so none is blocked-owner and nothing is skipped.
- Rule (lead, 2026-11-17): decide only from the plan text of P3-S04; where it is silent, no test and an owner item below.
- Tests in `tests/contract/p3_s04/`: `test_p3_s04_review.py` (marker `review`: T01, T02, X03, X04, X05), `test_p3_s04_safe.py` (X01, X02,
  X02b, T03), `test_p3_s04_prune.py` (T04). Helpers: `p3_s04_world.py`, which reuses the P3-S03 world (CIP, ISIC releases in the real file
  formats, diff, impact, planted values and mappings). No real data, no network.
- MUTATE.txt lists no module and no test: no test of the plan's table is marked M, and the plan names no file.

### Owner items (the plan is silent; the test makes the smallest choice, or none)

1. **How a decision is read back.** T01, T02, X04 and X05 decide the items through the Argilla REST API and then run `std release apply
   --source S --version V` again, then `std events apply`. The plan names no pull command for `std_release_impact_<type>` (P3-S07 names
   "`release apply` impact decisions" as a command that ends with propagation). Alternative: `std review pull --type ...`.
2. **Dataset layout.** The label question is found by its labels (exactly `accept_change` and `keep`); a record is found by its
   `external_id` as a whole word in its fields; the record text must show the affected values' display text and the current mapping's
   entity (name or ID). No question or field names.
3. **accept_change then review.** "Send each affected value to review" is not asserted as a record in `std_review_<type>`: T01 reads
   the plan's step 3 literally (every mapping row created after the decision has a `review.approve` or `review.reject` event, exactly one
   such event per affected value). Whether accept_change needs a second review decision per value is open.
4. **Item status after a decision**: `accept_change` gives `accepted`, `keep` gives `rejected` (the plan lists open, accepted,
   rejected).
5. **keep**: the mapping rows stay equal to the snapshot, the old name stays as a current trusted entity_name scoped to the binding
   of each affected value (`scope_binding_id`), and each affected value has one `review.approve` event. The event of the alias is not
   checked ("recorded" has no named action).
6. **Event `release.activate` payload**: only that it names the release ID (`payload->>'release_id'`), and that the event is in
   `ref.applied_event`. The diff counts have no named keys, so they are not checked.
7. **No Argilla for a release with no touching item**: the safe tests run without Argilla settings. The plan does not say what apply
   does when Argilla is unreachable.
8. **Safe status change**: the entity of a removed concept with no mapping is not `active` (the plan names no value; `deprecated`
   is likely). The removal of an old name by a safe rename is not asserted (the plan lists only "new names").
9. **A touching added concept** has no entity-name test beyond: no current name `norm_name` equal to the touching new names before
   the decision, and the new name current after `accept_change`.
10. **prune**: owner-only per 02 §4 (`--actor-type human`, no `--actor`), the confirmation is whatever the command prints after
    `type exactly:`; the listing must show the old folder on a line with a size (a number and a unit B, KB, KiB, MB, MiB, GB). Which other
    folders are listed, and the size format, are open. A second prune with nothing older left is run but its output is not checked.
11. **Not tested** (plan silent): a newer validated release winning over an older validated one; apply of a rejected, missing, already
    active or non-diffed release; a re-run of apply with nothing decided; what apply does with a delta release.
12. **Safe changes and mappings**: "mappings are not changed by safe changes" is asserted only in T01 (snapshot equality right after
    apply on a release with both parts).

### Done

- All 10 tests written (T01-T04, X01, X02, X02b, X03-X05); ruff and the test guards pass locally.

- Server run of the directory at 351b010: 10 failed, all with `std release apply: not implemented in this version` after the world built.
  `TESTS_FAIL.md` written; TEST commit made.

### Next

- Nothing; the implementer starts from here.

## Implementer

- Graphs: not used (read `release/*`, `refdata/stage.py`, `refdata/seed.py`, `review/queue.py`, `review/argilla_adapter.py`, `events.py`, `cli.py` directly).
- Done: `release/apply.py` (command, stdref handler, push, decisions), `refdata/prune.py`, `seed.py` (`concept_ids` filter), `stage.py::activate_release` dispatch on `payload["diff"]`, adapter `push_impact`, CLI wiring. No migration.
- Server run at a4a86e4: p3_s04 10 passed (--runxfail), p3_s03 28 passed, guards 8 pass. Next: report; the pending.txt line is removed in a separate commit.

## Red team

- Graphs: not used (apply.py and prune.py read directly).
- Round 1 done: `evidence/P3-S04/REDTEAM.md` (F1 high: an older validated release overwrites the newer; F2 medium: impact not re-checked; F3 medium: attributes never applied; F4 low; F5, F6 owner). Probe files in `evidence/P3-S04/redteam/`.
- Next: round 2 re-checks F1 to F4 after the fix.

## Test writer, red team round 1

- Graphs: not used (apply.py, the P3-S03 world and the existing P3-S04 tests read directly).
- Done: `tests/contract/p3_s04/test_p3_s04_redteam1.py`: F1 (older validated release must not replace the newest: asserts only v3 stays active and v2 is not active; refusal or no-op both pass; the plan is silent on which), F2 (a value mapped after impact: asserts only "entity still active, or an impact item exists", same for the old name; an apply that refuses also passes), F3 only for `accept_change` ("apply the change", P3-S04 step 2: current `country` attribute is `FR` after the decision). 3 failed on the server at a342185, each for the finding (TESTS_FAIL.md).
- OWNER items (no test, plan silent or not decidable): F3 automatic case: step 1 lists no attribute among the safe changes and S03 makes attribute changes touching only for `tier0.org_rule`/`loc_rule` mappings, so whether an attribute change with no such mapping is applied automatically is not in the plan. F4, F5, F6 and the lows: no tests (lead's rule).

## Implementer, red team round 1 fixes

- Graphs: not used. F1 refused in `apply_release` (a newer loaded release validated or active), F2 refused (impact recomputed at apply, values grew), F3 attributes applied only for `accept_change`. F4 to F6 untouched. Server: p3_s04 13 passed, p3_s03 28 passed, guards 8 pass.

## Red team, round 2

- Graphs: not used. F1, F2, F3 re-checked on the server (head 5d74d92): all closed; p3_s04 13 passed, p3_s03 28 passed. Next: nothing (stale diff base and undiffed-newer variants not run; F4 to F6 not re-checked by order).
