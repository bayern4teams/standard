# P2-S10 progress

## Test writer

- Graphs: not used (the step is small; code found by grep and reading `vocab.py`, `models/__init__.py`, `audit/pause.py`, the `stdwork` migrations and the P2-S01 tests).
- Done: `tests/contract/p2_s10/` (`p2_s10_world.py`, `test_p2_s10_approve.py` for T01 and T02, `test_p2_s10_guard.py` for T03), `P2-S10` in `tests/pending.txt`, `TESTS_FAIL.md`. Failure run on the server (`p2s10-test-1`): 10 failed, all for the missing command or `match/policy.py`.
- Run only needs the empty `refdb` and `work_db`; no `refdb_loaded`.
- Choices the plan leaves open (listed in `p2_s10_world.py`): recommendation.json keyed by entity type with the column names as keys; run.json as `{"sha256": {file: hex}}`; confirmation shape `approve policy <type> <8 hex>` (which hash is the sha8 is not tested); the grep guard reads `*.py` only; the tampered-report test proves the refusal by approving the restored report.
- Open questions: see the lead report.
