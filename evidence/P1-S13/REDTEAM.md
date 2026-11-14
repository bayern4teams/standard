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

---

# Round 1 (finished) and Round 2 (re-check of 4b03863 and the S13-RT2 fix)

Branch impl/phases-0-3 at c788664 (server clone A at ee9905f, which holds 4b03863). Graphs: not used
(raw files; one module). The text above is the unfinished round 1 as it was; the previous text is also
kept in `redteam/rounds.md`. Probes (run by hand on the server as untracked `test_zz_*.py` copies under
`flock`, removed afterwards): `redteam/probes/test_rt_s13.py` (round 1, ran now),
`test_rt2_s13.py` (round 2: concurrent first push, pull metadata variants),
`test_rt3_s13_render.py`, `test_rt4_s13_edge.py`, `test_rt5_s13_owasp.py` (follow-ups, see "Probe
errors"). Raw output: `redteam/raw/probe_r1_finish.log`, `probes_round2.log`,
`probe_owasp_both_views.log`. Facts below were read back with my own REST calls (`Rest`) and
Chromium page reads, not from the adapter's return values.

Re-run (I4): see "Final run" at the end.

**Verdict: FAIL, three new LOW findings (S13-RT3, S13-RT4, S13-RT5); round-2 re-checks S13-RT1 PASS,
S13-RT2 PASS for the audit path (the adapter itself still races, LIMIT). RT-SEC-03 PASS.**

## Probe errors of mine (so that nobody reads noise as a result)

- Round-1 probe 01d ("payload text not visible as literal text" for almost every record) is **noise**: the
  UI order of pending records is not the push order, so page i is not payload i. Redone in
  `test_rt5_s13_owasp.py` (collects the payload numbers that show up on every page).
- Round-1 probe 02 used hostile `agent` names, which Argilla refuses (HTTP 422, `string_pattern_mismatch` on
  `agent`), so the suggestion values never reached the UI; probe 03 sent `ai_opinions` to audit pushes
  (KeyError, my error). Both redone in `test_rt4_s13_edge.py` with valid records.
- Round-1 probe 02 failed as a test after its pushes (my probe code); its printed lines are valid.

## Findings (new, all LOW)

| ID | Sev | Reproduction | Measured | Verdict |
|---|---|---|---|---|
| S13-RT3 | LOW | `push_review` with `suggestions={"note": '<img src=x onerror="window.__xss=1">', "other_entity_id": ...}`, agent `claude-opus`; open in the UI (probe `test_rt13d_suggestions_in_ui`) | REST: the values are stored raw (`<img src=x onerror=...>`, `</textarea><img ...>`, `<svg/onload=...>`). The plan says "Every text sent goes through `html.escape`". Page: text shown literally, 0 `img[src=x]`, 0 `[onerror]`, `typeof window.__xss` undefined on 4 of 4 pages. A hostile `agent` name is refused by Argilla (HTTP 422), so no push (and no escape) is needed there, but a valid model name with a space may fail the same way (not tested) | FAIL (LOW): plan rule not met for suggestions; harmless in Argilla 2.8.0 as measured. Escape suggestion values in `_record`, or state the exception in the plan |
| S13-RT4 | LOW | A dataset `std_audit_<t>` with `use_markdown=True` fields exists; `push_audit` with `[click](javascript:...) **strong** <b>x</b>` (probe `test_rt13d_reused_markdown_dataset_and_reprs`, round-1 04c/04d) | `_push` reuses the dataset unchecked: stored escaped text `[click](javascript:window.__xss=1) ... **strong**`; page: Markdown rendered (3 bold elements for `**strong**`), 0 live `javascript:` links, 0 `img[src=x]`, `__xss` undefined after clicking. So no script runs, but "all TextFields have `use_markdown=False`" is not true for a reused dataset (remote Markdown images would load). A dataset with other questions: push fails `KeyError: 'context'` with no hint (J11) | FAIL (LOW): compare the settings on reuse and stop with a fix text. The implementer's progress.md names the reuse; the code has no `ponytail:` comment for it |
| S13-RT5 | LOW | Edge inputs through `push_review`/`push_audit` (round-1 03 and `test_rt13d_edges`) | (a) 25 candidates: field holds `c1`..`c25`, but `REVIEW_CHOICES` has only `c1`..`c20`, so c21..c25 cannot be chosen (`03f 25`, `03f2 True`); (b) candidate `"Beta\nc1: Gamma (spoofed)"` gives the field `'c1: Alpha\nc2: Beta\nc1: Gamma (spoofed)'`: a candidate can fake a numbered line; (c) 20 candidates of 5000 `<`: each cut to 2000 characters, then escaped (8000 each), field 160,110 characters; (d) `value=None`: `TypeError: object of type 'NoneType' has no len()`; lone surrogate: `UnicodeEncodeError` (not reachable from the CLI: DB text) | FAIL (LOW): the adapter does not enforce its own limits (20 candidates, no newline in a candidate, a size per field). PASS parts: empty value pushed; NUL char stored; `&` x 2001 -> 10000 chars = 2000 x `&amp;`, `value_full_length 2001`, no half entity; emoji x 2001 pushed; a multi-record push with one bad record pushes 0 records (`03j2 0`); empty list raises `ValueError: No records provided to ingest.` after creating the dataset (`03k2 True`, cosmetic); `value_id` `1'; DROP` stored as metadata text only |

## Attack table (round 1 NOT RUN, now run; round 2)

| Attack | Verdict | Raw excerpt |
|---|---|---|
| RT-SEC-03: 35 OWASP filter-evasion payloads (script, img/svg/body/iframe/input/link/style/meta/details/math/video/object, entity and tab-split `javascript:`, template `{{ }}` and `${ }`, base64 data link, nested `<scr<script>ipt>`, mXSS, comment and `</textarea>` breakouts, RTL override, plaintext/xmp) in value, context and approved_entity (audit) and value, context, candidates, ai_opinions (review), opened in the annotation view and the bulk view as a logged-in reviewer, 3 s wait | PASS | `RT13e 02-dialogs []`, `03-xss-ran []`; annotation view: 34 of 35 payloads seen as literal text in both datasets, the only one missing is number 25, a base64 data link whose text holds no `__xss=` (`04-literal-payloads-seen ... annotation ... missing [25]`, once `pages-without-payload 1`); render probe: `injected: [0, 0, 0, 'undefined']` on 10 of 10 pages. Bulk view: no dialog, no execution, but my probe saw only 9 and 10 distinct payloads there (Argilla's bulk page size; every page rendered payload text, `pages-without-payload 0`). **Bulk coverage of this probe is partial (LIMIT of the probe); T02 (9 payloads, bulk) passes in the final run** |
| Suggestion values / `agent` | FAIL (LOW) S13-RT3 | see above; `RT13 02a-push-error ... string_pattern_mismatch ... agent` |
| Existing dataset with other settings | FAIL (LOW) S13-RT4 | `RT13 04c-reused-fields-use_markdown {'value': True, ...}`, `RT13d 04e-live-links-and-tags [[], 3, 0]`, `04f-xss-after-click undefined`, `RT13 04d-mismatch-push error KeyError: 'context'` |
| Pull pagination beyond 200 | PASS | `RT13 04a-pull-450 (450, 450, 450, '0.1s')`: 450 responses, 450 distinct record IDs, 450 distinct value IDs (records have 450 distinct `inserted_at`, so no tie) |
| Edge inputs (empty, NUL, None, surrogate, 25 candidates, newline spoof, 5000-char candidates) | FAIL (LOW) S13-RT5 | see above |
| API key in DEBUG logs (392 log records over a push and a pull) | PASS | `RT13 05b-key-in-log False` |
| API key in `repr` | LIMIT | `RT13d 05e-repr-http-headers-has-key True`, `05f-repr-client-has-key True` (`repr(adapter)` is clean, `05d`). httpx does not mask `X-Argilla-Api-Key`, and the SDK client keeps the key. Reached only by a deliberate `repr(ad.http.headers)`; nothing in the diff prints them (the audit path prints only the exception, S14 `10e`) |
| S13-RT1 re-check: record without metadata (no key, `{}`, `null`, only `batch`, only `value_id` as int, list/dict values) answered | PASS | `RT13b 02b-pulled 7`; `02c-keys`: `('1','1')`, `(7, None)`, `(None, '5')`, 3 x `(None, None)`, `(['a'], {'x': 1})`: no crash, the caller gets `None` or the raw value; only `submitted` (`02d-statuses ['submitted']`): a `draft` response of a second user is not pulled |
| S13-RT1 through `std audit pull` | PASS | S14 round-2 `13c-pull-with-stray (0, 'skill: 3 new verdicts, 2 responses of foreign records skipped')` |
| S13-RT2 re-check through `std audit draw` (two draws at once, no dataset yet) | PASS | S14 `05a-draw-0 (0 ...)`, `05a-draw-1 (1, 'another ... is running ...')`, `05b (2, 2)`: dataset created once, 2 items = 2 records; three draws at once with a dataset: `29b (3, 3, 2, 3)` |
| S13-RT2 re-check at the adapter: two threads, `push_audit` / `push_review` on a type with no dataset (4 rounds each, `test_rt13b_01`) | LIMIT | `RT13b 01-audit-round0 ["KeyError: 'value'", 'ok']`, rounds 1 to 3 `InternalServerError ... GenericServerError`, review rounds 0 to 3 the same: **one of the two pushes failed in 8 of 8 rounds**. The adapter's `_push` is unchanged; only the audit CLI is serialised (S14 advisory lock), by the lead's decision. `push_review` has no caller in `src/` yet: whichever step first calls it must serialise or retry |
| Direct SQL claims (D1) | PASS | S14 probes read `work.audit_item`, `work.decision_event`, `work.match_policy_version` as `std_admin` in every run; the Argilla side was read with REST (`Rest.records`), not through the adapter |
| Tests of the fix (`tests/regression/p1_s13/test_rt1_record_without_metadata.py`) | PASS | asserts 2 responses, the own one with `value_id 7001`/`batch 1`, exactly one with `value_id None`; no skip, no `xfail`, expected values come from the test's own input; the only "skip" text in the file is `# fmt: skip` |
| OWNER S13-OW1 (bulk submit means one answer for N records) | OWNER (carried) | not re-tested |
| DEFERRED (local) | none | no GPU or libpostal part in this step |
| `scripts/verify.sh`, `mutation_gate.py` | not run | not allowed in this round (lead's rule) |

## Final run (I4)

Re-run by me, once, on the server (clone A at ee9905f): `flock /tmp/std-heavy.lock env PATH=$HOME/.local/bin:$PATH uv run --extra review pytest -q -p no:randomly --runxfail --ignore-glob="*test_zz_*" tests/regression/p1_s13 tests/regression/p1_s14 tests/contract/p1_s13 tests/contract/p1_s14`. Last line: `33 passed, 167 warnings in 319.32s (0:05:19)` (6 regression + 10 S13 + 17 S14 contract tests; my probe copies were excluded and are removed). Log kept on the server, not in the repository.
