# P1-S07 red team, round 1

Head tested: `099fcc8` (no step paths moved between `c3971c7`/`738c5eb` and it:
`git log 099fcc8..HEAD -- src/standard/match tests/contract/p1_s07 tests/support` is empty and
HEAD *is* `099fcc8`). Graphs not used (#164): the step is one new module (`match/recovery.py`),
one migration (`stdwork/0008_recovery.sql`) and ten lines of `pipeline.py` wiring — they,
`events.record` and the locked tests were read directly.

Probe file: `redteam/test_rt_p1s07.py` (9 test functions, run by copying into
`tests/contract/p1_s07/` for the run only, removed after — the P0-S16 pattern). Raw outputs:
`raw_contract_rerun.txt` (step suite), `raw_probes_run1.txt` (my probes, first run: 2 failures
were probe bugs, see findings note 1), `raw_probes_run2.txt` (all nine pass),
`raw_clean_clone.txt`, `raw_guards.log` / `raw_guards_final.log`. Own SQL on
`work.recovery_suggestion`, `work.decision_event`, `work.run`,
`information_schema.role_table_grants` and service-side request counts throughout (D1).
Libpostal was the #296 remote service (`STD_LIBPOSTAL_URL`, fixture pinned `model_sha256 =
736a2541…11558` verified at `/health` before the runs); nothing was pulled or built.

**Result: 12 PASS, 0 FAIL, 0 LIMIT, 0 OWNER, 2 DEFERRED** — the step holds; findings are
low/notes. The two open owner questions from the test phase (T01 plan conflict, T02 loose event
text) stay open and are not recounted here.

## Re-run

| Check | Outcome |
|---|---|
| `PYTEST_XDIST_AUTO_NUM_WORKERS=1 .venv/bin/python -m pytest tests/contract/p1_s07 -q` at `099fcc8` | `15 passed in 33.01s`, 0 failed, 0 skipped (`raw_contract_rerun.txt`) — equals the implementer's remote-path acceptance (`~/std-logs/p296b-p1s07-remote.log`, 15 passed on 2026-12-07); re-run by me, not reused (I4) |
| RT-ALL-01: `git clone` into a scratch folder + `uv sync --frozen` + the same suite at `099fcc8` | `15 passed in 33.13s`, 0 skipped (`raw_clean_clone.txt`) — same counts |
| `bash scripts/guards/run_all.sh --cloud "$(git merge-base origin/main HEAD)"` | 8/8 at the commit carrying this file (`raw_guards_final.log`). The pre-commit run had one fail, `check_contract_untouched`, caused only by two *untracked probe files of the sibling red teams* (`tests/contract/p1_s06/test_rt_p1s06.py`, `p1_s08/test_rt_p1s08.py`) in the working tree at that moment — not this step's paths (`raw_guards.log`) |
| `scripts/verify.sh --cloud --step P1-S07` (full suite + mutation gate) | **DEFERRED (local)**: the `--cloud` marker expression excludes `libpostal`, so it would run *zero* tests of this step while burning hours beside the live gate runs; my re-run of the step's pytest scope (row 1) covers its 15 tests against the real service. Exact command: `bash scripts/verify.sh --cloud --step P1-S07` |
| `evidence/P1-S07/verify.json`, `mutation.json` | absent — the step's evidence is only `progress.md` + `TESTS_FAIL.md` (finding 2) |

## Attacks

| # | Attack (expected) | Verdict | Observed (excerpt) |
|---|---|---|---|
| 1 | RT07-01 (own, claim progress.md choice 2 "a re-run does not repeat calls"): run `std run` twice over 3 values. Expected: second run makes 0 std log lines AND 0 server-served `/parse` (counting-proxy side, independent of std), no new rows, no PK duplicates; `std_app` grant = SELECT/INSERT/UPDATE only (choice 8) | PASS | `parse_lines == 0`, `server_parse_calls` unchanged, `6 rows / 3 values`, `dup_rows == 0`, `grants == {'SELECT','INSERT','UPDATE'}` |
| 2 | RT07-02 (own, claims choice 5 + "a failed run continues where it stopped"): 600 values, my relay server (a real socket service forwarding to the real libpostal) answers the **second** batch with 502. Expected: exit 0, run `done`, batch 1's 500 values keep their suggestions, exactly one failure event on subject `run`; then the service back: the resume run makes exactly **1** call for the 100 left, no duplicates, stored `model_sha256` = the service's own | PASS | run 1: `parse_lines == 2` (both attempts logged before sending, choice 6), served calls `+1`, `500 of 600 recovered`, `missing == 100`, `fail_events == 1`; run 2: `parse_lines == 1`, served `+1`, `600 of 600`, `fail_events == 0`, `dup_rows == 0`, `sha == 736a2541…11558` |
| 3 | RT07-03 (own, label/eligibility edges vs the **real** service): SQLi address `1 Main St'); DROP TABLE work.recovery_suggestion; --, Toronto…`, `$$…$$`, Cyrillic address, garbage address, ALL-CAPS, ~5000-char, embedded newline, one address shared by 3 values, country-only address, empty address; expectation = the service's own `/parse` answer for the same batch taken before the run (L2, not std's code). Expected: exit 0, one call, suggestions byte-equal to the service's components, empty address never sent, hostile value round-trips, table intact | PASS | `parse_lines == 1`, served `+1`; every `got[k] == expected[k]` (caps → `canada`/`toronto` lower case; garbage and cyrillic → what the service itself returned for them; `onlycountry` → country row only); `emptyaddr == {}` (the `<> ''` eligibility rule holds) |
| 4 | RT07-04 (own, failure-shape contract, choice 5 "caught: httpx.HTTPError, bad shape ValueError/KeyError"): 4 parametrized bad service shapes — fewer results than addresses, item without `components`, `/health` without `model_sha256`, non-JSON body — served by my own threaded HTTP server (real socket; `unittest.mock` untouched, `check_no_mocks` green). Expected each: exit 0, run `done`, 0 suggestions, exactly one failure event | PASS | `9 passed` (`raw_probes_run2.txt`): each shape `suggestions(w) == []`, `fail_events(w) == 1`, run row `done` |
| 5 | RT07-04b (own, label extraction): duplicate `country`×2 + `city`×2 + unknown label `road`. Expected: one row per component (PK), unknown label ignored, no failure event; which duplicate wins is deliberately **not** pinned (note 3) | PASS | `set == {'country','city'}`, `country ∈ {alpha, canada}`, `city ∈ {toronto, second}`, `road` absent, `fail_events == 0`, `tier0_result` has `state` |
| 6 | RT07-05 (own, RT-DATA-06): two concurrent `std run` on one binding (300 values). Expected: exactly one exit 0, the other refused with `already active`, exactly one `done` run row, exactly 1 served call, 300 suggestions, no duplicates | PASS | `sum(rc==0) == 1`, loser text `run already active for binding 1`, `run rows == ['done']`, served calls `+1` only, `recovered == 300`, `dup_rows == 0` — the advisory lock (`LOCK_SQL`) refuses the second run before `INSERT INTO work.run` |
| 7 | RT-ALL-03: the progress.md claims checked by my own SQL/counts, not the implementer's output (I4): re-run-no-repeat + resume-where-stopped (rows 1–2), migration shape + grant (row 1), one-log-line-per-call incl. the failed attempt (row 2), event `evidence.model_sha256` of the service (row 2), eligibility excludes empty address (row 3) | PASS | rows above; ≥2 claims verified with own SQL (D1) |
| 8 | RT-ALL-04: read the step diff (`7b7edbf`: `recovery.py`, `0008_recovery.sql`, 10-line `pipeline.py` wiring, `test_recovery.py`) for stubs, dead code, unused config, silent `except` (C4, F6) | PASS | no stubs; the single `except (httpx.HTTPError, ValueError, KeyError)` records an event with `type(exc).__name__: {exc}` and a `payload` — not silent, and probed live by rows 2/4; every module constant used; migration has CHECKs + PK + grant |
| 9 | RT-ALL-05: grep the step diff and my raw logs for `.env` secrets | PASS | diff carries only config **names** (`STD_TEST_*`, `STD_LIBPOSTAL_URL`); `password/secret/token/api_key` count in my three run logs: 0 |
| 10 | RT-ALL-06: diff for anything run outside the tested path (`.pth`, sitecustomize, plugins, hooks, `[build-system]`/`[tool.uv]`, git hooks) | PASS | the diff adds `src/` files, a lazy call in `pipeline.run`, a migration, tests, and the #296 **test-harness** counting proxy in `tests/support/containers.py` (owner-accepted route); nothing runs at install or interpreter start |
| 11 | Tests read for weakening (assertions vs the plan, expected values copied from code, hidden skips): `test_p1_s07_recovery.py`, `p1_s07_world.py`, `conftest.py`, `MUTATE.txt` | PASS | no skip/xfail/marker games (only `libpostal`, run live here); `T03`/`X01` recompute `ceil` themselves; every state/count assert is own SQL; the counting proxy is harness-side, independent of std's log. The two soft spots are the **already-logged owner questions** (T01 state pair, T02 loose event text) plus note 4 |
| 12 | RT-ALL-01: re-run from a clean clone (`git clone` + `uv sync --frozen`) — the step's contract suite | PASS | `15 passed in 33.13s`, same counts (Re-run table) |
| 13 | RT-ALL-02: mutation gate with Hypothesis profile `deep` over `MUTATE.txt` (`recovery.py`, M test T03) | DEFERRED (local) | not run here and never run for this step (`ls ~/std-logs | grep gate`: no p1s07 entry; progress.md STATE: "mutation gate not run"): T03 drives a 1201-value live run per mutant — hours beside the heavy runs two sibling agents are running now on 6–7 G free. Exact command: `uv run python scripts/mutation_gate.py --step P1-S07` (profile `deep`, flock `/tmp/std-heavy-2.lock`) |
| 14 | `scripts/verify.sh --cloud --step P1-S07` end-to-end | DEFERRED (local) | see Re-run row 4 — and note that in cloud mode the step's own 15 tests are **excluded** by the marker expression, so this row proves nothing the suite re-run does not; exact command there |

## Findings (none is a FAIL)

1. **Probe-bug note (transparency):** run 1 (`raw_probes_run1.txt`) failed RT07-01/02 with
   `KeyError: 0` (I indexed `dict_row` results positionally) and a relay whose counter dict I
   cleared away — both in my probe, fixed in run 2 (`9 passed`). Incidental observation while
   the relay was broken: a connection **reset mid-`/parse`-response** is also caught (it is a
   `httpx.TransportError`) — run exit 0, `done`, one failure event. Supports choice 5 beyond
   the four shapes row 4 pins.
2. **LOW (F1), missing evidence files:** `evidence/P1-S07/` has no `verify.json` and no
   `mutation.json` (same finding as P0-S09/P0-S16 round 1). `check_evidence` passes (existence
   rule for a step not yet at ACCEPT), so the 8/8 gate holds; a lead run of `verify.sh --cloud
   --step P1-S07` plus the deferred gate (row 13) would create both.
3. **Note:** no test pins *which* value wins when the service returns two components with the
   same label; `parse()` takes the first (`setdefault`), which is what progress.md states —
   my probe 04b deliberately asserts only "one row per component" so it cannot copy the
   implementation's choice as its expected value (L2).
4. **Note (test softness, not a FAIL):** `X03` reads `shown.get("entity_id", entity)` — if the
   key were absent the assert would pass vacuously; the plan only says "jsonb", and my row-5
   probe confirms `tier0_result` is a dict with `state`, so today the key exists on resolved
   results (T03 world proves it with the planted `canada` entity). A tightened X03 would be
   `shown["entity_id"] == entity`.
5. **Note:** `ELIGIBLE_SQL` keys pagination on `value_id > last` **and** `NOT EXISTS suggestion`;
   my row-2 probe exercised the interaction (a stopped run resumes exactly at the first value
   with no suggestion). A value whose batch-1 row was written but whose sibling component
   failed would be skipped on resume by design (one row marks the value recovered) — not
   reachable on the real service (row 4/5 paths write nothing), so no FAIL.

DEFERRED (local): rows 13 and 14 (exact commands there).
