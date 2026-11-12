# P1-S07 tests fail before the implementation (L3)

Run: clone B on the test server, commit 6139189, `uv run pytest -q -p no:randomly --runxfail
tests/contract/p1_s07`, log `b-s07-test-3.log` (server `~/std-run/`): **15 failed in 27.95 s**, exit 1.
The step is in `tests/pending.txt`. In every test `std run --binding ID` itself works (P1-S06 is
built): exit 0, tier 0 states as the world builds them (the tests' state assertions before the
failing line pass). What is missing is the step: the recovery call, the log lines, the
`work.recovery_suggestion` table (the plan's migration) and the failure event. No failure is a
typo, an import or a fixture error: an earlier run (`b-s07-test-1.log`) failed all 15 on the test
writer's own fixture mistake (`no input database 'p1s07src'`); it was fixed before the runs below.

| Test | Failure reason (exception, message excerpt) |
|---|---|
| T01 | `psycopg.errors.UndefinedTable: relation "work.recovery_suggestion" does not exist` (the state asserts of both values passed) |
| T02 | `AssertionError: no event after the run records a failed recovery. Output: std run: binding 1: 6 values evaluated, 6 new; {'needs_review': 1, 'resolved': 1, 'unresolved': 4}` (run exit 0, states as expected) |
| T03 | `AssertionError: std logged request lines != 3 ... assert 0 == 3` (1,201 values evaluated, no `POST /parse` line) |
| X01 [500-1] | `AssertionError ... assert 0 == 1` (no `POST /parse` line) |
| X01 [501-2] | `AssertionError ... assert 0 == 2` |
| X01 [1000-2] | `AssertionError ... assert 0 == 2` |
| X01 [1100-3] | `AssertionError ... assert 0 == 3` |
| X02 | `UndefinedTable: relation "work.recovery_suggestion" does not exist` |
| X03 [location] | same `UndefinedTable` |
| X03 [country] | same `UndefinedTable` |
| X04 | same `UndefinedTable` |
| X05 [location-False] | same `UndefinedTable` (the state assert passed; the call counts are 0 by design today) |
| X05 [skill-True] | same `UndefinedTable` |
| X05 [organization-True] | same `UndefinedTable` |
| X06 | same `UndefinedTable` (the six-state assert of tier 0 passed) |

Notes:

- The X05 tests also pass their other asserts today (no call, no log line): they are guards against
  a recovery that is too wide, and fail now only because the table does not exist.
- Checked against the real service (a probe container of the fixture's image, label `std.test=1`,
  removed): `/health` returns `model_sha256`; `POST /parse` of `"1 Main St, Toronto, ON, Canada"`
  gives `city = toronto` and `country = canada`; the container's access log has one line
  `"POST /parse HTTP/1.1" 200 OK` per call (what `server_parse_calls` counts).
