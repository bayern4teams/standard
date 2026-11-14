# P1-S13 red team, round 1 (UNFINISHED: stopped by the usage limit)

Branch impl/phases-0-3 at 714a45f. Server clone A (bundle sync). Graphs: not used (raw files).
Probes written, NOT RUN (the S13 probe run was stopped before it started): 
`evidence/P1-S13/probes/test_rt_s13.py`. Some adapter facts below come from the P1-S14 probes
(`evidence/P1-S14/raw/probes_run1.log`), which drive the adapter through `std audit`.

Re-run (I4): `uv run --extra review pytest -q -p no:randomly --runxfail tests/contract/p1_s13
tests/contract/p1_s14` on the server: `27 passed, 155 warnings in 240.40s` (`raw/baseline_rerun.log`),
so T02 (XSS, headless Chromium) and T05 (bulk submit) pass with the 9 payloads of the plan.

**Verdict: INCOMPLETE. 1 FAIL (LOW), 1 LIMIT, passes below; the RT-SEC-03 attack (at least 20 OWASP
payloads) was NOT RUN, so XSS safety beyond T02 is not shown.**

## Findings

| ID | Sev | Reproduction | Measured | Verdict |
|---|---|---|---|---|
| S13-RT1 | LOW | S14 probe 13: an admin adds a record without metadata (`POST /api/v1/datasets/{id}/records/bulk`), a user answers it, `adapter.pull` (through `std audit pull`) | `TypeError: 'NoneType' object is not subscriptable` at `rec["metadata"]["value_id"]`; the whole pull fails, 0 verdicts written | FAIL: skip such a record |
| S13-RT2 | LOW | S14 probe 05, run 1: two `std audit draw` at once, no dataset yet | one draw exit 1 with an Argilla 500 (SQLAlchemy unique error): `_push` does get-then-create without handling the race | FAIL (LOW); the other draw won, no double rows |

## Code-read suspicions (NOT measured: the probes for them did not run)

- `_record` sends suggestion values and the `agent` name raw (not through `prepare`). A suggestion for a free-text question (`note`, `other_entity_id`) with `<img onerror=...>` would reach the UI unescaped. Probe `test_rt13_02`.
- `_push` reuses an existing dataset without comparing its settings (the implementer says so): a dataset made with `use_markdown=True` or other questions is used as is. Probe `test_rt13_04`.
- More than 20 candidates are numbered `c21`... with no label `c21`; a candidate text with a newline and `c1: ...` can fake a candidate line; candidates are cut to 2,000 characters but their full length is not noted. Probe `test_rt13_03`.
- `pull` pages by `offset`/`limit` 200 over records that share one `inserted_at` (the test writer saw an unstable UI order for one batch). Pages could repeat or skip records beyond 200. Probe `test_rt13_04` (450 records).
- D29 limit judged: the bulk view shows no suggestions, so a bulk submit means the reviewer answers the 3 required questions once for all selected records (progress.md). This is a plan question, not a bug: **OWNER** (S13-OW1: is "one answer applied to N records" an acceptable D29 bulk confirm for the audit and review work?).

## Attack table

| Attack | Verdict | Raw excerpt |
|---|---|---|
| Re-run T01-T05 and X01-X05 | PASS | `27 passed in 240.40s` (both steps) |
| Hostile text through the audit path (9 payloads incl. `<img onerror>`, `"><svg/onload>`, `javascript:`, markdown link, RTL override, `&lt;` entities, 2600 chars, SQL text; hostile entity names) read back from Argilla by REST | PASS | S14 probe `06f records-with-raw-chars 0`; `06g` value length 2000 |
| RT-SEC-03: at least 20 OWASP filter-evasion payloads in the browser | NOT RUN | next command below |
| Escape gaps: suggestions, `agent` | NOT RUN | probe 02 |
| Existing dataset with other settings | NOT RUN | probe 04 |
| Pull pagination over 200 | NOT RUN | probe 04 |
| Empty / NUL / None values, 25 candidates, newline spoof, 5000-char candidates | NOT RUN | probe 03 |
| API key in logs | PASS (partial) | S14 `10e`/`10f`: key not in the error output of a failing push; DEBUG log capture (probe 05) NOT RUN |
| T03 non-loopback port | PASS (re-run) and code read: `compose.yml` `127.0.0.1:${ARGILLA_PORT:-6900}:6900` | |
| Guard: `argilla` imported only in the adapter | PASS | `grep -rn "import argilla\|from argilla" src` : 1 hit, `review/argilla_adapter.py` |
| Concurrency of two pulls (adapter side) | see P1-S14 S14-RT1 | |

## Next command (for the next round)

Copy `evidence/P1-S13/probes/test_rt_s13.py` to
`~/std-run/standard/tests/contract/p1_s13/test_zz_rt_s13.py` on the server (pipe through
`std-server run 'cat > ...'`) and run
`flock /tmp/std-heavy.lock env PATH=$HOME/.local/bin:$PATH uv run --extra review pytest -q -p no:randomly --runxfail -s tests/contract/p1_s13/test_zz_rt_s13.py > ~/std-run/rt-p13.log 2>&1`
(about 12 minutes: 35 payloads x 2 datasets x 3 s), then delete the copy.
