# Red team P1-S03: column-type detection and confirmation (round 1)

Head attacked: `4c7d581` (IMPL P1-S03) with later commits; probes at `89333cf`. Method: server clone B,
`tests/contract/p1_s03` and `tests/unit/test_bindings_detect.py` re-run by me; probes in
`redteam/test_rt_round1.py` (run with `pytest evidence/P1-S03/redteam/test_rt_round1.py -s`; a failing `check`
is a finding). Raw outputs: `redteam/contract-run.log`, `redteam/probe-run1.log`,
`redteam/probe-run2-pg-identifiers.log`, `redteam/probe-run3-d1.log`. Graphs: not used (two new modules,
read directly). Docs: none.

**Verdict: FAIL.** 1 medium and 4 low findings, 2 OWNER questions, 1 DEFERRED (local).

| # | Attack | Result | Evidence |
|---|---|---|---|
| 0 | Re-run `tests/contract/p1_s03` + `tests/unit/test_bindings_detect.py` | PASS | `1 failed, 43 passed in 87.89s`; the one failure is row 14. No skip/xfail; assertions match the plan (T01 ±0.02 against the test's own SQL, T04 asserts `actor_type='human'`, T03 asserts the message). |
| 1 | RT-SQLI-03 control: `;` written literally in a context file | PASS | `exit 1 marker 0 error: the context contains a ';'` |
| 2 | RT-SQLI-03 variant: `;` as the JSON escape `;` (check reads the file text, SQL is built from the decoded value) | FAIL (medium) | `RT[1b] escaped exit 0 marker rows in the SOURCE db: 2`; `RT[1c] stored context {"join": "GROUP BY s.\"skills\"; COMMIT; INSERT INTO public.marker VALUES (1); SELECT 1 ..."}`. `set-context` is documented read-only (`LIMIT 0`, `SET TRANSACTION READ ONLY`); the injected `COMMIT` ends that transaction and the next statement writes to the input database. The context with `;` is also stored. Impact depends on the input user's rights (the test uses an admin; write modes W/D need write rights). Reproducer: `test_rt1_semicolon_json_escape`. Fix direction: refuse `;` in the decoded values (walk the object), not in the raw text. |
| 3 | `--` comment in the join (`GROUP BY s."skills" -- `) | FAIL (low) | `RT[1d] exit 0 stored {"join": "GROUP BY s.\"skills\" -- "}`. The comment hides `LIMIT 0` in the check and, at run time, the `WHERE ... IS NOT NULL` of the stream query. Reproducer: `test_rt1_comment_in_context`. |
| 4 | RT-SQLI-01 PostgreSQL: table `t"; DROP TABLE x; --`, columns `a"b`, `c$$d`, `{c}{t}{n}`, 63-byte name, backslash, newline; values `%s`, `{}`, `$$`, `x; DROP TABLE y` | PASS | `RT[2b] bindings 8 expected 8`, names byte-exact, no table `x` created. A column with `%` is refused by `std profile run` with a clean message (`IdentifierError: percent sign (%) ... rename the column`, `probe-run1.log`; P0-S03 behaviour, not this step). |
| 5 | Same names in `std bindings list` (column name holding a newline and a fake row) | FAIL (low) | `RT[2c] forged row lines: ['99\tfake\tpublic.t.c\tskill\tatomic\tconfirmed\t...']`. A source column name forges a line of the owner's list (the owner picks IDs from it; `confirm` then shows no column name). Same for the `no type found:` lines. Reproducer: `test_rt2_hostile_identifiers_pg`. |
| 6 | RT-SQLI-01 ClickHouse: table ``t`; DROP TABLE x; --``, columns ``a`b``, `{c}{t}`, `p%s%(x)s`, backslash | PASS | `RT[2e] bindings 5 expected 5`, exit 0. |
| 7 | Type-confused context: `[]`, empty file, `{"join":5}`, `{"join":null}`, `{"columns":[]}`, `{"columns":"x"}`, `{"columns":{"domain":5}}`, `{"columns":{"domain":null}}`, `{"ch_context_dicts":"x"}`, NUL, 3000 `[` | FAIL (low) | Five cases end in a Python traceback (`TypeError: SQL values must be strings, got 5`, `AttributeError: 'list' object has no attribute 'items'`); nothing stored, exit 1, but J11 (error says how to fix) is not met. The other six give clean one-line errors. Reproducer: `test_rt3_type_confused_context`. |
| 8 | Re-suggest after confirm and reject; `std run --binding` on rejected, suggested, 999999, -1, 0 | PASS | `second suggest: 1 suggested, 2 already decided`; decided rows byte-equal; one new `binding.suggest` event per undecided column; own SQL: kinds `(binding.confirm, human) (binding.reject, human) (binding.suggest, system)`; every run exits 1 with "binding not confirmed" or "no binding N", no traceback. |
| 9 | Model vote, hostile answers (stub endpoint on 127.0.0.1): out of enum, confidence 7, `"0.5"`, list type, missing key, HTTP 500, non-JSON, truncated JSON | PASS | each: exit 0, `suggested none`, vote records `error` plus the prompt SHA (equal to my own SHA-256 of the file). |
| 10 | Model vote, `"confidence": true` | FAIL (low) | `RT[5] conf_bool exit 0 suggested skill vote {"confidence": true, ...}`: `0 <= True <= 1` passes the range check; the schema says number. |
| 11 | Hostile sample values in the prompt (`{types}`, `{{x}}`, `<script>`, quotes) | PASS | `has raw <script>: False has escaped: True has literal {types}: True`; request has `temperature 0`, `seed 0`, `json_schema`. |
| 12 | Two concurrent `suggest` runs plus an owner `confirm` | PASS (race not forced) | `suggest exits [0, 0] confirm exit 0`; `bindings per column [('notes',1),('skills',1),('title',1)]`; confirmed row keeps `status confirmed type skill`. The `WHERE status = 'suggested'` of the upsert is what protects it; I could not force the window. |
| 13 | D1, own SQL: `sample_size` and row key | PASS | k1 has 1,500 distinct values: `sample_size 1000` (own `count(DISTINCT)` 1500, cap 1000); `20` for a column with 10 blank values of 30 (blanks dropped); PK `(b,a)` returned in index order `['b','a']`; unique index on a nullable column `None`; unique NOT NULL index `['u']`; partial unique index `None`. |
| 14 | T06 GPU half (`test_P1_S03_T06_model_vote_is_recorded_with_model_and_prompt_hash`) and the OpenAI-style `json_schema` request against the real model | DEFERRED (local) | On the server the owner `.env` model endpoint is unreachable (`ConnectError: Connection refused`). Local: `uv run pytest -q -p no:randomly --runxfail tests/contract/p1_s03/test_p1_s03_model.py` on the GPU machine. |
| 15 | OWNER: `std bindings confirm` on a `rejected` binding | OWNER | `RT[4f] confirm of a rejected binding: exit 0 status confirmed`. The plan does not say whether a decision can be reversed. Decision needed: allow (with the event as the audit trail) or refuse with "re-suggest first". |
| 16 | OWNER: row key from a deferrable unique constraint | OWNER | `k5 (deferrable unique): ['u']`. The plan says "first unique index whose columns are all NOT NULL"; a deferrable one is accepted. Decision needed: keep, or skip deferrable ones (they allow duplicates inside a transaction, which matters for in-place correction). |
| 17 | RT-ALL-04 / RT-ALL-06: diff `02fa383~3..4c7d581` for stubs, silent `except`, hooks, build or config changes | PASS | no change to `pyproject.toml`, `uv.lock`, hooks, scripts or CI; the two `except Exception` carry a `ponytail:` reason; the `pass` is the stream drain. |

Counts: 10 pass, 5 fail (1 medium: row 2; 4 low: rows 3, 5, 7, 10), 0 limit, 2 owner, 1 deferred.

Not checked: `verify.sh` and the mutation gate (the brief asked for the contract and unit run only); concurrency with
a forced timing window; ClickHouse `ch_context_dicts` attacks (no `;` or injection route found by reading; `attr`,
`name`, `source_key` are stored unvalidated and validated by the writer in `writeback/ddl.py`).
Progress: all six attacks and the D1 check are done; no earlier section of `progress.md` was edited.

---

## Round 2

**Result: 7 PASS, 3 FAIL, 2 LIMIT, 2 OWNER, 0 DEFERRED.**

Head attacked: `87ee107` (the round-1 fix `79c3fec` + `_check_texts` is the target; no other
P1-S03 change since `1b9d746`). Method: the round-1 reproducers re-run byte-level from
`redteam/test_rt_round1.py` (`probe-run4-round1-repro.log`: `2 failed, 5 passed, 2 deselected in
26.51s` — the two deselected were the round-1 PASSes RT-CH and the race), the five new probes in
`redteam/test_rt_round2.py` (`probe-run5-round2.log`: `4 passed in 11.83s`), the contract and unit
re-run myself (`contract-run-round2.log`, `model-run-round2.log`). The fix diff (`79c3fec`,
21+/5- in `confirm.py`) read directly; graphs not used. Docs: none.

| # | Round-1 item / new attack | Result | Evidence |
|---|---|---|---|
| 0 | Re-run `tests/contract/p1_s03` + `tests/unit/test_bindings_detect.py` (`--runxfail`, `--cloud` env, warm refdb) | LIMIT (low) | `48 passed, 2 errors in 57.91s`; the two errors are the fixture's own refusal: `refdb_loaded: free disk 7.9 GB is below the needed 8.0 GB (3x the release folder, 03 §3, G2)` — T01/T02 are disk-bound on this machine, not code. All 6 pinned fix-tests of `test_p1_s03_redteam1.py` are in the 48. |
| 1 | Repro row 2 (medium, the `;` fix): `test_rt1_semicolon_json_escape` byte-level | PASS — fixed | round 2: `RT[1b] escaped exit 1 marker rows in the SOURCE db: 0`, `RT[1c] stored context {}` with one line `error: "join" contains a ';'. Fix: remove it; ...`; round 1 was `exit 0`, 2 marker rows, stored payload. Literal control `RT[1a]` still refused. |
| 2 | Repro row 7 (type-confused context): `test_rt3_type_confused_context` | PASS — fixed | all 11 cases now exit 1 with a clean one-line error (`"join" must be text`, `"columns" must be an object of text expressions`, `"domain" must be text`), nothing stored; the five round-1 tracebacks are gone. |
| 3 | Repro row 3 (`--` comment in the join) | FAIL (low) — not fixed | `test_rt1_comment_in_context` still fails: `RT[1d] exit 0` and the context `{"join": "GROUP BY s.\"skills\" -- "}` is stored (the comment hides `LIMIT 0` and the runtime `WHERE ... IS NOT NULL`). The fix touched only the `;` scan. |
| 4 | Repro row 5 (newline in a column name forges a `std bindings list` row) | FAIL (low) — not fixed | `RT[2c] list lines 10 forged row lines: ['99\tfake\tpublic.t.c\tskill\tatomic\tconfirmed\tskill\tatomic\tsuggested']` — unchanged; `list_bindings` (confirm.py:85) still prints the raw name. |
| 5 | Repro row 10 (`"confidence": true` accepted as a vote) | FAIL (low) — not fixed | `RT[5] conf_bool exit 0 suggested skill vote {"confidence": true, ...}` — the range check is still `0 <= True <= 1` (`detect.py`). |
| 6 | OWNER row 15 (confirm of a rejected binding) — re-record | OWNER — still open | `RT[4f] confirm of a rejected binding: exit 0 status confirmed`; no code or decision change since round 1. |
| 7 | OWNER row 16 (deferrable unique as row key) — re-record | OWNER — still open | `RT[d1] k5 (deferrable unique): ['u']`; still accepted. |
| 8 | Row 14 was DEFERRED (GPU half of T06, the `json_schema` request, prompt hash) | PASS — resolved | the owner endpoint `STD_LLM_URL=http://10.10.9.45:8000/v1` answers now: `test_p1_s03_model.py: 2 passed in 9.64s` (`--runxfail`, `model-run-round2.log`); the suggestion uses the real vote and the prompt SHA equals my own SHA-256 of the file (asserted in the test, which passed). |
| 9 | New N1, attack on the fix: a `columns` key named `ch_context_dicts` shadows the dicts entry inside `_check_texts`'s own `texts` map (`{**{"ch_context_dicts": dicts}, **columns}`), skipping the type check and the `;` scan of the real dicts | PASS (with note) | `RT2[1a] shadowed ; exit 1 clean error: the context was refused by the database: binding 1: unknown context key ch_context_dicts. Fix: use only country, domain, lei, ...`; nothing stored, no event, marker 0 (`RT2[1b] stored {} marker 0 events 0`); wrong-type shadows too: `RT2[2] shadow value int/dict: exit 1 clean`. Note: `_check_texts` itself lets this shape through (the refusal comes from the stream layer's `CONTEXT_KEYS` whitelist, defense-in-depth, not from the new guard); the message says "refused by the database" before the database is asked. Not a finding: no state can reach a dangerous point. |
| 10 | New N2: a legacy context holding a `;` (pre-fix row; simulated by a direct `UPDATE work.source_binding SET context`) must be refused by `confirm`'s re-validation | PASS | `RT2[3b] confirm of a stored ; context: exit 1 status suggested clean error: "join" contains a ';'`; no write to the source, no `binding.confirm` event. |
| 11 | New N3, guard scope: a no-`;` comma join `, public.marker m` (exactly 1 row in marker) plus expression `m.n` — a table the binding never named | LIMIT | `RT2[4] comma-join context: exit 0 stored {"join": ", public.marker m", "columns": {"domain": "m.n"}}`, `RT2[4x] accepted`. The plan's checks hold literally (`count(*)` joined = table; `LIMIT 0` runs read-only and wrote nothing: marker still 1 row); the 1-row check enforces cardinality, not which table the owner's join may name. The context is owner-written SQL by design (D11), so this is a guard-limit note for "Known guard limits", not a FAIL. |
| 12 | New N4 control on the fix (over-refusal): full-width `；` (U+FF1B) in an expression and a `\u0077` escape must still store byte-exact | PASS | `RT2[5] exit 0 stored equal: True` — the decoded-value check does not refuse non-ASCII look-alikes or legit escapes. |
| 13 | RT-ALL-04/06 on the fix diff `79c3fec` (confirm.py only) | PASS | no stub, no silent `except`, no `pyproject`/hooks/CI/config touch; the removed raw-text `;` check is replaced, the new `_check_texts` raises only `BindingError`. |

Method note: the same repro/probe/contract files as round 1 (`redteam/test_rt_round1.py`,
`redteam/test_rt_round2.py`); raw outputs committed next to them. Disk 31 GB free on `/` before
and after every run (the 7.9 GB figure is the fixture's own check on its data path).
