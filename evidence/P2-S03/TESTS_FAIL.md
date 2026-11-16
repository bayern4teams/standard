# P2-S03 tests: failure before the implementation

Server run at commit `09557d9` (the plants of X01 and X02 sit before the import; the first run at `c952155` failed the same way), `--runxfail` (the step is in `tests/pending.txt`):
`tests/contract/p2_s03/test_p2_s03_orgkey.py` and `test_p2_s03_planted.py`: `6 failed in 2.4s`.
`--collect-only -q` on the whole folder: `10 tests collected`, no collection error (the module under test is imported inside the test bodies).

A full reference-data reload was running in the other server clone, so no test that uses `refdb_loaded` was run (T01-T04). Their rows say so.

| Test | Fixture | Failure reason |
|---|---|---|
| `test_P2_S03_T01_a_one_character_edit_still_retrieves_the_original` | `refdb_loaded` + `std refdata seed` | failing run pending: needs refdb_loaded, blocked while the Phase 1 reload runs. Expected: `ModuleNotFoundError: No module named 'standard.match.tier1'` at the first `retrieve` call, after the 500-name sample. |
| `test_P2_S03_T02_microsoft_corp_with_context_us_finds_the_lei_entity` | `refdb_loaded` | failing run pending, same fixture block. Expected: the same `ModuleNotFoundError`. |
| `test_P2_S03_T03_a_known_country_blocks_other_countries` | `refdb_loaded` | failing run pending, same fixture block. Expected: the same `ModuleNotFoundError`. |
| `test_P2_S03_T04_cyrillic_moskva_finds_the_geonames_moscow` | `refdb_loaded` | failing run pending, same fixture block. Expected: the same `ModuleNotFoundError`. |
| `test_P2_S03_T05_org_key_strips_exactly_whole_legal_form_tokens` (M) | none | measured: `ModuleNotFoundError: No module named 'standard.match.tier1'` (`test_p2_s03_orgkey.py:33`). The missing module is the missing behaviour. |
| `test_P2_S03_T06_other_bindings_and_rejected_candidates_never_appear` | `refdb` (empty) | measured: `ModuleNotFoundError: No module named 'standard.match.tier1'` (`p2_s03_world.py:140`), after the planted entities, names and rejections were inserted. |
| `test_P2_S03_X01_legal_forms_of_one_country_or_of_all` | `refdb` (empty) | measured: `ModuleNotFoundError: No module named 'standard.match.tier1'` (`test_p2_s03_orgkey.py:93`), after the planted release and legal forms were inserted. |
| `test_P2_S03_X02_one_candidate_per_entity_best_first_at_most_fifty_saved` | `refdb` (empty) | measured: `ModuleNotFoundError: No module named 'standard.match.tier1'` (`test_p2_s03_planted.py:81`), after 58 entities, the oracle query and the observed value were inserted. |
| `test_P2_S03_X03_the_policy_threshold_sets_pg_trgm_similarity` | `refdb` (empty) | measured: `ModuleNotFoundError: No module named 'standard.match.tier1'` (`p2_s03_world.py:140`), after the planted entity and the similarity precondition. |
| `test_P2_S03_X04_the_transliteration_key_finds_the_latin_spelling` | `refdb` (empty) | measured: `psycopg.errors.UndefinedColumn: column "translit_name" of relation "entity_name" does not exist`. The column is the missing migration `stdref/0009_translit.sql`, the first thing the test needs. |

