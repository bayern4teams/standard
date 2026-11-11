# P1-S03 tests fail before the implementation (L3)

Run on the server (clone ~/std-run/standard at 111e96db6, source tree without `bindings/detect.py`),
`pytest --runxfail tests/contract/p1_s03`, log `~/std-run/c-s03-t1.log`: **17 failed**, 0 passed.
Every test fails for the missing behaviour: the command it drives exits 2 with
`std bindings suggest: not implemented in this version` (all tests but T03/T04/T05 call `suggest`
first; those need a suggested binding, so they fail at the same line). No test failed on a fixture,
import or typo.

| Test | Failure |
|---|---|
| T01 skills column suggested as skill | `std bindings suggest --db testpg` exited 2: not implemented |
| T01 no signal gives "no type found" | same |
| T02 JSON array of skill names | same |
| T02 native_array / delimited never suggested | same |
| T03 run refuses an unconfirmed binding | same (needs the suggested binding) |
| T04 confirm owner-only and human (+ delimiter, unknown type, reject) | same |
| T05 one-to-many join rejected (+ one-to-one stored, confirm re-check, `;` and invalid expression) | same |
| T06 model vote (gpu) and unreachable endpoint | same |
| T07 PostgreSQL row key, ClickHouse row key NULL | same (`testpg` / `testch`) |

Not yet shown: that each test passes after the implementation (see progress.md, next step).

## Tests added for the owner decisions of 2026-11-11 (L3)

Run on the server (clone ~/std-run/standard at 897e294db: the WIP implementation 43114a8 with the
SQL-building fix fe1a7c3, before any code for the two decisions),
`pytest -q -p no:randomly --runxfail tests/contract/p1_s03 tests/unit`, log `~/std-run/a-s03-2.log`:
**5 failed, 441 passed**. The four new tests fail for the missing behaviour; the fifth is the GPU
half of T06 (no model endpoint on that machine: "STD_LLM_URL and STD_LLM_MODEL are not set").

| Test | Failure |
|---|---|
| `test_P1_S03_set_context_records_binding_set_context` (PostgreSQL) | `0 binding.set_context events, not 1`: the action is not recorded |
| `test_P1_S03_clickhouse_context_is_checked_stored_and_recorded` | a valid ClickHouse context is refused (exit 1, "Stream should be used within a context"): the ClickHouse `set-context` path had never run and does not work |
| `test_P1_S03_duplicate_dictionary_key_drops_the_alias_context` | same refusal (exit 1): the ClickHouse path does not work, and no `ch_context_dicts` check exists |
| `test_P1_S03_confirm_drops_a_stored_alias_context_with_a_duplicate_key` | `confirm` exits 1 with the same refusal |

The run before these tests (clone at fe1a7c3, log `~/std-run/a-s03-1.log`): 2 failed, 440 passed.
The 17 first tests of this step pass but the GPU half of T06; the other failure was
`tests/unit/test_refdata_live.py::test_attempt_retries_a_range_the_server_cannot_satisfy` (a live
call to publicsuffix.org answered 206, not 416; not a P1-S03 test; it passed in the next run).
