# P0-S17 progress

Owner decision PROCESS-1: one agent (test writer then implementer) in one context.

## Test writer / implementer

Graphs (#164): not queried. The step touches one CLI flag and one new module; I read the raw files
directly (`cli.py`, `refdata/stage.py::status_lines`, `refdata/seed.py::run`, `tests/support/*`,
`tests/contract/p0_s12|p0_s14|p0_s16` for the gate and no-write patterns).

Done:

- `tests/contract/p0_s17/`: `test_p0_s17_exit.py` (T01, T02), `test_p0_s17_verify.py` (T03,
  marker `full_verify`), `test_p0_s17_acceptance.py` (T04), `MUTATE.txt` (no module, no M test);
  `P0-S17` in `tests/pending.txt`

How the gates are marked (no new mechanism):

- T01: the test lists a source as "gated" (with its gate name) while its release folder is not on
  disk, and fails at the end naming every open gate (`P0-S17-T01` is an owner-gate ID in
  60-cloud-run.md §5). ESCO is not gated any more (releases/esco/1.2.1 exists). NACE 2 and 2.1
  (G-NACE) and Wikidata (handoff-02 terms, #214) are still not on disk.
- T04: fails with the message `G-SRC: no SRC_<NAME>_* block ...` when the repository's `.env` has
  none, as P0-S12 T06 does for G-VOCAB (`P0-S17-T04` is an owner-gate ID in 60-cloud-run.md §5).
  It is not marked `acceptance`: the cloud run deselects that marker, and the table above expects
  the failure. It is written but unrun against the owner's databases. Neither `.env` (laptop,
  server) has an `SRC_*` block, so running it connects nowhere.
- T03: not run by an agent (it runs verify.sh); the lead runs it.

Choices the plan leaves open (small, decided here; the lead may override):

1. `--report` writes `evidence/P0-S17/refdata.json` relative to the working directory, as the plan
   spells the path. T02 runs the command in the `.env` folder and copies the file into
   `evidence/P0-S17/` with `save_json`.
2. JSON layout (the plan names the contents, not the keys): `authorities.<code> = {version,
   sha256, counts}`; `entity_types.<code> = {entities, current_names, trusted_names,
   vector_candidate_names}` for all 12 types (0 for a type without `uses_vectors`);
   `database_bytes = {stdref, stdwork}`; `top_relations = [{relation, bytes}]` (10).
3. "Entity count" counts every `ref.entity` row of the type (any status); "current name" is
   `valid_to IS NULL`; "relations" are the tables, partitioned tables and materialized views of
   stdref (indexes are inside their table's total size).
4. T03 runs `verify.sh` in the full mode with `STD_VERIFY_NESTED=1` (as P0-S01 T11 does for
   `--no-gpu`): the nested run's pytest stage is the small fixed set, not the whole suite.
5. T02 seeds all entity types (`std refdata seed`) before the report: without it every entity
   and name count would be 0.
