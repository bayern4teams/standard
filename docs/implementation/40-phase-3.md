# Phase 3: release updates, merges and splits, propagation, operations

Goal (design.md §4): release diff and impact automation, merges and splits, propagation.

Exit criterion (design.md §4):

- **X3.1** A release import changes 0 mappings without a decision event.

Binding decisions for this phase: D17, D18, D20a, D23, D24, D33, D35, #16–#19, #41, #52, #53, #91, #92, #122.

## Step overview

| Step | Title | Depends on |
|---|---|---|
| P3-S01 | Daily check job and per-source cadence | P2 complete |
| P3-S02 | Release diff (full files and deltas) | S01 |
| P3-S03 | Impact analysis | S02 |
| P3-S04 | Apply: safe changes automatic, the rest to review | S03 |
| P3-S05 | Merges | S04 |
| P3-S06 | Splits | S05 |
| P3-S07 | Propagation to source databases (D18) and point-in-time queries (D33) | S05, S06 |
| P3-S08 | Nightly orphan check (D20a) | S01 |
| P3-S09 | Backups and restore test (#122) | S01 |
| P3-S10 | Phase-3 exit | all |

---

## P3-S01: Daily check job (D23, #52, #53)

`std release daily` is run by the owner's crontab ([90-owner-actions.md](90-owner-actions.md) §6). For each source in the registry:

1. **Due?** The source is due when `now() - last_check >= cadence`. Cadences come from reference-data-setup.md §6:

   | Cadence | Sources |
   |---|---|
   | daily | GLEIF, GeoNames, CPE |
   | weekly | ROR |
   | monthly | O*NET, ESCO, Wikidata, linguist, PSL |
   | quarterly | ISIC, NACE, NAICS, CIP, ISCO, ELF, ISO 639-3 |

   The cadence values live in `refdata/sources.py` as config (D23: "every interval is a config value"). Migration `stdwork/0009_release_check.sql` adds `work.release_check(source, checked_at, remote_version, changed bool, event_id)` and the Phase-3 action types: `release.manual_needed`, `ops.orphan_check`, `ops.backup`, `ops.backup_prune` and `ops.restore_test`.
2. **Check** (P0-S06 probe). Not changed → record the row and stop.
3. **Manual sources** (ESCO, NACE): when changed → event `release.manual_needed`, plus a line on stdout: `MANUAL DOWNLOAD NEEDED: <source> <version> — see 90-owner-actions.md §2`. The owner's cron mails stdout, so a person is alerted (#53).
4. **Automatic sources:** fetch → load (stage + validate) → diff (P3-S02) → impact (P3-S03) → apply (P3-S04) → `std review push` for the impact items.
5. One failing source doesn't stop the others. The exit code is non-zero if any failed, and the summary lists them.

### Contract tests

| ID | M | Given / When / Then |
|---|---|---|
| T01 | M | Due logic on generated `release_check` histories: the sources due at a given time are exactly those whose cadence has passed. |
| T02 | — | ESCO with a probe reporting a new version (the test points the probe at a local `http.server` serving a page with a different version string; the registry URL override `STD_TEST_SOURCE_URL_ESCO` is the allowed test seam) → event `release.manual_needed` and the stdout line. No download is attempted. |
| T03 | — | One source fails (an unreachable URL override), and the other sources still complete. The exit code is non-zero, and the summary names the failed source. |

---

## P3-S02: Release diff (D23, #17)

**File `release/diff.py`.**

**Full-file sources.** Compare the staged release's records with the active version:

- per `external_id`: `added`, `removed` (absent in the new release), `changed` (`content_hash` differs) or `same`
- for `changed`: a field-level diff of names (added, removed or trust-changed names per kind), parents, relations, attributes and status
- crosswalk rows: added and removed pairs per `source_code`

**Delta sources:**

- GLEIF 24h delta: lists LEI records changed in the last 24 h. Use the `lei2` and `rr` delta URLs from the golden-copy API's `delta_files` (the key names are checked by T01; stop and ask if they are absent).
- GeoNames daily `modifications-<date>.txt`, `deletes-<date>.txt`, `alternateNamesModifications-<date>.txt` and `alternateNamesDeletes-<date>.txt`.

A delta release is a staged release containing only the changed records, plus a deletes list. The diff applies only to those records.

**Storage.**

- Migration `stdref/0007_release_diff.sql` adds `ref.release_diff(release_id, external_id, change text, detail jsonb)`.
- `external_concept_version` rows are written **only for added or changed concepts** (no copy of unchanged ones).
- A removed concept gets `status = 'removed'` with the release ID in `detail`.
- "What did concept X look like in release R" = the latest version with `release_id ≤ R`.

### Contract tests

| ID | M | Given / When / Then |
|---|---|---|
| T01 | — | GLEIF delta keys exist in the API response (stop otherwise). A delta load changes exactly the LEIs listed in the delta file (the test counts from the file). |
| T02 | M | Diff on generated releases. The test writes v1 and v2 of a small CIP-format release with 3 added, 2 removed, 4 renamed and 1 re-parented code; the diff lists exactly those. |
| T03 | — | No `external_concept_version` rows are written for unchanged concepts (the count equals the added + changed count). |
| T04 | — | GeoNames deletes → those features have status `removed`, and their entities are untouched until P3-S04 decides. |

---

## P3-S03: Impact analysis (D23, #17)

**File `release/impact.py`** (core).

Each diff row is classified as **safe** or **touching**:

| Change | Touching if |
|---|---|
| a concept added | its trusted names (by the trust table) include a `norm_name` equal to the `norm_value` of any current `resolved` tier-0 mapping of the same entity type: the new name could make that value ambiguous |
| a trusted name added to an existing concept | same rule |
| a trusted name removed or made untrusted | any current `resolved` mapping with method `tier0.alias`/`tier0.code` matched that name (the matched `name_id` is stored in the mapping's `candidates`, P1-S05), or any in-place correction used it (`write_history.new_value` equals the name) |
| a concept removed or deprecated (incl. GLEIF `MERGED`/`RETIRED`) | its entity is the target of any current `resolved` mapping |
| a parent or relation changed | never touching for mappings; applied automatically |
| attributes changed (country, domain, LEI, ROR) | the entity is the target of a `resolved` mapping with method `tier0.org_rule` or `tier0.loc_rule` |
| a crosswalk pair added or removed | it would change an attach decision (#112, #124), i.e. a 1:1 status changes: attach/detach is never automatic after the first load and goes to review |

- **Output:** `std release impact --source S --version V` writes the impact report: counts per change type, the touching items with value counts and binding counts, and the affected source rows estimated from `raw_variant.occurrences`. The report goes to `release-reports/<source>-<version>.md` (git-ignored) and is summarized in the event `release.impact`.
- Migration `stdwork/0010_release_impact.sql` adds `work.release_impact_item(release_id, external_id, change, entity_id, affected_value_ids bigint[], status open|accepted|rejected, event_id)`.

### Contract tests

| ID | M | Given / When / Then |
|---|---|---|
| T01 | M | The classification table on generated diffs and mappings: each row of the table above produces safe or touching exactly as specified. This is the core impact test, built as a parameterized test with 1 case per table row plus its negative case. |
| T02 | — | A name added to concept B that equals a value resolved by tier 0 to entity A → touching, with that value in `affected_value_ids`. |
| T03 | — | A removed concept with no mappings → safe. |

---

## P3-S04: Apply (X3.1)

`std release apply --source S --version V`:

1. **Safe changes** apply automatically:
   - new entities by the seed rules (P0-S13)
   - new names
   - parents and relations
   - status changes of unmapped entities

   They go through the outbox with event `release.activate` (payload: the diff counts and the release ID). Mappings are **not** changed by safe changes.
2. **Touching changes** become `release_impact_item`s and are pushed to the dataset `std_release_impact_<type>`. It shows the change, the affected values and the current mapping, and asks `accept_change` (apply the change and send each affected value to review) or `keep` (keep the current mapping and keep the old name as a review-approved scoped alias, recorded).
   - The active release becomes the new one only for the safe part.
   - The touching parts stay pending: the old names stay valid until the impact item is decided. The new concept data is stored, but `entity_name` is not changed for them.
3. **Mapping changes** happen **only** from decided impact items (`review.approve` or `review.reject` events, one per value) or from merges and splits. Every mapping row written has an `event_id` (X3.1).
4. The previous release gets status `superseded`. Its release folder is kept, and older folders are deleted only after the new one is active (reference-data-setup §3), by `std refdata prune --source S` (owner-only, lists the folders and sizes first; B3).

### Contract tests

| ID | M | Given / When / Then |
|---|---|---|
| T01 | — | **X3.1.** Snapshot all current `value_mapping` rows (the IDs and contents). Run `std release apply` on a generated new CIP release that has both safe and touching changes. Right after the apply, the current mappings equal the snapshot exactly: 0 changes. Then decide the impact items through the Argilla REST API: every mapping row created afterwards has an `event_id` whose action is `review.approve` or `review.reject`, and there is exactly one such event per affected value. |
| T02 | review | Deciding the impact items in Argilla (via REST) changes exactly the affected mappings, each with its own event. |
| T03 | — | Safe changes are visible immediately: a new CIP code is resolvable by tier 0 in the next run. |
| T04 | — | `prune` lists the folders with sizes, deletes only after the interactive confirmation, and never deletes the active or the previous version. |

---

## P3-S05: Merges (D33, #18)

`entities/merge.py` (core). Merges are triggered by:

- an accepted `std_merge_suggest` review item (P2-S07)
- an accepted release impact for a GLEIF `MERGED` record with a successor
- the owner-only `std entity merge --from A --into B --reason R`

Rules:

- A and B must have the same `entity_type` and both be `active`. B must not redirect anywhere (merge into the survivor).
- **Cycle check:** `public_api.resolve(B) != A` and B has no redirect.
- Event `entity.merge`, actor = the reviewer or the owner, applied through the outbox:
  - `entity_redirect(A → B)`
  - `A.status = 'merged'`
  - `B.version += 1`
  - A's `entity_external_map` rows are closed and re-opened on B (`via = 'merge'`)
  - A's names stay on A and resolve to B through the views and tier 0 (P1-S05 already resolves survivors)
- **Mappings.** Every current `value_mapping` with `entity_id = A` is closed and re-inserted with `entity_id = B`, method `propagation`, carrying the merge's `event_id` (one event; the mapping rows reference it, D35 "merged").
- **Existing redirects to A** (X → A) are left alone: `resolve` follows chains, so X now resolves to B.
- **Write-back:** propagation (P3-S07) for every binding with mappings to A.

### Contract tests

| ID | M | Given / When / Then |
|---|---|---|
| T01 | M | Merge A→B: the redirect exists, `A.status = 'merged'`, the public views resolve A to B, and tier 0 on A's trusted name resolves to B. |
| T02 | — | A merge B→A after A→B is refused (cycle). A merge into a merged entity is refused. A merge across types is refused. |
| T03 | M | Mappings: every value previously mapped to A is now mapped to B, with the merge event, and its previous row is closed. The PIT query (P3-S07) for a date before the merge still returns A. |
| T04 | — | Chain: X→A existed, and after A→B, `resolve(X) = B`. |

---

## P3-S06: Splits (D33, #18)

`entities/split.py` (core). Triggered by:

- an accepted release impact (e.g. a concept split in a new release: one removed concept, several added, linked by the source's own replacement data)
- owner-only `std entity split --entity A --into-new N --reason R`, which creates N new entities with names and concepts chosen interactively from A's names and concepts

Rules:

- Event `entity.split`:
  - the new entities are created
  - `entity_split(A → each new)`
  - `A.status = 'split'`
- **No value is reassigned automatically.** Every current mapping to A becomes `needs_review` (method `propagation`, reason `entity_split`, with the split event) and is pushed to `std_review_<type>` with the new entities as candidates. **Never a guess** (D33, #18).
- Write-back after the reassignment reviews, through propagation.

### Contract tests

| ID | M | Given / When / Then |
|---|---|---|
| T01 | — | Split A into A1 and A2: A's mappings become `needs_review` with candidates exactly {A1, A2}. 0 mappings point to A1 or A2 before review. |
| T02 | review | After the reviewer assigns each value (REST), the mappings point to the chosen entity, each with its own `review.approve` event. |
| T03 | — | The public views: A has status `split`, no redirect is created for A, and `resolve(A) = A`. |

---

## P3-S07: Propagation (D18, #41) and point in time (D33, #19)

**Propagation** (`writeback/propagate.py`, core):

- After every command that changes current mappings (`review pull`, `entity merge`, `entity split` reviews, `release apply` impact decisions), the command ends by calling `propagate(bindings_changed)`:
  - For each binding whose database mode is D or W and whose action is confirmed, run `writeback apply` (P1-S09/S11/S12). It is idempotent, and only changed rows are updated.
  - In-place corrected values follow too: a new name or entity writes the new chosen name, with history (D17).
  - Mode R: nothing is written; it is reported as "results in stdwork only".
- `propagate` records a `writeback.apply` event per binding (P1-S09), linked to the triggering event in the payload.
- Failures (e.g. the source DB is down) don't roll back the mapping change. The binding is marked as needing write-back: migration `stdwork/0011_writeback_pending.sql` adds `work.writeback_pending(binding_id, since, reason)`, and it is retried by the next `std writeback apply --pending`. The owner's cron runs that daily (90-owner-actions §6).

**Point in time** (`entities/pit.py`):

- `std entity at --binding B --value V [--context JSON] --date D` returns:
  - the mapping valid at D (`valid_from ≤ D < valid_to`)
  - the entity as written, and the survivor as of D: follow `entity_redirect` rows with `at ≤ D`
  - the entity's names valid at D
  - the events involved
- Output is JSON. The same function is used by the tests.

### Contract tests

| ID | M | Given / When / Then |
|---|---|---|
| T01 | M | A review approval on a mode-D PostgreSQL binding automatically updates the source rows (no extra command). The ClickHouse ALIAS shows the new ID after the pull command (dictionary reloaded). |
| T02 | M | Merge propagation: the rows written with A's ID now show B, on PostgreSQL and ClickHouse. |
| T03 | M | The source DB is stopped during propagation: the mapping change persists, `writeback_pending` has the binding, and `--pending` after restart writes it. |
| T04 | M | PIT. Sequence: t0 run (tier 0 → E1), t1 review changes it to E2, t2 merge E2→E3. `at` t0+ε → E1; t1+ε → E2 (survivor E2); t2+ε → E2 written, survivor E3. Each answer lists the events. |
| T05 | — | Mode R: propagation writes nothing (03 §10 proof) and reports "stdwork only". |

---

## P3-S08: Nightly orphan check (D20a)

`std ops orphan-check` (cron nightly). It checks, and reports counts plus up to 100 IDs each:

1. `stdwork` → `stdref`:
   - every `entity_id` in `value_mapping`, `suggestion`, `candidate_rejection`, `merge_suggestion`, `relation_suggestion`, `audit_item` (via its mapping) and `release_impact_item` exists in `ref.entity`
   - every `name_id` referenced in `candidates` exists
2. `stdref` → `stdwork`:
   - every `created_event_id`, `event_id` and the `entity_name.event_id`/`entity_relation.event_id` of non-release rows exists in `work.decision_event`
3. **Outbox:** events with `applies_to_ref` older than 1 hour and not applied, and events in `ref.applied_event` with no `work.outbox_state.applied_at` (the crash window, P0-S05; such rows get `applied_at` filled by the check, which is the documented repair).
4. The record is the event `ops.orphan_check` with the counts. The exit code is non-zero if any orphan exists (cron mails it).

The IDs are never deleted or reused (D33), so a correct system reports 0.

### Contract tests

| ID | M | Given / When / Then |
|---|---|---|
| T01 | — | A clean state → all counts 0, exit 0. |
| T02 | — | A planted orphan: the test inserts into a **test copy** of stdwork a `value_mapping` row with a non-existent `entity_id` (with the FK-less design, this is possible). The check reports exactly that ID and exits non-zero. |
| T03 | — | The crash window from P0-S05 T03 → the check repairs `applied_at` and reports 1 repaired. |

---

## P3-S09: Backups and restore test (D20a, #122)

**Global lock.** Every writing command (`run`, `review pull`, `writeback`, `release`, `entity`, `events apply`, `refdata load/seed`) holds `pg_advisory_lock_shared(hashtext('std.global'))` on stdwork for its duration. Backup takes `pg_advisory_lock(hashtext('std.global'))`, which is exclusive, with a wait timeout of `STD_BACKUP_LOCK_WAIT_S` (default 3600, a starting value). On timeout it exits 6 with "a run is active; backup skipped". Both databases are therefore dumped while no run is active (D20a).

**`std ops backup`:**

1. Check free disk in `BACKUP_DIR`: free space must be ≥ 2 × the size of the last backup, or ≥ 2 × (`pg_database_size` of both databases) for the first backup (G2).
2. Dump both databases with the pg_dump that ships with the reference server's version: `docker compose -f docker/refdb/compose.yml exec -T refdb pg_dump -Fc -U std_admin <db>`, streamed to `BACKUP_DIR/<YYYYMMDD-HHMMSS>/<db>.dump`. Then write `SHA256SUMS` and `MANIFEST.json`, holding the row counts of every table in both databases (`SELECT count(*)` in the same lock window).
3. **Retention** (#122): keep every backup from the last 7 days, plus the first backup of each calendar month forever. Older dailies are deleted by the app, which is explicitly allowed by #122. Each deletion is listed in an `ops.backup_prune` event (paths, sizes, SHA-256).
4. Record the event `ops.backup`.

**`std ops restore-test`** (weekly cron):

1. Start a throwaway `pgvector/pgvector` container with the same digest, labelled `std.restore-test=1`.
2. Run `pg_restore` on both dumps of the newest backup.
3. Compare every table's row count with `MANIFEST.json`.
4. Run `std ops orphan-check` against the restored pair.
5. Remove the container (label-scoped).
6. Record the event `ops.restore_test` with the result. A mismatch means exit non-zero.

### Contract tests

| ID | M | Given / When / Then |
|---|---|---|
| T01 | — | Backup while a `std run` is active (a subprocess holding the shared lock, with `STD_BACKUP_LOCK_WAIT_S=5`) → exit 6, and no files are written. After the run ends, the backup succeeds. |
| T02 | — | Restore test on that backup → the counts are equal, orphan-check is 0, and the container is removed (no container with the label remains). |
| T03 | M | Retention on generated backup folder names spanning 90 days: the kept set equals the last 7 days plus the first of each month. The function `ops.backup.retention(names, today)` is pure. |
| T04 | — | A corrupted dump (one byte flipped) → restore-test fails with a SHA-256 mismatch before restoring. |

---

## P3-S10: Phase-3 exit

| ID | M | Given / When / Then |
|---|---|---|
| T01 | — | X3.1 end to end: a real `std release daily` for one quarterly source is forced by a generated new version folder of a real-format source, then a full impact and apply. The P3-S04 T01 assertion holds on the full `refdb_loaded`. |
| T02 | — | D33 end to end: run → review → merge → split → PIT answers for 4 dates, each correct, with events. |
| T03 | — | Records forever (D35, #92): the test tries `DELETE`/`UPDATE`/`TRUNCATE` on `decision_event`, `write_history`, `value_mapping`, `suggestion` and `match_policy_version` as `std_app` and as `std_admin`, and all fail. |
| T04 | full_verify | A full `verify.sh --acceptance` passes with 0 skips. The acceptance runs `release daily` in check-only mode and `orphan-check` against the owner's real reference DB. |
