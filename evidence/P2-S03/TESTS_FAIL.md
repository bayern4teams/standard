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
