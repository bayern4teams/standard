# P3-S08 progress

## Test writer

- Graphs: not used (surface read from `cli.py`, the migrations of stdwork and stdref, `events.py` and the P0-S05, P3-S05 and P3-S07 test
  helpers directly).
- Scope (owner, 2026-11-15): embedder, reranker and decision model are not available. No test of this step needs one (the check reads rows
  and events), so none is blocked-owner and nothing is skipped. No test needs a real source database or the owner's databases (G-SRC);
  the acceptance run on the owner's reference DB is P3-S10 T04, not this step.
- Rule (lead, 2026-11-17): decide only from the plan text of P3-S08; where it is silent, no test and an owner item below. The cron
  schedule is not tested, only the command, its event and its exit code.
- Tests in `tests/contract/p3_s08/`: `test_p3_s08_orphans.py` (T01, T02, T02a one case per reference the plan lists, T02b the 100-ID
  cap), `test_p3_s08_outbox.py` (T03, T03a an event older than 1 hour, T03b an event younger than 1 hour). Helpers: `p3_s08_world.py`
  (the command runner, the key-agnostic report reader, the planting of orphans, the crash world). T01, T02 and T02a to T03b use
  `merge_world` of P3-S05; T03 uses the crash hook of P0-S05 T03 on `std refdata seed` with real processes.

### Owner items (the plan is silent; the test makes the smallest choice, or none)

1. **Report format.** The plan says "counts plus up to 100 IDs each" and "the event `ops.orphan_check` with the counts". It names no key
   and no output format. The tests read the event payload key-agnostic (every integer, or digit-only string, at any depth) and the
   output as text. Clean = the payload's numbers are exactly `{0}`. This fails a legitimate implementation that adds a total (for
   example "checked rows") to the payload: the owner should say whether the payload may hold anything but orphan counts and IDs.
2. **Which ID is "that ID" (T02).** The plan says the check "reports exactly that ID". A planted `value_mapping` row has a row ID
   (`mapping_id`) and a missing `entity_id`. The tests accept either one (in the payload or the output), and require that no other number
   but a count (0 or 1) is in the payload. They do not say which one it must be.
3. **Output and exit code.** Only "non-zero if any orphan exists" and 0 for a clean state are tested (T01, T02, T02a, T03a, T03b). The
   plan names no exit code value and no text. T03 (a repaired crash window) asserts no exit code: the plan does not say whether a repaired
   row counts as an orphan for the exit code.
4. **Repair report (T03).** "reports 1 repaired": the tests require the number 1 in the payload, the repaired event ID as the only other
   number besides 0, `outbox_state.applied_at` set, no event left in the window, and a clean second run (exit 0, all counts 0).
5. **IDs never deleted (D33).** The check must not change rows: T02 compares every `value_mapping` row before and after. The check's
   one allowed write is `applied_at` (T03). Not tested: that no other table is changed (the plan says "never deleted or reused").
