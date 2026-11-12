# P1-S04 progress

## Test writer

### STATE (updated after every unit; a cut-off session continues from here)

Worktree branch `worktree-agent-a469efcfbf04decf5`, fast-forwarded from `3bd0067` to
`impl/phases-0-3` at `dec1871` (the worktree was not cut from that branch as the brief said).

Done:

- `tests/contract/p1_s04/p1_s04_world.py` (helpers), `test_p1_s04_writemode.py` (T01 + writemode
  confirm), `tests/pending.txt` line `P1-S04`. Ruff clean. Not yet run on the server.

Next (exact):

1. Write `test_p1_s04_mode_r.py` (T02, PostgreSQL and ClickHouse), `test_p1_s04_actions.py`
   (T03, T04), `MUTATE.txt`; then
   `uv run ruff check tests/contract/p1_s04 && uv run ruff format tests/contract/p1_s04`.
2. Sync to the server clone `~/std-run/standard-b` (bundle, see the brief) and run
   `pytest -q -p no:randomly --runxfail tests/contract/p1_s04` under `/tmp/std-heavy-2.lock`,
   log `~/std-run/b-s04-1.log`.
3. Write `evidence/P1-S04/TESTS_FAIL.md`, run the guards, commit `TEST P1-S04: ...`.
