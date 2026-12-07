# P1-S02 survivors (Q5 deep gate rerun, 2026-12-08)

Deep-profile rerun after the stream code moved (210cb68 stdwork 0019 markers + per-value
failure in stream, owner #284). stream.py kill_rate 0.7355 < 0.75 => recorded FAIL per
Q5; no code or test change made by this rerun. split.py 0.9524 pass.
Neither module is core (02 §2); names below are draft classification for the lead:

Paths (draft reasons, grouped by class):
- `_merge`, `_load`, `_pg_rows`, `_ch_rows`: row-writing / failure-marker paths touched by
  migration 0019. The M tests (T03/T06: split and context_hash) do not reach them; the
  stream unit tests run in the selection but do not pin the per-column marker semantics
  added by 0019.
- `_context_json`, `_context_columns`: context-layout helpers; T06 pins order-insensitivity,
  not every byte-layout mutant (near-equivalence plausible, unproven here).
- `_binding`, `_storable`, `_ingest`, `_ch_query`: DB-backed paths exercised only by the
  two unit tests with real sources (progress.md, Implementer).

Surviving mutant numbers per function (prefix `standard.values.stream.x`):

- `__merge__mutmut_`: 6, 7, 10, 11, 14, 15, 22, 23, 25, 27, 30, 31, 33, 34, 36, 37, 39, 40, 46, 47, 49, 52, 53, 55, 56, 62, 63, 65, 67, 70, 73, 74, 76, 77, 79, 80, 82, 83, 85, 86, 92, 93, 95, 98, 99, 101, 102, 108, 109, 111, 113, 116, 117, 119, 122, 123, 125, 126, 128, 129, 131, 132, 134, 135, 137, 138, 144, 145, 147, 150, 151, 153, 154
- `__load__mutmut_`: 24, 28, 30, 33, 43, 45, 46, 49, 51, 55, 56, 57, 58, 66, 69, 70, 88, 90, 93, 94, 95, 96, 97, 98, 99, 100, 101, 102, 103, 104, 105, 106, 107, 108, 109, 127, 128, 130, 131, 135, 136, 138, 142, 143, 145
- `_context_hash__mutmut_`: 5, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26
- `__pg_rows__mutmut_`: 6, 8, 10, 11, 12, 19, 22, 23
- `__ch_rows__mutmut_`: 5, 7, 11, 18, 19
- `__context_json__mutmut_`: 3, 7, 9, 11, 12
- `__binding__mutmut_`: 1, 8, 9, 11
- `__storable__mutmut_`: 1, 3, 6, 7
- `_ingest__mutmut_`: 4, 7, 22, 23
- `_ch_query__mutmut_`: 42, 46, 47
- `__context_columns__mutmut_`: 15, 17

split.py (pass, 0.9524): standard.values.split.x_split_cell__mutmut_10
