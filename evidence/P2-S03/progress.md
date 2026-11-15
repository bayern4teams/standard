# P2-S03 progress

## Test writer

- Graphs: not used (the existing code is small: `match/tier0.py`, `norm.py`, two migrations, read directly).
- Done: `tests/contract/p2_s03/` (T01-T04 in `test_p2_s03_real.py`, T05 and X01 in `test_p2_s03_orgkey.py`, T06 and X02-X04 in `test_p2_s03_planted.py`, `p2_s03_world.py`, `MUTATE.txt`), `P2-S03` in `tests/pending.txt`, `TESTS_FAIL.md`.
- Names the plan does not fix (documented at the top of `p2_s03_world.py`): `org_key(value, forms)` pure in `standard.match.tier1`; `legal_forms(ref, country)`; `retrieve(ref, work, *, binding, norm_value, context, policy) -> list[{entity_id, name_id, lexical}]` (writes nothing); `save_retrieved(work, value_id, ref_fingerprint, candidates)`.
