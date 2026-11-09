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
