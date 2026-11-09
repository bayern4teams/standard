# P1-S01 progress

## Test writer + implementer (one agent, PROCESS-1)

Graphs: not used (the task is one SQL migration; files read directly: stdwork/0001, 0003, stdref/0001, 0005-0007, p0_s04/p0_s15 tests).

Done: tests T01-T05 (T05 = std_app grant test, decision P0-S15-Q (3)); L3 in TESTS_FAIL.md.

Choices the plan leaves open (small, recorded here):
- Seed event: one `policy.change` event per entity type (subject_kind 'policy', subject_id = the type code, actor 'system', actor_type 'system'), so every policy row has its own event. T04 does not count events.
- Grants of the new work tables to `std_app` (the plan gives none; 0001 grants only tables that existed then, 0003_merge_suggestion sets the precedent): SELECT, INSERT, UPDATE on the mutable tables; SELECT, INSERT on `candidate_rejection` and `match_policy_version`.
- The plan names the file `0003_bindings_values.sql`; MIGRATION-NUM (a) gives `0004_bindings_values.sql`.
