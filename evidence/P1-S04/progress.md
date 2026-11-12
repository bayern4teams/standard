# P1-S04 progress

## Test writer

Graphs: codebase-memory `search_graph` used once (found `vocab.require_owner`,
`db/ident.std_column_names`, P0-S03 T05); graphify and graft have no build in this worktree, so
`cli.py`, `tests/support/`, `tests/contract/p1_s03/` were read directly.

### STATE (stopped for the usage limit, 2026-11-12; a later session continues from here)

Worktree `/home/bayern/Projects/standard/.claude/worktrees/agent-a469efcfbf04decf5`, branch
`worktree-agent-a469efcfbf04decf5`. The worktree was at `3bd0067` (not cut from
`impl/phases-0-3` as the brief said); it was fast-forwarded (`git merge --ff-only`) to
`impl/phases-0-3` at `dec1871`.

Done (all committed as WIP, nothing run on the server yet, no server run is going):

- `tests/pending.txt`: line `P1-S04`.
- `tests/contract/p1_s04/p1_s04_world.py`: helpers.
- `test_p1_s04_writemode.py`: T01 (PostgreSQL owner W, member W, SELECT + column UPDATE D, one of
  two bound tables D; ClickHouse full grants W, read-only D, ALTER without CREATE on `std` D) and
  `writemode confirm` owner-only. Ruff clean.
- `test_p1_s04_mode_r.py`: T02 (PostgreSQL, ClickHouse). Ruff clean.
- `test_p1_s04_actions.py`: T03 (+ in-place with a key and owner-only confirm, json_array,
  ClickHouse) and T04. **Ruff not yet run on this file.**

Next (exact, in this order):

1. `uv run ruff check tests/contract/p1_s04 && uv run ruff format tests/contract/p1_s04`
2. Write `tests/contract/p1_s04/MUTATE.txt` (as `tests/contract/p1_s05/MUTATE.txt`):
   `module src/standard/bindings/actions.py`, `test P1-S04-T04`. WIP commit.
3. Sync to the server clone `~/std-run/standard-b` (bundle `std-b.bundle`, see the brief), check
   `df -h /home`, run in the background
   `pytest -q -p no:randomly --runxfail tests/contract/p1_s04` under `/tmp/std-heavy-2.lock`,
   log `~/std-run/b-s04-1.log`, exit file `~/std-run/b-s04-1.exit`.
4. Every test must fail with "not implemented in this version" (exit 2) or the missing message;
   fix any typo, import or fixture error. Not yet checked on a real server: `GRANT ... ON std.*`
   for a database that does not exist, `system.query_log` rows of the test user, the
   pg_stat_activity sampling thread.
5. Write `evidence/P1-S04/TESTS_FAIL.md`, the choices below in full, run
   `uv run ruff check`, `uv run ruff format --check`,
   `bash scripts/guards/run_all.sh --cloud "$(git merge-base origin/main HEAD)"`, commit
   `TEST P1-S04: ...`.

### Choices the plan leaves open (each taken with the recommendation; the lead may overrule)

1. **"Bound table"** = the table of a binding. Every test confirms its bindings, so the tests hold
   whether suggested bindings count or only confirmed ones (other option: pin one reading).
2. **Owner-only confirmation texts** (after `type exactly: `): `confirm writemode <name> <mode>`;
   `confirm action <binding_id> add-id-columns` and
   `confirm action <binding_id> add-id-columns in-place`. Options: `--actor NAME --actor-type human`
   as in P1-S03.
3. **`actions confirm --add-id-columns` without `--in-place`** confirms the row with
   `in_place_correction = false` (T03 uses it after the #128 refusal).
4. **Where the reason is**: the plan names no column for it; the test requires `no_row_key` in the
   output of `std actions suggest` only (other option: also in the event payload).
5. **T02, PostgreSQL**: a session that ends leaves pg_stat_activity, so the test samples the view
   every 10 ms while the command runs, proves with its own marker session that the sampling saw
   the user, and also compares the table's columns and rows. Transaction control, `SET`, `SHOW`
   and a server-side cursor over a SELECT count as "nothing but SELECT". ClickHouse:
   `system.query_log` rows of the user (`QueryStart` and `ExceptionBeforeStart`) must all have
   `query_kind = 'Select'`.
6. **ClickHouse "full grants"** = exactly the plan's three grants plus `SELECT` on the source
   database (other option: `GRANT ALL`); "read-only" = `SELECT` on the source database only.
7. **`detect` never sets `write_mode`** and records no `writemode.confirm` (asserted in T01).
8. `action.confirm` has `subject_id` = the binding ID as text, and `column_action.event_id` points
   at it; `writemode.confirm` is the event `source_db.write_mode_event_id` points at.
9. Extra tests beyond the table, from the plan's prose: member of the owner role, one of two bound
   tables, ClickHouse partial grants, `writemode confirm` and `actions confirm` owner-only,
   in-place true with a key, false for json_array and ClickHouse, the 52-byte boundary in T04.
