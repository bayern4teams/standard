# P3-S13 PROGRESS — std-api (expanded task, owner rulings 2026-12-19 (a)-(e))

Branch `impl/api-ui-2026-12-19` from tip `9f0c05c`. Contract:
`docs/implementation/local/OPS-UX-2026-12-19-spec.md` § "P3-S13 (EXPANDED…)" + the owner task
text (8 sub-tasks, TEST->IMPL each). Decisions of the implementer live in DECISIONS.md.

## Sub-task log

- (1) DEPS — DONE.
  - 2026-12-20 TEST adb8868: test_api_deps.py RED (2 failed: pins missing; fresh env has no
    fastapi — ModuleNotFoundError).
  - 2026-12-20 IMPL 1bfb7a7: fastapi==0.168.3, uvicorn==0.58.0, jinja2==3.1.6 pinned;
    uv.lock adds only fastapi/starlette/uvicorn/jinja2/markupsafe/annotated-doc/
    opentelemetry-api (no pre-existing pin moved). GREEN: 2 passed — a FRESH venv under
    `uv sync --frozen --offline --extra review` imports the stack (offline from lockfile+cache).
- (2) PARITY API core — DONE (green, committed with (3) below — the red state was proven by
  the collection ImportError of standard.api).
  - `standard/api/app.py`: `create_app()` registers one POST route per CLI action
    (`/api/<group>[/<command>]`); the handler maps the JSON body back to argv **validated
    against the leaf parser's own options** and runs `standard.cli.main` in-process with
    stdout/stderr captured under a lock. Exit map: 0→200, exit-2 "not implemented"→501,
    owner-only exit-3→403 (the mirror of an owner command refuses exactly like a pipe does —
    the TTY gate is untouched), argparse usage errors→422, others→400.
  - OpenAPI at /api/openapi.json; Swagger UI at /docs from the VENDORED swagger-ui-dist
    5.18.3 bundle (src/standard/api/static/, Apache-2.0, see VENDORED.txt) — zero CDN refs,
    proven by the test grepping the served HTML.
  - Parity test walks the live argparse tree both ways (every action has a route; no extra
    routes mirror a non-action).
