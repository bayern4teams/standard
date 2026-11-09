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

## Run 1 (server, 17:26 UTC, tests T01 T02 T04, volume std-test-refdb-9a68c020 reused, already loaded)

- The full load was already on the server: the manifest hash of the fixture equals the volume
  `std-test-refdb-9a68c020` (ESCO 1.2.1 was there for P0-S13). So no fresh load ran in this step.
- T04 fails with the G-SRC message; T01 fails with the open-gate listing (G-NACE: nace2, nace21;
  handoff-02 terms (#214): wikidata) after checking 17 sources (active release, sha256 of
  SHA256SUMS); T02 errors in its fixture: `std refdata seed` lost the connection after 49 min.
- Cause (kernel log): the refdb container (memory limit 4g, `tests/support/containers.py`
  MEM_LIMIT) was OOM-killed; the postgres backend held 3.9 GB anon RSS. It was running
  `INSERT INTO ref.entity_attribute ... SELECT DISTINCT` of `seed.py` (INSERT_ATTRIBUTES_SQL)
  for one of the big authorities (organization and location types were still at 0 entities;
  gleif has 3.49M concepts, geonames 13.48M). `seed.run` seeds a whole release in one event.

## Seed crash: cause and fix

- Cause: PostgreSQL queues one foreign-key check per inserted row and foreign key until the end
  of the statement, in the backend's memory. `seed.py` ran each INSERT of an event for the whole
  release in one statement (GeoNames 13.5M concepts, GLEIF 3.5M), so one backend reached 3.9 GB
  and the 4 GB refdb container was killed (kernel log: `Memory cgroup out of memory: Killed
  process (postgres) anon-rss:3938664kB`).
- Fix (seed.py, commits 4468886 and 010dcfc): the event stays one transaction and one event per
  (authority, release). Its INSERT statements run in slices of `STATEMENT_ROWS` = 250,000 rows
  (`slices()`, unit test in tests/unit/test_refdata_seed.py), and the temp tables are ANALYZEd:
  without statistics one slice of the parent links took 8 minutes. The container limit (4g,
  tests/support/containers.py) is unchanged.
- Measured with the fix (server, run 2 of the seed, GeoNames applied): refdb container anon
  memory peak 369 MB (cgroup memory.stat), host RAM used peak 9.1 GB (baseline 3.5 GB, shared
  with the other agents). The container's cgroup `memory.peak` shows 4096 MB: that is page cache
  at the limit, not process memory.
- Full load, fresh volume `std-test-refdb-3eba7d9c` (the cache key now includes the migrations,
  REFDB-CACHE, so the earlier volume 9a68c020 was not reused): 23:07 to about 23:42 UTC, 35 min,
  15.4 GB of volume.
- A seed that is killed mid-event leaves its `entity.seed` event pending in stdwork; the next
  `std refdata seed` first applies it (`apply_until_done`).
- T02 test bug found by the scratch smoke run (T02 copy with `--type skill`, which also applied the
  pending GeoNames event): everything up to the top-relations check had passed; that check
  unpacked the size dicts wrongly. Fixed in 61d433e.

## Final server run (2026-11-09 02:33 and 02:40 UTC, clone at 379a2ac)

- `tests/contract/p0_s17 -k T02`: passed (9 min, the rest of the seed incl. GLEIF; stdref 46.5 GB).
- `tests/contract/p0_s17 p0_s13 p0_s14 tests/unit`: 398 passed, 2 failed: T01 (open gates
  G-NACE nace2/nace21 and handoff-02 terms wikidata) and T04 (G-SRC), both expected owner gates.
- `P0-S17` is removed from `tests/pending.txt`: with the line, T02 and the others would fail as
  XPASS(strict), while 60-cloud-run.md §5 expects T01 and T04 to fail and be deferred by ID.
- `evidence/P0-S17/refdata.json`, `t01_sources.json` and `sql/` are the files written by these runs.
