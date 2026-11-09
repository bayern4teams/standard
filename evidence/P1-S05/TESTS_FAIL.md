# P1-S05 tests fail before the implementation (L3)

Run on the server clone at c660baa1d (no `standard.match` exists yet): `pytest --runxfail
tests/contract/p1_s05` on the new `refdb_loaded` volume (loaded and fully seeded by the warm-up run
`p0_s17 -k T02`), 19 failed in 48.31 s. Log: `~/std-run/p1s05-l3.log`.

18 tests fail with `ModuleNotFoundError: No module named 'standard.match'` at the line
`from standard.match.tier0 import decide`, which each test runs after its own oracle checks. The
oracle assertions of T02-T05, T11 and T12 (entities exist, sets and sizes from the test's SQL) and
the sandbox plantings of T06-T10 passed before that line, so the data and the fixtures are fine and
the tests fail for the missing module and function only. Fixtures (`refdb_loaded`, seeding) ran
without error.

| Test | Failure |
|---|---|
| T01 `..._software_developer_resolves_to_the_esco_entity_by_alias` | `AssertionError: occupation entities with the trusted name: [2937, 3503, 17300197], ESCO: 3503`. The plan's precondition ("no other entity of type occupation has this trusted name") is false in the loaded data: 2937 is another ESCO occupation (bd272aee-...) that has the alt label "software developer", and 17300197 is O*NET 15-1252.00 (alt title). Not a missing behaviour: reported to the lead (progress.md). |
| T02 | `ModuleNotFoundError: No module named 'standard.match'` |
| T03 | `ModuleNotFoundError: No module named 'standard.match'` |
| T04 | `ModuleNotFoundError: No module named 'standard.match'` |
| T05 | `ModuleNotFoundError: No module named 'standard.match'` |
| T06 | `ModuleNotFoundError: No module named 'standard.match'` |
| T07 | `ModuleNotFoundError: No module named 'standard.match'` |
| T08 | `ModuleNotFoundError: No module named 'standard.match'` |
| T09 | `ModuleNotFoundError: No module named 'standard.match'` |
| T10 | `ModuleNotFoundError: No module named 'standard.match'` |
| T11 | `ModuleNotFoundError: No module named 'standard.match'` |
| T12 | `ModuleNotFoundError: No module named 'standard.match'` (after the 2,000-name sample and the oracle counts) |
| 7 extra tests (rejection of one of two entities, rejection with a context, survivor not active, trusted current names, pause with a rule, flagged value resolved exactly, flagged value matching nothing) | `ModuleNotFoundError: No module named 'standard.match'` |

## Update 2026-11-09: T01 changed by owner decision P1S05-Q (1a)

The T01 row above is superseded. The plan's example "software developer" is a trusted name of three
occupation entities in the loaded data (a false precondition, not a missing behaviour). T01 now uses
the ESCO alt label "battery software developer". Its own SQL oracle first asserts that exactly one
trusted occupation entity has that name and that it is the ESCO entity found by its URI
(`ESCO_SOFTWARE_DEVELOPER`, not by number), then asserts `resolved` + `tier0.alias`. All other
assertions are unchanged. L3 does not apply as a red run (the code exists); see progress.md for the
server evidence (oracle passes, T01 passes, T01 fails with a swapped expected entity).
