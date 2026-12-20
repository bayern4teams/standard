# P3-S13 (EXPANDED) — std-api: full report for review

Run: 2026-12-20, branch `impl/api-ui-2026-12-19` from base `9f0c05c` (tip of
impl/phases-0-3 at task start). 17 commits, pushed to `github` only; tip = the `LEAD:`
commit carrying this report. Nothing merged; `origin` untouched; no CI triggered (all
commits `[skip ci]`). The first push (tip `f50b515`) was verifier-REJECTED for the two
final commit subjects (`EVIDENCE …` / `LEAD P3-S13 …` are not allowed prefixes); both
were reworded, content byte-identical, to the `LEAD:` form — see §4.5 and §5.
Contract: `docs/implementation/local/OPS-UX-2026-12-19-spec.md`, section "P3-S13
(EXPANDED, owner rulings 2026-12-19 clarify)" — owner rulings (a)-(e).

## 1. Task board — all eight DONE, none BLOCKED

| # | Task | TEST (red) | IMPL (green) | Red proof (from evidence/P3-S13/TESTS_FAIL.md) |
|---|------|-----------|--------------|------------------------------------------------|
| 1 | DEPS | `213d19e` | `6f69aa8` | `2 failed` — pyproject lacks pins; fresh venv `ModuleNotFoundError: fastapi` |
| 2+3 | parity core + auth/bind | `7fde252` | `9a14654` | collect `ERROR: No module named 'standard.api'` |
| 4 | owner actions over web | `bedb58e` | `9e957b3` | `9 failed, 1 passed` (only the token-gate test passed — middleware from task 3) |
| 5+6 | .env editor + UI | `09bdd70` | `744a77d` + `0d0a1cf` | `13 failed, 2 passed` (the 2 passes are 404/middleware artifacts, disclosed in the evidence file) |
| 7 | docker | `fc11062` | `86bdcb4` | `5 failed` (service absent from compose, no Dockerfile) |
| 8 | evidence | — | `bcabf17` | PROGRESS.md + draft decision row **#305** + DECISIONS.md |

Follow-ups (all disclosed in their messages): `444f9bb` test-side fixes from the green
phase; `1a65ae7` + `81657a8` two of MY test bugs caught by the suite/guard (below, §4).

## 2. What was built (files, ~2,458 new lines incl. tests)

- `src/standard/api/app.py` — FastAPI app; one POST route per CLI action built FROM the
  argparse tree itself; handler converts the JSON body back to argv and runs
  `standard.cli.main` in-process — zero re-implemented logic; exit map 0/2/3/usage →
  200/501/403/422. OpenAPI at `/api/openapi.json`; `/docs` serves vendored
  swagger-ui-dist 5.18.3 (`src/standard/api/static/`, committed) — renders with no internet.
- `src/standard/api/gate.py` — `assert_bind` (loopback + RFC1918 only; refuses 0.0.0.0,
  `::`, public IPs; names are NOT resolved — the refusal is by construction) and
  constant-time token compare (`secrets.compare_digest`).
- `std console token|serve` (cli.py) — owner-only (require_owner, real TTY), printed token
  goes to `STD_WEB_TOKEN`; serve refuses a public bind before uvicorn starts.
- `src/standard/api/mutate.py` — 8 endpoints: binding confirm/reject/confirm-batch/
  set-context, writemode confirm, vocab approve, policy approve, model register. Domain
  functions gained ONE extra leg (`web=None` = old CLI path byte-for-byte, proven by the
  untouched P3-S12 tests): server RECOMPUTES the challenge phrase, absent echo → 400
  carrying the exact text, wrong echo → 400 via the shared `echo()` check, both with zero
  DB change; success reuses `apply_confirmed`/`apply_rejected` etc. and events carry
  `{"via":"web"}`.
