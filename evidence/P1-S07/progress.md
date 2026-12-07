# P1-S07 progress

### STATE (implementer)

- Done: `src/standard/match/recovery.py`, migration `stdwork/0008_recovery.sql`, wiring in `pipeline.py`,
  `tests/unit/test_recovery.py` (2 pass locally).
- Running: nothing. `a-s07-impl-1.log`: 476 passed (p1_s07 + unit); `a-s07-impl-2.log`: p1_s06 10 passed.
- Next: final commit done; mutation gate not run (verify.sh is not allowed for this role).

## Implementer

Graphs (E1): not used; I read pipeline.py, tier0.py, events.py, config.py and the test world directly.

Choices (owner away, simplest option):
1. Recovery runs in `pipeline.run` after tier 0, in `recovery.recover`; `counts.recovery_suggestions` is added.
2. Eligible: current mapping `unresolved` or `needs_review`+`suspected_invalid`, non-empty `context.full_address`,
   and no suggestion row yet (so a re-run does not repeat calls; a failed run continues where it stopped).
3. Binding gate: type `location`/`country` and `context.columns.full_address` (as the tests' world).
4. `location` stores both `country` and `city`; `country` stores `country` only (writer's choice 8).
5. One event per recovered value (`suggestion.record`, evidence `{source, model_sha256}`); the model checksum is
   read once from `/health`, only when there is something to recover. Failure: one `suggestion.record` event on
   subject `run`, reason `recovery failed: ...`, payload `{"recovery": "failed"}`; run stays `done`. Caught:
   `httpx.HTTPError`, bad shape (`ValueError`, `KeyError`); a database error still fails the run.
6. Log line: `print("POST {url}/parse (N addresses)", file=sys.stderr)` before each call (stderr resolved at emit time).
7. `tier0_result` = `asdict(Tier0Result)` of `tier0.decide` on the recovered value with empty context.
8. Migration is `0008_recovery.sql` (0004 is taken), PK `(value_id, source, component)`, grant to `std_app`.
9. T01 open question (plan example not flagged by `suspect_invalid`) untouched, as told.

### STATE (test writer)

- Done: `tests/contract/p1_s07/` (T01-T03, X01-X06 = 15 tests, MUTATE.txt, conftest, world), pending line,
  `TESTS_FAIL.md` (run `b-s07-test-3.log`: 15 failed for the missing behaviour), guards exit 0.
- Running: nothing. `a-s07-impl-1.log`: 476 passed (p1_s07 + unit); `a-s07-impl-2.log`: p1_s06 10 passed.
- Next command: none for the test writer; implementer: `uv run pytest -q -p no:randomly
  tests/contract/p1_s07` on the server (flock `/tmp/std-heavy-2.lock`).

## Test writer

Graphs (E1): not used. I read `20-phase-1.md` P1-S05/S06/S07, `03` §3 and §6, `tier0.py`,
`heuristics.py`, the stdwork migrations, `tests/support/containers.py` (the `libpostal` fixture) and the
sibling `normalization` libpostal `server.py` (read only, for the `/parse` and `/health` shapes).
libpostal: the image `normalization-libpostal:latest` exists on the test server (config digest
673d476e6c91, fixture of 03 §3); nothing was built or pulled. The tests use the `libpostal` fixture
(marker `libpostal`), and T02 starts a second container of the same image and stops it.

### Choices

1. **The recovery is part of `std run --binding ID`.** The plan names no command for it. Tier 0 runs
   first, then recovery for the eligible values of the run.
2. **Module for the mutation gate.** The plan names no file; `MUTATE.txt` lists
   `src/standard/match/recovery.py` with test T03 (the only M test; a gate with an M test needs a
   module). If the implementer names the file differently, the lead changes that one line.
3. **T03 counts twice.** In `std`'s own output (stdout plus stderr of the run): lines matching
   `POST ... /parse` (the plan: "counted from std's request log lines"), and, independently, the
   `POST /parse` lines of the libpostal container's access log (`docker logs`), before and after.
4. **Same-address and eligibility.** Every value gets its own address (distinct), so a client that
   removes duplicate addresses still makes the plan's number of calls.
5. **T02 "recorded as failed in the event".** The plan gives no event shape. The test requires an event
   created by the run whose reason, evidence or payload text matches `recover` and
   `fail|error|unreachable|unavailable`. States are those of tier 0 alone (built by the test) and no
   suggestion row exists. "Stopped container" = a real container of the image, started and stopped, its
   old published port.
6. **"flag suspected_invalid"** is checked as the mapping `reason` (what P1-S05 `tier0.py` writes) or
   `'suspected_invalid'` in `observed_value.flags`; either.
7. **X03 tier0_result.** The test reads only `tier0_result->>'state' = 'resolved'` (and `entity_id`
   when the key exists). The plan says only "jsonb".
8. **X04 (city).** For a location binding the plan's "`country` or `city` component" is read as both
   components of the address (`canada`, `toronto`). For a `country` binding X03 checks `country` only.
9. **Source name.** The binding uses the `.env` source block of `write_env` (`SRC_PG_NAME`), as p1_s06.
10. **Reuse.** `conftest.py` puts `p1_s06` on `sys.path` (as p1_s08 does for p1_s04); `World`, the
    source database, `out` are imported from `p1_s06_world`. Planting entities is local (`plant`,
    any entity type): `World.plant_entity` is fixed to `skill`.

### What the implementer must know

- `std run --binding ID` must, after tier 0, call libpostal when the binding type is `location` or
  `country` and `context.columns` has `full_address` (value in `observed_value.context`). Eligible
  values: current mapping `unresolved`, or `needs_review` with reason `suspected_invalid`. Not:
  `resolved`, `ambiguous`, `invalid` (X06); not a binding without `full_address` or of another type
  (X05; there the run must not call libpostal at all).
- Service URL: `STD_LIBPOSTAL_URL` (`config.py::std_libpostal_url`; the tests write it to `.env`).
  `POST {url}/parse` with body `{"addresses": [...]}` (up to 500 per call) returns
  `[{"input": ..., "components": [{"label": ..., "value": ...}]}]`. Labels `country` and `city`;
  values are lower case (`canada`, `toronto`). `GET /health` gives `model_sha256`.
- New migration (next free number in `stdwork`, 0008; the plan's "0004_recovery" is taken):
  `work.recovery_suggestion(value_id, source 'libpostal', component, recovered_value, tier0_result
  jsonb, event_id)`, one row per value and component. The tests read exactly these columns.
- Tier 0 on the recovered value only fills `tier0_result` (`{"state": ..., ...}`); the value's mapping
  is never changed by it (X03).
- Each suggestion's `event_id` points to an event whose `evidence` contains the `/health.model_sha256`
  (X02).
- **One log line per HTTP call, on stdout or stderr of the process, containing `POST` and `/parse`**
  (for example httpx's `HTTP Request: POST http://.../parse "HTTP/1.1 200 OK"` at INFO, or an own
  line). Exactly one such line per call and none else (no summary line with `POST ... /parse`). Under
  mutmut `run_std` calls `main()` in process and captures `sys.stdout`/`sys.stderr` at call time: a
  `logging` handler bound to the old stderr at import would log nothing there, so write the lines
  through `print(..., file=sys.stderr)` or a handler that reads `sys.stderr` when it emits (T03 is the
  M test).
- A run with libpostal unreachable must exit 0, `work.run.status = 'done'`, write no suggestion and
  write an event (reason, evidence or payload) with the words `recovery` and `failed` (T02).

### Open questions for the lead

1. **T01 conflicts with P1-S05.** The plan's example value (6 tokens, 42 characters) is not flagged by
   `suspect_invalid` (over 120 characters or 12 tokens), so tier 0 gives `unresolved`, not
   `needs_review` + `suspected_invalid`. T01 therefore asserts the literal needs_review/flag only for
   the same text made 15 tokens long, and for the literal example asserts "not resolved, state
   needs_review or unresolved", plus the `country = canada` suggestion for both. Decide: change the
   plan's T01 value, or change the heuristic (it is locked by P0-S16/P1-S05 tests).
2. **Libpostal on the server:** present (see above); nothing to build.
3. **Module name** for the mutation gate (choice 2) and the log-line contract (last point above).
4. The event of T02 (choice 5) is a loose text match; fix a shape if the lead wants a tighter test.

## Red team (round 1)

Graphs (E1): not used — one new module + one migration + ten wiring lines, read directly
(`recovery.py`, `pipeline.py`, `0008_recovery.sql`, the locked tests).

- Done: re-ran the step suite myself at `099fcc8` (15 passed, remote #296 libpostal, pin
  `736a2541…11558` checked at `/health`); clean-clone re-run `git clone` + `uv sync --frozen`
  (15 passed); 9 probes of my own (cap 5 attacks: re-run-no-repeat, relay-killed batch 2 +
  resume, hostile addresses and label edges vs the real service, four bad service shapes +
  duplicate labels on my own socket servers, concurrent runs of one binding) — all pass after
  two probe bugs of mine were fixed (run 1 raw log kept); guards run; REDTEAM.md written.
- Result: 12 PASS, 0 FAIL, 0 LIMIT, 0 OWNER, 2 DEFERRED (mutation gate `deep`, full
  `verify.sh --cloud --step P1-S07` — commands in REDTEAM.md).
- Next: nothing for round 1; round 2 only if the lead sends fixes (none needed).
- Open questions for the lead: none new — the test-phase questions (T01 plan conflict, T02
  event text, X03 tightening note in REDTEAM.md findings 4) stay yours.
