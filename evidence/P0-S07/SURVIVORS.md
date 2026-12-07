# P0-S07 survivors (Q5 deep gate rerun, 2026-12-08)

Deep-profile rerun; gate PASS. stage.py kill_rate 0.8975 (892 killed + 1 timeout, 102
survived) >= 0.75; every loader 1.0. stage.py is not core (02 §2), so SURVIVORS.md is
not gate-required; names and draft classes here for the lead. Note: the moved files
loaders/skos.py (9dde7a0 SKOS-RDF loader) and refdata/seed.py (9003ddf nace kinds) are
NOT in MUTATE.txt's module list (locked, #167-era decision), so this run does not gate
them; recorded here, no edit made.

Surviving mutant numbers per function (prefix `standard.refdata.stage.x`):

- `_run__mutmut_`: 32, 34, 50, 52, 54, 56, 58, 65, 73, 74, 77, 78, 108, 109, 110, 111, 113, 114, 119, 120, 121, 126, 128, 129, 130, 137, 147, 149, 209, 210, 257, 258, 260
- `_activate_release__mutmut_`: 5, 6, 8, 9, 10, 11, 12, 13, 14, 15, 51, 52, 56
- `_reload_deferred__mutmut_`: 9, 20, 25, 30, 32, 33, 38, 40, 42
- `_aliases_of__mutmut_`: 8, 9, 10, 11, 12, 13, 15
- `_check_staged__mutmut_`: 9, 10, 18, 19, 20, 21, 23
- `_classify__mutmut_`: 6, 13, 18, 20, 30, 34
- `_create_stage__mutmut_`: 4, 11, 26, 27, 44, 45
- `_canonical_json__mutmut_`: 4, 9, 10, 11
- `_check_relation_parents__mutmut_`: 8, 18, 25
- `_register__mutmut_`: 1, 5, 6
- `_parse_release__mutmut_`: 4, 17
- `_retrieved_at__mutmut_`: 11, 13
- `_unique_aliases__mutmut_`: 8, 9
- `_apply_until_done__mutmut_`: 12
- `_drop_stage__mutmut_`: 10
- `_guard_stream__mutmut_`: 1
- `_start_release__mutmut_`: 53
- `_verify__mutmut_`: 13

Draft classification (no non-equivalence proven in this rerun):
- `x_run_*`, `x_activate_release`, `x_create_stage`, `x_start_release`: whole-store load
  paths exercised by full-release contract tests not in the mutmut selection; M tests
  (T06/T07) pin duplicates and checksums only.
- `x_reload_deferred`, `x_check_staged`, `x_check_relation_parents`, `x_classify`:
  crosswalk/deferred paths, same coverage shape as above.
- `x_canonical_json`, `x_aliases_of`, `x_unique_aliases`, `x_guard_stream`,
  `x_retrieved_at`, `x_verify`, `x_parse_release`, `x_register`, `x_drop_stage`,
  `x_apply_until_done`: string/format/order mutants; near-equivalence plausible on
  several, unproven here.
