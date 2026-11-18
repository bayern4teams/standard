# P3-S08 red team, Round 1

Head 0340370 (IMPL e1aef22). Graphs not used (surface: `ops/orphans.py`, the CLI wiring, `events.py`, the stdwork/stdref migrations read directly).
Server: `tests/contract/p3_s08 --runxfail` run once: `16 passed in 36.98s`. My own probes ran as an untracked test file in server clone B
(removed afterwards), on fresh worlds, SQL by me. `scripts/verify.sh --cloud --step P3-S08` was not run (lead's order: the server test run).

Owner items (plan silent; noted, not counted): report format and key names; "that ID" (missing ID vs row ID); `count` = distinct missing IDs, not
rows; `work.candidate_set.candidates` and `audit_item` have no own check; "no `outbox_state.applied_at`" read as "row exists with NULL" (an
`applied_event` with no `outbox_state` row at all is not repaired nor reported as an outbox finding); closed `value_mapping` rows are checked;
no mutation-gate module.

## Findings

| id | severity | finding | evidence |
|---|---|---|---|
| F1 | medium | False positive: a review `new_entity` answer writes a `value_mapping` row for an ID allocated by `allocate_entity_ids` while its `entity.propose` is still pending in the outbox (`review/queue.py::_new_entity`, applied only by a later `std events apply`). A check in that window reports the ID as an orphan and exits 1; the same state is clean after `std events apply`. The 1-hour rule does not help: the rows in the mapping check are reported at once. | RT1: `value_mapping.entity_id: 1 (ids: 14)` / `orphans found (event 20)`; `std events apply: 2 applied`; second run `clean (event 21)` rc 0 |
| F2 | medium | No wait limit on `pg_advisory_lock(hashtext('std.events.apply'))`. Any holder keeps the nightly check waiting: `std entity merge` and `std entity split` hold the lock at their interactive confirmation prompt (`merge.py` line 139 then `input("> ")`); `std refdata seed` and `release apply` hold it for the whole run (the code's own comment: one release took 54 minutes). The check neither times out nor tells cron. Two nightly runs queue and run one after the other. The check itself holds the lock for its whole run, so merge/split/apply wait for it too (4 s at 1M mappings). No deadlock found (the check holds only the advisory lock and reads before its one UPDATE). | RT2: with the lock held by a plain session, after 25 s `a.poll=None b.poll=None`, `ungranted advisory locks: [(2,)]`; after release both exit 0, `events=2` |
| F3 | low | The repair and the "repaired" report are not safe against `std refdata load`, which calls `stage.apply_until_done` -> `events.apply_pending` WITHOUT `take_applier_lock` (`refdata/stage.py` load_folder; the check's comment says the lock prevents meeting a live applier). If the check reads the outbox while a live load has committed stdref and not yet stdwork, it blocks in `UPDATE outbox_state` until the load commits, then reports `outbox.repaired: 1` and exits 1 for a healthy run. | RT6: row held `FOR UPDATE` by a live applier: `poll after 15 s = None`; after its commit `rc=1 outbox.repaired: 1 (ids: 16)`; second run clean |
| F4 | low | One non-numeric `name_id` in any `candidates` array (`(c ->> 'name_id')::bigint`) aborts the whole check: exit 1, no event, and the message says "start docker/refdb ..." (wrong fix hint, J11). The app writes integers, so only hand-edited or foreign data triggers it. LIMIT-like, listed because every other check dies with it. | RT4: `rc=1 new events=0` / `Detail: invalid input syntax for type bigint: "n/a"` |
| F5 | low | Memory grows with the distinct IDs of one check (Python sets, documented by a `ponytail:` comment). 1,000,000 mappings (1M missing entities, 2M missing candidate names): 4.0 s, max RSS 700,716 kB, no writer blocked (max insert latency 0.01 s over 20 inserts, the check takes no write lock). About 230 B per ID: 20M distinct IDs would need about 4.6 GB. | RT8: `rc=1 wall=4.0s Maximum resident set size (kbytes): 700716`; `candidates.name_id (2000000, 100)`, `value_mapping.entity_id (1000000, 100)`; event payload 2963 chars |

## Attacks

| id | attack | result | raw excerpt |
|---|---|---|---|
| A1 | the project's 16 contract tests on the server | PASS | `16 passed in 36.98s` |
| A2 | real orphan planted another way: a CLOSED `value_mapping` (valid_to set), `relation_suggestion.subject_id`, `merge_suggestion.entity_a` (the tests plant `entity_b`/`object_id`), a `ref.applied_event` row with no event, a `ref.entity_redirect` with no event | PASS (all found, each count 1) | `value_mapping.entity_id: 1 (ids: 9000011)`, `merge_suggestion.entity_a: 1 (ids: -13)`, `relation_suggestion.subject_id: 1 (ids: 9000012)`, `entity_redirect.event_id: 1 (ids: 9200002)`, `applied_event.event_id: 1 (ids: 9200001)` |
| A3 | release-sourced `entity_name` (source_release_id set) with an event that does not exist | PASS (not reported, as the plan says "non-release rows") | RT5: no `entity_name.event_id` line; payload holds the five findings above only |
| A4 | cap and count at scale: 1M orphans | PASS (count exact, 100 IDs, lowest first) | `value_mapping.entity_id: 1000000` with 100 ids; first ids 40000066... in the candidates line |
| A5 | outbox boundary and clock: events 59 min 50 s, 60 min 10 s and 5 hours in the future old; client `PGTZ=Pacific/Kiritimati` | PASS (strict `<`, `timestamptz`, no timezone effect) | `outbox.unapplied_over_1_hour: 1 (ids: 9410002)` only |
| A6 | a crashed window repaired once, exit codes | PASS (run 1 rc 1 `outbox.repaired: 1 (ids: 16)`; run 2 rc 0; both outbox rows `applied_at` set). A cron job mails once, not forever. | RT7: `[(15, True), (16, True)]`, `clean (event 18)` |
| A7 | does the read-only check write? | PASS with note: it inserts one `ops.orphan_check` event per run and sets `applied_at` for the crash window; both are in the plan. `ops.orphan_check` has `applies_to_ref=false`, so no self-made outbox row. Nothing else changed (T02 compares mappings). | `0014_release_check.sql`: `('ops.orphan_check', false)` |
| A8 | two nightly runs at once | PASS (serialised by the lock, 2 events, both exit 0) | RT2 |
| A9 | report payload shape, size, injection | PASS: integers only; at most 18 keys x 100 ints; 2963 chars with 2 non-empty checks | RT8 |
| A10 | source with no rows (empty `suggestion`, `release_impact_item`, ...) and NULL columns | PASS: the clean world has empty tables and exits 0 (T01); NULLs are filtered | T01 |
| A11 | roles | PASS: runs as the app role (`std_app` URL of the world) with SELECT on both schemas, UPDATE on `outbox_state`, INSERT on `decision_event` | tests pass with the app URLs |
| A12 | tests: weaker than the phase file, hidden skip, copied values | PASS: no skip/xfail in `tests/contract/p3_s08`; expected IDs are planted constants. Weakness (owner items): the payload reading is key-agnostic, so no test pins the format. | grep |
| A13 | live-applier race with the repair | FAIL (F3) | see F3 |
| A14 | in-flight rows (review `new_entity`) | FAIL (F1) | see F1 |
| A15 | lock wait limit | FAIL (F2) | see F2 |

DEFERRED (local): none. Everything ran in the cloud.

Counts: 12 pass, 3 fail (F1, F2, F3), 0 limit, 0 owner, 0 deferred. F4 and F5 are low findings without a failed attack.