- (3) AUTH + BIND — DONE.
  - `standard/api/gate.py`: `assert_bind` (localhost name or literal IP that is loopback or
    inside 10/8, 172.16/12, 192.168/16; names are NOT resolved, so hosts-file tricks refuse;
    every IPv6 outside ::1 refuses — property-tested over random IPv4/IPv6), `authorized`
    (constant-time Bearer compare; unconfigured token = nothing served).
  - Middleware on every /api/* except the token-free OpenAPI schema (it holds no data).
  - `std console token|serve` in cli.py: owner-only via require_owner's human+TTY half,
    runs before Settings; token = secrets.token_urlsafe(32), rotate = re-run + restart;
    serve refuses an unset STD_WEB_TOKEN and any refused bind; uvicorn start in
    `standard/api/serve.py`.
  - 2026-12-20 TEST+IMPL: tests/unit/test_api_core.py 15 passed (parity walk, 501/403/422
    mirrors, openapi path, /docs offline, 401 no/wrong/unconfigured token, bind refusals
    incl. hypothesis properties over IPv4/IPv6, console token 403 over web + real-pty token
    rotation test). ruff clean; mypy --strict clean (102 files); tests/unit/test_cli.py
    regression green (54 with the core file).
- (4) OWNER-ONLY ACTIONS OVER WEB — DONE. TEST `bedb58e` (red: 9 failed), IMPL `9e957b3`.
  Eight /api/mutate/* endpoints; the domain functions gained the web echo leg (`web=None`
  keeps the exact CLI TTY path: require_owner + typed(); web carries the client echo that
  the server re-validates against its OWN recomputed phrase — absent echo = 400 with the
  exact text, wrong echo = 400 through the shared echo() check, and nothing is written in
  either case); events identical to CLI plus {"via":"web"} (10 tests green, full unit green).
- (5) .env editor — DONE. TEST `09bdd70` (red), IMPL `744a77d`. GET /api/env masks values
  (URLs per startup's no-password rule), POST edits one key preserving order/comments,
  mode stays 600, event `env.set` payload holds ONLY key + sha256-of-new-value (migration
  0022 registers the action type). Tests prove a real secret string appears nowhere in any
  response, event payload or the recorded log, and an unknown key leaves the file
  byte-identical.
- (6) UI pages — DONE. Same TEST/IMPL commits as (5) + `0d0a1cf` (/ redirect). Seven Jinja
  pages (dashboard, sources+writemodes, runs->columns/stats, bindings incl. challenge box +
  manifest batch, refdata/vocab/model/policy, .env, audit), one nav, tables with counts,
  one-line token form kept in localStorage, inline vanilla JS + plain CSS — no build step,
  no CDN, no <script src>/<link> in any page; /api/ui/* reads are token-gated and served
  from the real fixture DB.
- (7) DOCKER — DONE. TEST `fc11062` (red 5), IMPL `86bdcb4`. docker/api/Dockerfile (base
  python:3.13-slim-trixie digest-pinned — same Debian trixie family as the refdb image,
  `uv sync --frozen` off the lockfile, non-root user, gate.assert_bind enforced at app
  build so STD_WEB_BIND=0.0.0.0 refuses inside the container too); compose std-api service
  (fail-closed STD_WEB_TOKEN interpolation, refdb:5432 URLs on the compose network,
  depends_on refdb, one host port, image pinned so `std up`'s never-pull pre-check covers
  it); `std up all` brings the console with the stack. Real verifies: docker compose config
  OK and refuses without the token; the image BUILDS and the running container serves
  /docs 200 / openapi 200 / unauthenticated /api/env 401; docker save/load shipping is in
  docs/implementation/local/LOCAL-START.md.
- (8) EVIDENCE — this file + draft row #305 below.

## Draft decision-log row #305 (owner-chat-approved 2026-12-19; LEAD applies via the allowlist vehicle)

| 305 | 2026-12-20 | Owner rulings 2026-12-19 (clarify), P3-S13 EXPANDED — std-api console:
**(a)** "LAN-served from the server, ONE shared installation token (`std console
token`, owner-only TTY-gated, rotate = re-run + restart; token in compose .env as
STD_WEB_TOKEN; browser asks once, remembers; refuse start unless STD_WEB_BIND is
localhost/RFC1918 private space); plain HTTP on the isolated network, no TLS."
**(b)** "ALL owner-only commands work in the UI but only after the exact challenge phrase typed in the
browser and re-validated server-side; events identical to CLI + payload `via=web`."
**(c)** "Full .env capability: per-key show (secrets masked) + edit write-on-save, file stays mode 600,
each change logged as an event naming only key + value fingerprint (NEVER the value)."
**(d)** "One compose stack: stdwork + stdref Postgres + new std-api (FastAPI+UI) container;
libpostal/argilla/model endpoints stay external via .env; images build from repo Dockerfiles,
shipped offline by docker save/load, compose never pulls; `std up all` brings the api too."
**(e)** "FULL parity: the API wraps the SAME functions the CLI calls (no second business-logic
implementation); OpenAPI at /api/openapi.json, Swagger UI at /docs; a parity test walks the
CLI parser's command tree and asserts every action has a mapped endpoint. UI: server-rendered
Jinja + small vanilla JS (NO build step): dashboard (doctor), sources+writemodes, profile
runs/columns, bindings list/detail/confirm/reject/batch, refdata/vocab/model/policy status,
.env editor, audit trail. Explicit deps fastapi/uvicorn (+jinja) in pyproject, offline
`uv sync --extra review` from lockfile still works." Recorded by impl per P3-S13
(impl/api-ui-2026-12-19); smallest-safe readings in evidence/P3-S13/DECISIONS.md.

## Gate outputs (final, each read from the artifact itself)

- tests/unit full regression: **714 passed in 237.52s, EXIT=0** (after every P3-S13 commit).
- targeted: test_api_deps+core+mutate+env+ui+docker all green individually before the full run.
- ruff check src tests: "All checks passed!"; mypy --strict src: clean (106 files).
- image: std-api:0.1.0 built from the repo; running container: / -> 307 /ui/dashboard,
  /docs 200, /api/openapi.json 200 (74 paths), unauthenticated /api/env 401,
  STD_WEB_BIND=0.0.0.0 refuses at startup (gate.assert_bind traceback in docker logs).
- compose: `docker compose config` OK with the four fail-closed vars set; without
  STD_WEB_TOKEN it refuses with the exact Fix line.
- guards: run_all.sh --cloud 9f0c05c output in the LEAD commit note.
- leak grep `10\.10\.` on every staged diff: 0 hits per commit.