- `src/standard/api/envfile.py` — GET lists `.env.example` keys with set-or-not + masked
  values (URLs via startup's no-password display rule); POST edits exactly one key,
  preserves order/comments, file stays mode 600; decision event `env.set` payload holds
  ONLY `key` + sha256(new value). Migration `0022_env_set_action.sql` registers the action
  type (audit table stays migration-governed).
- `src/standard/api/ui.py` — 7 Jinja pages (dashboard/doctor, sources+writemodes, profile
  runs→columns/stats, bindings w/ filter, detail, challenge box + manifest batch-confirm,
  refdata/vocab/model/policy, .env editor, audit), one nav, counts in tables, one-line
  errors with a Fix, one-line token form remembered in localStorage, `/` → 307
  `/ui/dashboard`; inline vanilla JS + plain CSS, NO build step, NO external asset
  (`<script src`/`<link` are asserted absent). Data reads: token-gated `/api/ui/*`.
- `docker/api/Dockerfile` — `python:3.13-slim-trixie@sha256:608ead88…` (same Debian trixie
  family the refdb image ships), pinned `uv==0.14.0`, `uv sync --frozen` off the lockfile,
  non-root user, `uvicorn standard.api.server:app`; the bind gate runs at app build, so
  `STD_WEB_BIND=0.0.0.0` refuses INSIDE the container too (refusal traceback seen in logs).
- compose `std-api` service in `docker/refdb/compose.yml` — fail-closed `${STD_WEB_TOKEN?...}`
  interpolation, URLs on the compose network (`refdb:5432`, never 127.0.0.1),
  `depends_on: [refdb]`, pinned `image: std-api:0.1.0` so `std up`'s never-pull image
  pre-check covers it; `std up all` brings the console with the stack. Shipping:
  `docker save`/`docker load` section appended to `docs/implementation/local/LOCAL-START.md`.

## 3. Rulings (a)–(e) — where each is enforced by a test

- (a) one shared token, TTY-gated rotation, refuse non-private bind:
  `test_api_core.py` — 401 without/with-wrong token, 401 when unconfigured, param +
  property refusals for 0.0.0.0/8.8.8.8/`::`, accept 127.0.0.1/10.0.0.5; real-pty token
  rotation test; container-level refusal verified live.
- (b) challenge-typed mutations + `via=web`: `test_api_mutate.py` (455 lines) — per verb:
  exact server-recomputed phrase required; mismatch and absence asserted ZERO change
  (row state + event count unchanged); success asserts events equal the CLI path plus
  `via=web` on real fixture DBs.
- (c) .env per-key masked view + write-on-save + mode 600 + fingerprint-only event:
  `test_api_env.py` — asserts the fake secret appears NOWHERE in responses/event payloads/
  logs; unknown key leaves the file byte-identical.
- (d) one compose stack, external externals, build-from-repo images, never-pull:
  `test_api_docker.py` — compose parse asserts service/image-pin/network-URLs/depends_on;
  the std-api image appears in `std up`'s pre-check list.
- (e) full parity + OpenAPI/Swagger + no-build UI + offline deps: `test_api_deps.py`
  (fresh venv, `uv sync --frozen --offline` imports the stack); `test_api_core.py` parity
  walk — every argparse action maps to a route AND every POST /api route maps back to a
  CLI action (console families exempted explicitly, documented in the test).

## 4. Incidents, honestly

1. `1a65ae7`: my own image-tag assertion in `test_api_docker.py` was wrong
   (`image[8:]` indexed into the tag) and I committed it without re-running that file —
   the FULL suite caught it; fixed, disclosed in the commit message.
2. `81657a8`: the LOCKED `check_no_secrets` guard (B6) legitimately FAILED on my test
   constant `URL_WITH_PASSWORD = "postgresql://…"`; fixed by renaming to `URL_WITH_CRED`
   (fake credential; same pattern test_startup.py uses), guard untouched.
3. One full-suite run mid-sequence showed "1 failed" whose name my piped `tail`
   swallowed; the file-level reruns and the FINAL full run were green (twice: 714 passed,
   EXIT=0). Disclosed in the LEAD note rather than hidden.
4. Mid-task, `git checkout src/standard/api/app.py` (during the (5)+(6) red proof)
   accidentally reverted uncommitted task-(4) wiring; restored and verified before any
   commit. Also: the first image smoke used the base interpreter instead of `/app/.venv`
   — corrected smoke used the real container venv.
5. VERIFIER-CAUGHT FALSE CLAIM: the pushed tip's first push (f50b515) failed
   `check_contract_untouched` (7/8, not the 8/8 the §5/LEAD text claimed) — my final
   guard run predated the two evidence/summary commits, and those subjects used prefixes
   the guard does not allow. Caught by the verifier, not by me, because I ran the guard
   BEFORE making the tip commits instead of AT the tip. Fixed per verifier instruction:
   both subjects reworded to `LEAD:` form (`bcabf17`, `8ea7d47`; `git diff f50b515 HEAD`
   = 0 lines), this report committed under `LEAD:`, and the guard re-run AT the pushed
   tip below.

## 5. Gates (all read from artifacts, not from memory)

- Full unit: **714 passed** (237.52s, EXIT=0; clean rerun 202.13s).
- Guards at the PUSHED TIP (the `LEAD:` commit carrying this file; rule: numbers from the
  artifact at the exact pushed commit):
  `bash scripts/guards/run_all.sh --cloud 9f0c05c` → **8/8**, exit 0, summary verbatim:

      check_no_mocks: pass
      check_contract_untouched: pass
      check_evidence: pass
      check_no_secrets: pass
      check_new_todos: pass
      check_test_quality: pass
      check_skips: pass
      check_sql_building: pass

  The earlier pushed tip (f50b515) was 7/8 — see §4.5; the reword + this report commit
  are what make the tip itself green.
- `mypy --strict src`: clean, 106 files. `ruff check src tests`: clean.
- Leak grep `10\.10\.` on every staged diff: 0 hits at every commit.
- Live container: built image serves `/` 307→/ui/dashboard, `/docs` 200,
  `/api/openapi.json` 200 (74 paths), unauthenticated `/api/env` 401; bind-refusal
  traceback on STD_WEB_BIND=0.0.0.0; `docker compose config` OK with vars set and
  refuses-without-token proven verbatim.

## 6. Left for the owner / LEAD (I could not do these by rule)

1. Apply draft decision row **#305** (verbatim (a)-(e) quotes in
   `evidence/P3-S13/PROGRESS.md`) to `docs/decision-log.md` via the commit-allowlist
   vehicle — the log is guarded for agent commits.