X01-X04 are extra tests (not in the plan's table) for rules of the step text that the full data cannot show: the legal forms of one country, one candidate per entity with the best name, the limit of 50 and the saved row, the threshold, and the transliteration key on planted names.

## FIX1: seed refreshes planner statistics

Server run at commit `73a23f7` (clone B, small `refdb` only): `tests/contract/p2_s03/test_p2_s03_analyze.py`: `4 failed in 5.2s`. The step is not in `tests/pending.txt` (its line would turn the passing T01-T04 into strict XPASS), so the four fail for real. In every run the seed itself exited 0 (`geonames: 8 entities`, `gleif: 16`, `cpe: 9`, three `entity.seed` events); autovacuum is off on every `ref` table, so only an ANALYZE in the seed can set a statistic.

| Test | Fixture | Failure reason |
|---|---|---|
| `test_P2_S03_X05_seed_runs_analyze_on_the_tables_its_statements_read` | fresh stdref and stdwork on `refdb` | measured: `AssertionError: ... these tables were not analyzed after the load ...: {'external_concept_version': None, 'entity_name': None}` (`last_analyze` NULL). |
| `test_P2_S03_X06_seed_analyzes_again_before_each_release_apply` | same | measured: `AssertionError: the seed applied 3 releases; analyze_count per table must reach 3 ...: {'external_concept_version': 0, 'entity_name': 0}`. |
| `test_P2_S03_X07_release_id_statistics_cover_every_loaded_release` | same | measured: `AssertionError: pg_stats has no row for ref.external_concept_version.release_id: the table was never analyzed`. |
| `test_P2_S03_X08_seed_stays_idempotent_with_the_statistics_refresh` | same | measured: `AssertionError: the first run did not refresh the statistics (see X05)`. Its other assertions (second run exits 0, entity count and event count unchanged) hold today. |

## Fix round 1 (red team F1, F2, F3)

New files: `tests/contract/p2_s03/test_p2_s03_round1_planted.py` (X09, X11, X12, X13, X16, X17) and `test_p2_s03_round1_cli.py` (X10, X14, X15). Server run (clone B, small `refdb` only, head `3979c72`): `6 failed, 11 passed in 7.8s`. The step is not in `tests/pending.txt` (the file is empty; adding the step would turn the passing tests into strict XPASS). Owner items of REDTEAM.md (pg_trgm RESET clobber F4, `trgm_threshold` CHECK F5, LIMIT 50 before filtering, "UK" country, punctuation and longest-first choices) have no test, as asked. The X09 cases use one form each, except the first (the red team's own RT-01d with three forms), so no case depends on the longest-first choice.

### Tests that fail now (the missing behaviour)

| Test | Failure reason |
|---|---|
| `X09 ...[amp_all]` (F1) | measured: `assert 'acme gmbh & co.' == 'acme'` for `org_key("Acme GmbH & Co. KG", ["GmbH & Co. KG","KG","GmbH"])`. Oracle: 30-phase-2.md P2-S03, forms removed "as whole tokens at the end or start". |
| `X09 ...[amp_only_full]` | `assert 'acme gmbh & co. kg' == 'acme'` (only the full form). |
| `X09 ...[amp_other_form]` | `assert 'nordwind stiftung & co. kg' == 'nordwind'` (form "Stiftung & Co. KG"). |
| `X09 ...[amp_prefix]` | `assert 'stiftung & co. kg nordwind' == 'nordwind'` (form at the start). |
| `X09 ...[slash]` | `assert 'berg handels...erwaltungs ag' == 'berg'` (form "Handels / Verwaltungs AG": a lone "/" fails like a lone "&"). |
| `X10` (F2) | measured: `AssertionError: the 'Fix:' text must name STD_ADMIN_URL ..., got: ' start docker/refdb, run `std db migrate`, and check STD_REF_URL and STD_WORK_URL in .env. '`. The run itself behaves: exit non-zero, 0 entities and 0 `entity.seed` events after it, and a control seed with the right password creates entities. |

### Tests that pass at once (test gaps, F3), with the mutation each fails under

Each mutation was applied by hand to a patch of the clone-B working tree only (a unified diff in the helper's scratch folder), the test run, and the tree reverted by `git checkout -- .` in the same locked command; `git status` of clone B showed no tracked change afterwards. Nothing was committed or touched in the local `src/`.

| Test (passes now) | Mutation | Result under mutation (measured) |
|---|---|---|
| `X09 ...[dots]` (control: "Sp. z o.o." has no lone sign) | none needed | passes today by design; guards the token handling of dots |
| `X11` retrieve searches the `org_key` of an organization (F3a) | M1: `keys.append(org_key(...))` replaced by `pass` in `tier1.retrieve` | `AssertionError: context XA: the form of XA must be stripped, got []` |
| `X11` (the skill control) | M1b: `if entity_type == "organization":` replaced by `if True:` | `AssertionError: a skill is searched with its full name only, got [-10000002]` |
| `X12[organization]` blocking for organizations (F3b) | M2: `BLOCKED_TYPES = ("location",)` | `organization with country FR: only the FR entity, got [-10000002, -10000001, -10000000]` (`X12[location]` still passes: the mutation does not touch locations) |
| `X13[skill]`, `[organization]`, `[location]` closed names (F3d) | M3: `AND n.valid_to IS NULL` removed from `SEARCH_SQL` | all three: `only the entity with a current name; closed names (valid_to set) ... got [-10000002, -10000001, -10000000]` |
| `X14` backfill fills, is idempotent, resumes (F3e) | M4: `AND translit_name IS NULL` removed from `TRANSLIT_TODO_SQL` | `after the first run: [... ('kept name', 'kept name', ...)]`: the name that had a key was overwritten |
| `X14` | M5: `seed_command` ignores `--backfill-translit` (`if False:`) | `after the first run: [('москва', None, ...), ...]`: nothing filled |
| `X15` backfill refuses `--type` (F3e) | M6: the `--type` refusal in `seed_command` replaced by `if False:` | `--type with --backfill-translit must be refused` (exit 0, the name was filled) |
| `X16` partial GIN trigram index serves the search (F3e) | M7: the `CREATE INDEX` line of `0009_translit.sql` removed | `expected one index on translit_name, found []` |
| `X16` | M7b: the `WHERE valid_to IS NULL` of the index removed | `the index must be partial: CREATE INDEX ... USING gin (translit_name gin_trgm_ops)` |
| `X16` | M7c: `USING gin (translit_name gin_trgm_ops)` replaced by a btree | `AssertionError: CREATE INDEX ... USING btree (translit_name) WHERE (valid_to IS NULL)` |
| `X17` Cyrillic query reaches a Latin-only location through `translit_name` (T04 variant) | M8: the `translit_name` searches removed from `tier1.retrieve` | `Cyrillic 'фхмбеплфе' with country RU must find 'fkhmbeplfe'` |

Not mutation-checked: the plan-derived part of `X16` that the planner uses the index (the test drops the btree indexes in the rolled-back sandbox, sets `enable_seqscan = off`, and asserts `Bitmap Index Scan on <the translit index>`); no mutation of `tier1.py` can break it, only a change to the index (M7, M7b, M7c).
