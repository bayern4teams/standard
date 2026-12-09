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

## Q4 live acceptance run (live-acceptance unit, 2026-12-05, laptop, head 9b9edcb)

Sources probed read-only first (`~/std-logs/q4-source-probe.log`): Postgres 16.15 @10.10.9.41:5401
`SELECT 1` OK, ClickHouse 26.8.2.7 @10.10.9.41:8101 OK; nothing was written to either database by
any probe or test (see the T04 proof below and `evidence/acceptance-2026-12-05/`).

- **T04 green live** (`pytest tests/contract/p0_s17 -q -k T04`: 1 passed in 124.26s,
  `~/std-logs/q4-p0s17-t04.log`). `std profile run` ran against both owner databases in mode R:
  `evidence/acceptance-2026-12-05/diffbot.json` (postgres: 1 schema, 13 tables, 94 columns
  profiled, status done, no-write proof `pg_stat_user_tables + information_schema.columns`
  unchanged) and `zoominfo.json` (clickhouse: 1 schema, 7 tables, 35 columns, status done,
  `system.query_log` write_queries = 0). The zero-write pinning is asserted at
  `test_p0_s17_acceptance.py` lines 134-135/150/153; the read-only mechanisms are
  `SET TRANSACTION READ ONLY` (profile.py:173) and ClickHouse `readonly=1`
  (profile.py:220,228; discover.py:64).
- **T01 red as the owner gate expects** (`-k T01`: 1 failed in 2342.60s / 39 min,
  `~/std-logs/q4-p0s17-t01.log`) after a fresh full load of all 19 releases (volume
  `std-test-refdb-357229ba`, cache key 357229ba). The failure text is only the open-gate line
  `handoff-02 terms (#214): wikidata` — the sha256 problem list is empty: every source on disk
  (incl. the new nace2/nace21) passed the active-release + sha256(SHA256SUMS) check. So G-NACE
  and G-ESCO are met; only #214 keeps phase 0 from exiting. Evidence rewritten:
  `t01_sources.json`, `sql/T01_active_releases.txt`.
- **T02 NOT RUN here**: its `std refdata seed` of every entity type reached 46.5 GB stdref on
  the server; this laptop has 31 GB free — the load fits, the seed would overflow the host disk.
  Out of Q4's scope (EXECUTE §5 Q4 lists T01/T04). **T03 not run**: full verify.sh is the lead's
  (this section's predecessor notes).
- Mode R note: `detect_write_mode` never returns R (`actions.py:123-137`; only `std writemode
  confirm` sets it); the `"write_mode": "R"` in the acceptance JSON is the run's declared
  acceptance mode. `require_write_mode` refuses R for every write path (`actions.py:171-172`),
  and the profile commands open no write path at all.
- Cache volume `std-test-refdb-357229ba` purged after the run (Q4 resource rule); the older
  `std-test-refdb-47c5c248` (pre-existing, B2) left for the owner.

## Red team (round 1, 2026-12-09, laptop, heads 03298a4→96a1f11)

Graphs (#164): not used — one CLI flag, one 78-line module, three test files, two guard scripts, read directly.

Done:

- Wrote `evidence/P0-S17/REDTEAM.md` (round 1) + scripts/raw under `evidence/P0-S17/redteam/`.
- Summary: 9 PASS, 1 FAIL, 2 LIMIT, 1 OWNER, 2 DEFERRED. Verdict FAIL: **F1** — the committed `refdata.json` (2026-11-09 run) lists 17 authorities while the active set is 19 (`nace2`/`nace21` joined via decision #287 after the artifact was written); fix = regenerate on the server (rerun T02), no code change. **O1** (owner): 60 §5 defers owner-gate IDs by name alone, so a setup ERROR of T01/T04 (disk, OOM, docker) defers as "Owner gate" and a cloud run reports passed with the exit gate never executed — message-based classification would need a plan change. **L1/L2** are guard limits for the lead's HANDOFF list (name-squat deferral; the 3×-disk gate blocks volume-reuse re-runs).
- Re-runs: T01 ×2 on volume 357229ba — red exactly as the owner gate expects (wikidata/#214 open), junit identical modulo time, evidence files rewritten byte-identical. T04's G-SRC path ran only in an `.env`-less worktree (this repo `.env` has live SRC blocks; never connected to).
- Guards (`run_all.sh --cloud <merge-base>`): runs 1+2 exit 1 (7/8) — `check_contract_untouched` failed on sibling LEAD commits `3d26d65`/`ce859ea` touching `docs/decision-log.md` (not P0-S17); after sibling 96a1f11 added their owner-1 allowlist entries, the third run `raw/guards_final.log` is the certified 8/8.
- Not done here: whole-step verify (T02 seed needs the server), `refdata.json` count re-verify against its source DB (both DEFERRED (local), commands in REDTEAM.md).

Next: lead/owner action on F1 (server T02 rerun) and O1; round 2 re-checks only F1 (and re-runs verify.sh itself).

Open questions: none for the verifier.

## F1 closed (2026-12-09, laptop, T02 report leg re-run, volume std-test-refdb-357229ba)

Graphs (#164): not used — `report.py` and the test's SQL read directly.

- Reran T02's report leg (`std refdata status --report`) under `flock /tmp/std-heavy-2.lock`
  against the reused volume `std-test-refdb-357229ba`, started exactly as the red-team probe /
  `refdb_loaded` reuse does (pinned image, init mount, local-socket password reset of the three
  roles; my container stopped+removed, the volume never touched). The command ran in a scratch
  `.env` folder — the repository `.env` with the live `SRC_*` blocks was never read. The full
  `std refdata seed` (46.5 GB stdref) stays the server's deferred D1: /home had 12.5 GB free.
- `refdata.json` now lists **19 authorities** (was 17): `nace2 20261118-0` (996 records) and
  `nace21 20260929-0` (1047 records) are present — the same versions/counts the red team's
  `raw/live_sql_check.txt` saw live. Cross-check (T02's own SQL + the RT-ALL-03 discipline,
  `raw/f1_refresh_run.txt`): live 19 active rows byte-identical to the committed
  `sql/T01_active_releases.txt`; all 19 equal the artifact on version/sha256/counts; entity-type,
  `database_bytes` and top-relations equal the live SQL of the same session.
- `sql/T02_entity_types.txt` and `sql/T02_sizes.txt` were regenerated from that same session
  with the step's own `save_sql` (leaving them at the 2026-11-09 server values next to a
  refreshed `refdata.json` would recreate F1's shape: stale sibling artifacts). The numbers are
  now this volume's (load + partial seed: stdref 24.6 GB, 645,200 current skill names); the
  server re-verification of the full-seed sizes stays D2. `entity_types` has 13 rows —
  `employment_type` (owner #291 Q3) arrived in the migrations after the 2026-11-09 run; report
  and T02 read `ref.entity_type` live, so artifact and own SQL agree.
- Guards: `scripts/guards/run_all.sh --cloud 3bd0067` ran at 805f8c1: exit 0, 8/8 pass, first run
  (no sibling churn) — `redteam/raw/f1_guards_run1.log`.
