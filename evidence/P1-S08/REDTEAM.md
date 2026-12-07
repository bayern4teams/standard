# P1-S08 red team, round 1

Head tested: `099fcc8` — the step's code (`src/standard/writeback/ddl.py`, `ch_str` in
`db/ident.py`, the `cli.py`/`config.py` wiring) is byte-identical to the head the implementer ran
(`git log 6bfa97d..HEAD -- src/standard/writeback/ddl.py src/standard/db/ident.py` is empty: the
last touch was the P3-S07 WIP commit, which this round re-ran through the step suite). Graphs not
used (#164): no indexed graph project for this cwd; `ddl.py`, `cli.py`, `config.py`, `ident.py`,
`confirm.py`, all five test files and `p1_s08_world.py`/`p1_s04_world.py` were read directly.

Probe file: `redteam/test_rt_p1s08.py` (5 probes, run by copying into `tests/contract/p1_s08/`
for the run only, removed after — the P0-S16 pattern). Raw outputs: `redteam/raw_probes.txt`.
Own SQL on `information_schema`, `pg_class`, `system.columns`, `system.tables` and the ALIAS
columns throughout (D1).

**Result: 12 PASS, 0 FAIL, 0 LIMIT, 1 OWNER, 1 DEFERRED** — the step holds under every probe that
could run. OWNER-1 is a design gap (who creates `std_dict` in mode W ClickHouse), the fail-closed
error behaviour around it is good. Notes 1 to 3 are observations for the lead.

## Re-run

| Check | Outcome |
|---|---|
| `PYTEST_XDIST_AUTO_NUM_WORKERS=1 .venv/bin/python -m pytest tests/contract/p1_s08 -q -p no:randomly` at `099fcc8` | **PASS**: `20 passed in 81.38s`, 0 failed, 0 skipped — all six contract tests (T01-T06), the three plan extras and the two file checks; the `unicode-fixed-space` flake the implementer hit is the fixed `ch_fit` version (fixed in `771cdde`, proved there, green for me) |
| RT-ALL-01: `git clone` into scratch + `uv sync --frozen` + the same suite at `099fcc8` | **PASS**: `20 passed in 76.23s`, 0 skipped (`raw_probes.txt`) — same counts as the in-place re-run |
| RT-ALL-02: `scripts/mutation_gate.py --step P1-S08` | **PASS (vacuous, #167)**: `MUTATE.txt` lists no module and no M test, the gate passes without running mutmut and wrote a fresh `evidence/P1-S08/mutation.json` (`"modules": []`, `"reason": "no modules"`) — replaces the missing artifact (finding F2 of P0-S09/P0-S16 did not apply here: no stale `verify.json` claim existed); the step's own open question 3 (mark T04 M and list `writeback/ddl.py`) is still for the lead |
| `bash scripts/guards/run_all.sh --cloud "$(git merge-base origin/main HEAD)"` at the commit carrying this file | see footer (8/8) |
| `scripts/verify.sh --cloud --step P1-S08` (full suite + gate + nested verify) | **DEFERRED (local)**: hours on this box, which runs sibling red-team children in parallel (one pytest session at a time is also a hard rule after the P1-S05 volume incident); the step's own pytest scope, the mutation gate and the guards were re-run by me (rows above). Exact command: `bash scripts/verify.sh --cloud --step P1-S08` |

## Attacks

| # | Attack (expected) | Verdict | Observed (excerpt) |
|---|---|---|---|
| 1 | Step attack T01-T06 re-run (spikes, exact mode-D statements + apply both sides, 9 hostile-identifier cases, no-rewrite proofs, files) | PASS | `20 passed in 81.38s` (Re-run); expected values all from the plan text and the tests' own SQL (read: row 13) |
| 2 | RT-SQLI-01 beyond the generator (own probe RT08-05): one ClickHouse table AND column name each mixing backslash + single quote + semicolon (`a\'b;c`) — no `gen.hostile_identifier` draw produces this; the script is then run statement-by-statement through the tests' `;`-splitter | PASS | `5 passed`; own SQL: `system.columns` shows `rt08b\\'c;d_std_id Nullable(UInt64) ALIAS` + status; map value 881 reads through the ALIAS, unmapped reads NULL; `count()` still 6, `system.tables` count unchanged |
| 3 | RT08-02 (own): ClickHouse **same-table context** end to end — progress.md open question 2 says NO test covers it; a `people.skills` binding with context `{"country": "s.`country`"}` (no chained dict): plan → DBA run → map fill → reload → read ALIAS. Expected: `s.` removed, context-dependent IDs (Paris/FR=1001, Paris/US=1002), empty and unmapped contexts NULL | PASS | all 5 rows exact (own SELECT); `system.columns` of `std.map_<b>` = `raw_value, country, entity_id, status, entity_ids, statuses`; script holds only the placeholders (`re.findall("PASSWORD '([^']*)'") ⊆ {"<DBA sets>", "<set by DBA>"}`) |
| 4 | RT08-01 (own): mode-D `apply` after a PARTIAL DBA script (status column only, T04 tests only none/all). Expected (implementer "what the implementer must know"): non-zero, names `skills_std_id` and `std writeback plan`, and no DDL by `apply` itself | PASS | exit≠0, both strings present; `information_schema` after: columns are `id, skills, skills_std_status` only — `apply` added nothing; rows still 8; no login password in the plan text or output |
| 5 | RT08-03 (own): mode W ClickHouse `apply` (implementer choice 2/4 — no test runs it). Expected per the claims: without `SRC_TESTCH_DICT_PASSWORD` exit≠0 naming the key and nothing created; with it, `apply` runs its own statements and the binding works. Attacked with a password holding a single quote (`Rt08'PW9f3`, exercises the `ch_str` escaping of the substitution) | **OWNER-1** | refusal and escaping PASS (`SRC_TESTCH_DICT_PASSWORD` named, `ch_alias()` empty, no password in output); but with the key: exit 1 — `std_dict: Authentication failed: password is incorrect, or there is no user with such name` — the mode-W statement list omits `CREATE USER` (plan: mode D only) and mode W has no DBA, so user `std_dict` never exists and the mode-W ClickHouse binding can never load. The statements DID run (my SQL: both ALIAS columns exist, `std.map_<b>` exists) and the failure is fail-closed (`The previous map is back`); after I create `std_dict` with the same escaped password myself, the SAME dictionary loads and the ALIAS maps 777/resolved — the gap is only who creates the user |
| 6 | RT08-04 (own): mode W PostgreSQL `apply` by the app user (open question 4: no test pins which command runs mode W). Both branches: non-owner app must be refused with the table unchanged; owner app must add the two columns and the autovacuum reloptions without touching rows | PASS | exit≠0 as non-owner, `information_schema` unchanged (`id, skills`); after `ALTER TABLE .. OWNER TO app`: exit 0, columns `+ skills_std_id bigint, skills_std_status text`, `reloptions` hold `autovacuum_vacuum_scale_factor=0` and `autovacuum_vacuum_threshold=10000`, count still 8 |
| 7 | RT-ALL-03 (D1): the progress.md/plan claims of the step checked with my own SQL, not the implementer's output — at least two directly: (a) ALIAS null-semantics and context keys (row 3, my own map data + own SELECT), (b) no-rewrite claims (suite T06 rows re-run green), (c) mode-W DDL really executed by `apply` (row 5, own `system.columns`/`system.tables`) | PASS | rows 3, 5, 6; all expected values mine |
| 8 | RT-ALL-04: read the step diff (`2954a8e` + its later edits to `ddl.py`) for stubs, dead code, unused config, silent `except` | PASS | no stubs; `ddl.py` has one `try/finally` per client (close only) and the lazy `ch` import is commented (cycle); no bare/silent except; `NAME`/`SAME_ROW`/`JOINED` regexes all used; cli prints one redacted line for `PlanError`/`IdentifierError`/`ClickHouseError` like every other command |
| 9 | RT-ALL-05: every `.env` value (>5 chars) grepped through my five `rt-s08-*.log` files and the step diffs | PASS | only the non-secret literals `clickhouse`, `postgres`, `standard` overlap (usernames/kinds, same as P0-S16 round 1); the mode-W test password (`Rt08'PW9f3`) is a fixture secret, mine |
| 10 | RT-ALL-06: diff for anything run outside the tested path (`.pth`, sitecustomize, plugins, hooks, `[build-system]`/`[tool.uv]`, git hooks) | PASS | the diff adds `writeback/ddl.py`, lazy CLI wiring behind `std writeback`, one `.gitignore` line, one `.env.example` comment and the `_SRC_KEY` regex change; nothing runs at install or interpreter start |
| 11 | RT-ALL-01: clean-clone re-run (`git clone` + `uv sync --frozen`) of the step suite | PASS | `20 passed in 76.23s` at `099fcc8` (Re-run) |
| 12 | RT-ALL-02: mutation gate for the step (profile deep would be hours — run in its trivial mode instead) | PASS (vacuous, #167) | `mutation_gate: OK, no modules in tests/contract/p1_s08/MUTATE.txt`; fresh `evidence/P1-S08/mutation.json` committed with this file |
| 13 | Tests read for weakening (assertions vs the phase file, expected values copied from code, hidden skips): all 5 files + `p1_s08_world.py` + `conftest.py` | PASS | no `skip`/`xfail` anywhere (grep shows only `# fmt: skip`), `tests/pending.txt` has no `P1-S08` line; T04 asserts the EXACT statement list (`norm_sql(script) == want`), `pg_expected` is written from the plan's text not from code output; T01/T02/T03 read the ALIAS columns and compare to their own map data; `run_plan` proves file==stdout; the only looseness is deliberate and documented (status-array checked for mapped elements only, choice 7) |

## Findings

### OWNER-1: mode W ClickHouse has no way to create `std_dict`, so its dictionaries can never load

`ch_statements` puts `CREATE USER IF NOT EXISTS std_dict` in the mode-D branch only (plan:
"mode D only"), and `apply` mode W replaces only `<set by DBA>` — no code path and no actor in
mode W ever creates the user. A mode-W ClickHouse binding therefore: `apply` runs its own DDL
(both ALIAS columns and `std.map_<b>` are really created), then `refresh` fails the load check
with `std_dict: Authentication failed` and exits 1, fail-closed ("The previous map is back").
This is a design/plan question (who creates the user in mode W: `apply` with the `.env` password,
or a documented DBA bootstrap), not a coding slip — hence OWNER, not FAIL (#154). Related: the
step never says which privileges the mode-W app user needs on ClickHouse (open question 4 names
no command; on 26.8 `EXCHANGE TABLES` is not even a grantable access type), which the owner
decision should settle together with this. Repro: `cp evidence/P1-S08/redteam/test_rt_p1s08.py
tests/contract/p1_s08/ && pytest tests/contract/p1_s08/test_rt_p1s08.py -k RT08_03 -q` (then
remove the copy); the probe PASSES by recording the auth failure and the manual-user-created
fix-up, so it will not hide a future fix — change the probe when the design lands.

## Notes (not findings)

1. The ClickHouse deviations from the plan text (no `DEFAULT` on the array dictionary attributes,
   `GRANT SYSTEM RELOAD DICTIONARY ON *.*`) are the lead-approved answers to open question 1
   (implementer choice 1); the plan file itself is unedited — the owner may want 20-phase-1.md
   annotated once.
2. Open questions 3 (mutation gate: mark T04 M + `writeback/ddl.py`) and 4 (mode W execution
   path, see OWNER-1) of the test writer are still open with the lead; this round's gate pass is
   vacuous until 3 is decided.
3. `config.py`'s lazy `_SRC_KEY` regex makes `SRC_X_DICT_PASSWORD` the dict password of block `X`;
   a real block literally named `X_DICT` may then not use `PASSWORD` (ponytail note in code) — an
   honest owner `.env` could hit it by accident; harmless (key not parsed) but worth a line in
   the owner docs.

DEFERRED (local): the full `scripts/verify.sh --cloud --step P1-S08` (exact command in the Re-run
table); the GPU/libpostal/owner-database attacks of the playbook are not applicable to this step.
