# P1-S13 progress

## Test writer

Graphs: none used (the plan section, `tests/support/containers.py`, the P1-S04/P1-S08 tests and the
Argilla compose file were read directly).

### STATE

Done: `tests/contract/p1_s13/` (T01-T05, extras X01-X05), `MUTATE.txt`, `P1-S13` in
`tests/pending.txt`, `TESTS_FAIL.md`; ruff and the local guards clean. Server clone A at `dc88bcf`,
`a-s13-test-2.log`: `10 failed in 24.19s`, all for the missing module (T04: no importer). Probe
(`a-s13-probe-8.log` etc.): T01, T03, X01-X05 pass against a REST stand-in adapter on the real
stack; T02 and T05 are not proven (no Chromium on the server). Nothing is running.
Next command: none for the test writer (the guard run is the last step).

### Choices (the plan leaves them open; simplest reading, the lead may overrule)

1. **Adapter surface.** The plan names no function. The tests import inside the test body
   `standard.review.argilla_adapter.ArgillaAdapter(url=, api_key=, workspace=)` with
   `push_audit(entity_type, records) -> "std_audit_<type>"`,
   `push_review(entity_type, records, agent=None) -> "std_review_<type>"` (creates and publishes
   the dataset when missing) and `pull(dataset_name) -> list[dict]`.
   - Audit record keys: `value_id`, `batch`, `value`, `context`, `approved_entity` (text).
   - Review record keys: `value_id`, `batch`, `value`, `context`, `candidates` (list of up to 20
     texts, numbered `c1 ... c20` by the adapter), `ai_opinions` (text), optional `suggestions`
     (`{question: label}`; attached with `agent`).
   - Pull item keys: `record_id`, `value_id`, `user_id`, `username`, `status` (always
     `submitted`), `inserted_at`, `updated_at` (datetime or ISO string, naive = UTC), `values`
     (`{question: value}`, flat, e.g. `{"verdict": "correct"}`).
   - Server metadata: `value_id` and `batch` (the tests compare `str()` of both).
2. **T03 must fail first.** P0-S02 T07 already passes, so T03 first lets the adapter push to the
   stack ("the running stack") and then repeats the loopback/non-loopback check (every non-127 IPv4
   address of `hostname -I` is refused, loopback answers).
3. **T04** is an AST scan of `src/`: `argilla` imported (Import or ImportFrom) only by
   `src/standard/review/argilla_adapter.py`, and that file must exist and import it (so the test
   fails before the step and does not pass on an empty `src/standard/review`).
4. **Escaping oracle** is `html.escape(text, quote=True)` of the stdlib, compared with the field
   text as the Argilla REST API stores it (own read, D1), for `value`, `context`,
   `approved_entity` (audit) and `value`, `context`, `ai_opinions`, `candidates` (review).
   Candidates: each escaped candidate and its label `c<i>` must appear, `c1` before `c20`.
