# P0-S05 surviving mutants in core modules (03 §6)

Module `src/standard/events.py`. Kill rate 0.967 at the run of this commit. The three survivors below are not killed by the M tests (T01, T02, T04, T05) and the unit tests. SQL strings are module constants, which mutmut does not mutate, so their text is covered by the contract tests T01-T06 on the database but not by the mutation gate.

| Mutant | Change | Why it survives |
|---|---|---|
| standard.events.x_apply_pending__mutmut_1 | default `limit=1000` becomes `1001` | Only a test with more than 1000 pending events can tell them apart; the plan fixes no behaviour for the limit beyond "up to `limit` events". The unit test checks the limit with `limit=4`. |
| standard.events.x_apply_pending__mutmut_54 | `os._exit(1)` of the crash hook becomes `os._exit(None)` | The hook runs only when `STD_TEST_CRASH_AFTER_REF_COMMIT` is set, and only the real-process test T03 sets it. T03 is not an M test (a mutant under it would kill the mutmut worker), so the gate never runs it. T03 passes on the original code; `os._exit(None)` raises a `TypeError` instead of exiting, which the apply loop would report as a handler error, so T03 would see an event with `applied_at` set or an exit that is not a crash. Not run under mutation: not checked. |
| standard.events.x_apply_pending__mutmut_55 | `os._exit(1)` becomes `os._exit(2)` | The plan gives no exit status for the crash; T03 checks the database state, not the code. Equivalent for every test the plan asks for. |