6. **Which `candidates` (item 1).** The plan says "every `name_id` referenced in `candidates`". The tests plant it in
   `value_mapping.candidates` (the column the plan's first bullet lists). `work.candidate_set.candidates` also holds `name_id` (P2-S01):
   not tested, because the plan does not name that table.
7. **`audit_item` "via its mapping".** An audit item has no entity; its mapping's `entity_id` is already checked in `value_mapping`.
   No separate test: the plan does not say what a separate report would be.
8. **Closed rows.** The plan says "every `entity_id` in `value_mapping`". The planted rows are current rows; whether closed (history) rows
   with a missing entity are checked is not tested.
9. **stdref -> stdwork (item 2).** The plan says "every `created_event_id`, `event_id` and the `entity_name.event_id`/`entity_relation.event_id`
   of non-release rows". The tests cover `ref.entity.created_event_id`, `ref.entity_name.event_id` (a name with no `source_release_id`)
   and `ref.entity_relation.event_id` (a relation with no `source_release_id`). The plain `event_id` of the other stdref tables
   (`entity_external_map`, `entity_redirect`, `applied_event`) is not named by table, so it is not tested. "Non-release rows" is read as
   "rows with no `source_release_id`"; the plan does not define it.
10. **1 hour rule.** The tests plant an unapplied outbox event 2 hours old (reported, not applied by the check itself) and one 5 minutes old
    (not an orphan). The exact boundary (60 minutes) is not tested. The plan's "older than 1 hour" is read from `decision_event.at`.
11. **Cap of 100 (T02b).** 120 orphans: the payload must hold the count 120, and at most 100 of the missing entity IDs and at most 100
    of the row IDs are listed (at least one is). The plan does not say which IDs are kept when there are more than 100.
12. **Planting.** Orphans are planted as `std_admin` with explicit IDs (`OVERRIDING SYSTEM VALUE`) so that no number matches by chance.
    A `work.model` row ('p3s08-model') is planted for the `suggestion` case (a foreign key), not an embedder call.
13. **Mutation gate.** The plan names `ops/orphans.py` (02 §2) but marks no test M; `MUTATE.txt` lists no module (03 §6), so the gate gives
    no coverage of it (as for P3-S04, P3-S05, P3-S07). Marking a test M changes the plan.
14. **Unit test.** `tests/unit/test_cli.py` still asserts `std ops orphan-check` is an unbuilt stub (lead's order: not edited; the
    implementer swaps it for another unbuilt command, as P3-S07 did for `entity at`).

### Done

- 16 tests (T01, T02, T02a x10, T02b, T03, T03a, T03b); ruff and the test guards pass locally; the step is in `tests/pending.txt`; failures proved on the server (see `TESTS_FAIL.md`).

### Next

- Nothing; the implementer starts from here.

## Implementer

- Graphs: not used (read `cli.py`, `events.py`, the migrations directly).
- Done: `src/standard/ops/orphans.py` and `std ops orphan-check` in `cli.py`; `tests/unit/test_cli.py` swaps the unbuilt-command case to `["ops", "backup"]`.
- Server: `tests/contract/p3_s08 --runxfail` 16 passed; without `--runxfail` 16 XPASS(strict) while the step is in `tests/pending.txt` (expected); `tests/unit/test_cli.py` passes.
- Choices (owner items): payload `{check: {count, ids}}`; exit 1 for any orphan or repaired window; all `value_mapping` rows checked; the check takes the applier lock. See `.handoff/P3-S08.impl.md`.
- Next: remove the P3-S08 line from `tests/pending.txt` (separate commit); the red team attacks.

## Test writer, red team round 1 (F1, F2): no tests written, two OWNER items

Graphs not used (read the plan, `ops/orphans.py`, `review/queue.py::_new_entity`, the P3-S08 tests). No test was added: both findings need a
decision that the plan does not make, and a locked test would encode a guess (A1, L1).

- **OWNER item F1 (review `new_entity` mapping, `entity.propose` still pending).** Plan item 1 says every `entity_id` in `value_mapping` "exists in
  `ref.entity`". It names no exemption for an ID that a pending `entity.propose` event will create. The 1-hour rule (item 3, T03a/T03b) is about the
  outbox event itself ("older than 1 hour and not applied"), not about the rows that point at the entity it makes. Reading the plan literally, the
  check is right to report the mapping in that window; a test that demands "no orphan" would add a rule. Options: (a) accept, and run `std events
  apply` before the nightly check (recommended: no plan change); (b) the plan adds: an ID named in the payload of an unapplied `entity.propose`
  event younger than 1 hour is not missing (then I write the test: `entity.propose` pending, mapping to its ID, exit 0, and still clean after
  `std events apply`); (c) the same without the age limit.
- **OWNER item F2 (no wait limit on `pg_advisory_lock(hashtext('std.events.apply'))`).** The plan gives no timeout for this check (P3-S09 names
  `STD_BACKUP_LOCK_WAIT_S` for the backup lock only), no exit code for "lock held", and no message. A bound such as 60 s is a number I would invent,
  and the lock holders legitimately run long (a release apply took 54 minutes). Options: (a) accept: the check waits (recommended until the owner
  names a bound); (b) the plan adds `STD_ORPHAN_LOCK_WAIT_S` (default and exit code named by the owner), with "lock held; check skipped" and a
  non-zero exit; then I write the test with a second connection holding the lock.