5. **Responses** are made through the REST API as a fresh annotator (`POST /api/v1/users`,
   `POST /api/v1/workspaces/{id}/users/{user_id}`, `POST /api/v1/records/{id}/responses` with that
   user's API key). Timestamps: within 60 s of the submit and within 1 s of the server's own.
6. **Truncation (X04)** is tested loosely: the stored value keeps a run of exactly 2,000 `a` and
   the text `5000` appears in the field or the metadata (the plan gives no format).
7. **Browser tests** use text and role locators for login, the `Bulk` toggle, the select-all
   checkbox and the `Submit` button, URLs `/dataset/<id>/annotation-mode?_page=<n>&_status=pending`.
   T02 opens 9 payload records of each of 2 datasets (audit, review) in both views, 3 s each;
   payload text is compared after white-space squashing with the raw payload (not the escaped one).
   T05 asserts per record: exactly one response, `user_id` = the reviewer, `submitted`, and the
   adapter's pull gives 25 items with the reviewer's name and ID.
8. **MUTATE.txt** lists no module and no test (the plan's M column holds markers, not M marks).

### Open questions for the lead

1. The adapter surface above (choice 1) is invented by the test writer; the plan must name it, or
   the implementer follows the tests.
2. **Playwright Chromium is not installed on the test server** (`~/.cache/ms-playwright` missing;
   the plan, 02 §1.1, wants `uv run playwright install chromium`, a one-time download). T02 and T05
   fail now at the missing adapter, before any browser starts; their UI selectors are therefore
   **unproven** against Argilla 2.8.0 until Chromium is installed and the implementer's adapter
   exists. Also the `argilla` extra (`review`) is not needed by the tests, only by the adapter.
3. MUTATE.txt: mark T01 M? (needs the Argilla stack in the mutation run).
4. The 2,000-character cut: where the "full length noted" goes (field text or metadata) is open.

### What the implementer must know

- Dataset names `std_audit_<type>` and `std_review_<type>` in workspace `STD_ARGILLA_WORKSPACE`;
  fields, questions, labels and `use_markdown=False` as in the plan (X01, X02 read them back).
- Required questions: `verdict`, `choice`, `match_type`, `alias_scope`; optional: `note`,
  `other_entity_id`. Labels exactly as the plan: `c1..c20`, `other_entity`, `none`, `invalid`,
  `ambiguous`, `new_entity`; match types `exact`, `value_narrower`, `value_broader`, `related`,
  `none`.
- Escape with `html.escape(text, quote=True)` after truncating to 2,000 characters or before, but
  the escaped text of a short value must equal the plain escape (T01); keep literal `&`, `<`.
- Pull via the REST API (timestamps `inserted_at`, `updated_at`), usernames from
  `GET /api/v1/users/{id}`, only `submitted` responses, one item per response (two users on one
  record give two items).
- `argilla` imported only in the adapter; add nothing else under `src/` that imports it (T04).
- The tests need no SDK in the test process; the adapter needs `argilla==2.8.0` (extra `review`):
  the server run must have it installed (`uv run --extra review`, or sync the extra).

## Implementer

Graphs: none used (the plan section, the tests and `tests/support` were read directly; no
`src/standard/review` existed).

### STATE

Done: adapter, helper, unit test. Server run `a-s13-impl-4.log`: `2 failed, 467 passed` (all T01, T03,
T04, X01-X05 and tests/unit pass). T02 and T05 fail only because headless Chromium cannot start
(see "For the lead"). Running: none. Next: the lead installs the Chromium system libraries, then
re-run `uv run --extra review pytest -q -p no:randomly --runxfail tests/contract/p1_s13`; the
`P1-S13` line stays in `tests/pending.txt` until T02/T05 pass.

### Choices

1. Adapter surface as the tests fix it (lead decision). Pure cut+escape helper in
   `review/text.py` (no `argilla` import, so it is unit-testable without the extra); the adapter
   is the only importer of `argilla`.
2. Cut first (2,000 characters), then `html.escape(quote=True)`; the full length of a cut value
   goes into the record metadata as `<field>_full_length` (lead decision). Each candidate is cut
   to 2,000 too (no note: candidates are one field; ponytail limit).
3. Push through the SDK (`rg.Dataset`, `records.log`), pull through `httpx` REST (the plan:
   the SDK `Response` has no timestamps). Records get no explicit id: pushing a value twice
   gives two records (ponytail: the caller pushes each value once per batch).
4. Existing dataset is reused (not re-created); settings are not compared.
5. Metadata (`value_id`, `batch`, `<field>_full_length`) is sent as extra metadata
   (`allow_extra_metadata=True`): Argilla rejects undeclared metadata otherwise. The UI cannot
   filter by it (ponytail note in the code). Runs 1-3 failed with 422 on this; a first edit of
   mine did not apply (run 3 tested the old file), found with a throwaway debug test on the server
   (removed again; not committed).
6. Tests need `uv run --extra review` on the server (the SDK is not in the dev group).

### For the lead

- **T02 and T05 not run: Chromium cannot launch on the test server.** Exact error (log
  `~/std-run/a-s13-impl-4.log` on the server):
  `chrome-headless-shell: error while loading shared libraries: libatk-1.0.so.0: cannot open shared object file: No such file or directory`
  (`BrowserType.launch: Target page, context or browser has been closed`, exitCode=127). System
  packages are needed (`playwright install-deps chromium`, sudo); I installed nothing. The UI
  selectors of T02/T05 therefore remain unproven.
- `uv run --extra review mypy src/standard/review` fails: `import-untyped` for `argilla` (no
  py.typed). Fix needs a mypy override in `pyproject.toml` with a C5 comment (owner approval); I
  did not add it.

## Implementer

Graphs: none used (adapter, tests and Argilla compose read directly).

### STATE (2026-11-14)

Adapter `src/standard/review/argilla_adapter.py` done; 8 of 10 contract tests pass. T02 and T05 fail
at `switch_to_bulk`: **test-vs-product conflict, not an adapter fault** (Argilla
`argilla-server:v2.8.0`, `docker/argilla/compose.yml`). Probe (outside the repo,
`~/std-run/probe_s13/test_probe.py`, logs `probe-s13-1..3.log`, runs the adapter push, logs in as a
fresh annotator, opens `/dataset/<id>/annotation-mode?_page=1&_status=pending`):
- Page is fully loaded after 3 s (body: `1 of 25`, `Pending`, fields `value`, `context`,
  `candidates`, `ai_opinions`; the 25 records are pending for the user). The first screenshot
  (`bulk-submit.png`) was the Argilla splash, taken before the page was ready.
- No visible text "Bulk" exists in the annotation view (`get_by_text("Bulk", exact=True)` = 0).
  The toggle is an icon-only button:
  `<button aria-label="Switch to Bulk Mode" data-title="Bulk view" class="switch">` (and
  `aria-label="Switch to Focus Mode" data-title="Focus view"`).
- Clicking it by `get_by_label("Switch to Bulk Mode")` gives the bulk view: 10 records per page
  (`1 - 10 of 25`), 43 checkboxes, buttons `⌫ Discard`, `ctrlS Save as draft`, `↵ Submit`.
  `get_by_role("button", name=/^submit/i)` = 0 (the name is `↵ Submit`), and no "select all N" text.
So the locked locators (`get_by_text("Bulk", exact=True)`, and probably `name=/^submit/i`) do not
fit v2.8.0; the product has a bulk view. Reported to the lead; test not edited.
Next: wait for the lead's decision on the test; then final run, guards, drop `P1-S13` from
`tests/pending.txt`.

## Test writer, 2026-11-14 (locator fix)

Graphs not used (one test file; read directly). Lead decision: locators and navigation only.
Done: `test_p1_s13_browser.py` uses the real Argilla 2.8.0 locators (`set_mode`, `page`/`status`
URL, page size 25, select all, answer the three required questions once, Submit once; T02 pushes
one record per call for a stable page order). Server clone A: `10 passed` (`s13-loc-4.log`);
mutation proof in `TESTS_FAIL.md`. Next: none for the test writer; `P1-S13` stays in
`tests/pending.txt` (not edited) until the lead removes it.
Finding for the lead (D29): the bulk view does not show suggestions, so "prefilled" records are not
submitted as they are; the reviewer answers the required questions once for all selected records.

## Red team, round 1 (stopped by the usage limit)

Graphs: not used. STATE: baseline re-run 27 passed; findings S13-RT1, RT2 and one OWNER item in
`evidence/P1-S13/REDTEAM.md`. The browser probes (35 OWASP payloads, suggestions/agent escape, settings reuse,
pagination, edge inputs) are written in `evidence/P1-S13/probes/test_rt_s13.py` but NOT RUN. Server clone A has
no copy of them. Next command: see the end of REDTEAM.md.

## Red-team fixes, round 1 (implementer)

Graphs: not used. S13-RT1 (adapter `pull` crashed on a record without metadata): regression test
`tests/regression/p1_s13/test_rt1_record_without_metadata.py`, failing first as listed in
`evidence/P1-S14/TESTS_FAIL.md` (one run for both steps). S13-RT2 (two first draws race on the dataset)
is fixed in `audit/sample.py` (one draw per type at a time); its test is in `tests/regression/p1_s14`.
STATE: `ArgillaAdapter.pull` reads `metadata` with `.get` and returns `value_id` and `batch` (None for a
record without them); a caller skips those. Verified by the final server run of both steps (see
`evidence/P1-S14/progress.md`). Next: none for the implementer.

## Red-team fixes, round 2 (implementer; S13-RT3, RT4, RT5)

Graphs: not used (raw files; one module). STATE: TEST commits efb0110, 3d46f42; the tests fail first
(`TESTS_FAIL.md`). Next: IMPL commit (adapter), then the final server run `a-lowfix-final.log`
(see `evidence/P1-S14/progress.md`, same run for both steps).
IMPL: `review/argilla_adapter.py` (suggestion values through `prepare`; `_candidates` refuses more
than 20 candidates or a line break and notes `candidates_full_length` when one was cut; `_push` builds
the records first and refuses a reused dataset whose fields, `use_markdown` or question labels differ).
Final server run (clone A at 371efb2f, log `~/std-run/a-lowfix-final.log`): `527 passed, 199 warnings in
400.99s (0:06:40)` for tests/regression/p1_s13 p1_s14, tests/contract/p1_s13 p1_s14, tests/unit (520
before, 7 new regression tests). Guards 8 of 8 (local). Not run: mutation gate, `scripts/verify.sh`
(not allowed), mypy of the adapter (argilla not installed locally). Next: none for the implementer.