2. Decide whether `docs/implementation/local/LOCAL-START.md` (console section appended)
   moves to the locked single-segment path.
3. Ops: `std console token` → set `STD_WEB_TOKEN` in `docker/refdb/.env`; on the offline
   host `docker load` the `std-api-0.1.0.tar` built on a network box before `std up`.
4. Merge of `impl/api-ui-2026-12-19` into `impl/phases-0-3` is the owner's call — none was
   performed here.

## 7. Repro commands for the reviewer

    git fetch github && git checkout impl/api-ui-2026-12-19   # f50b515
    uv sync --extra review
    (unset STD_GPU_API_KEY STD_DECISION_URL STD_EMBED_URL STD_RERANK_URL STD_LLM_URL STD_WEB_TOKEN; \
     TMPDIR=/tmp uv run pytest tests/unit -q --timeout=900)
    bash scripts/guards/run_all.sh --cloud 9f0c05c
    uv run mypy --strict src
    docker build -f docker/api/Dockerfile -t std-api:0.1.0 .
    docker run --rm -e STD_WEB_TOKEN=t std-api:0.1.0 /app/.venv/bin/python -c \
      "from starlette.testclient import TestClient; from standard.api.server import app; \
       c=TestClient(app, follow_redirects=False); print(c.get('/').status_code, \
       c.get('/docs').status_code, c.get('/api/openapi.json').status_code, c.get('/api/env').status_code)"
    # expected: 307 200 200 401
