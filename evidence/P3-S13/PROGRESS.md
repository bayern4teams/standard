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
- (4) OWNER-ONLY ACTIONS OVER WEB — (next).
- (5) .env editor — pending.
- (6) UI pages — pending.
- (7) DOCKER — pending.
- (8) EVIDENCE row #305 — pending.

## Gate status at the last checkpoint

- tests/unit/test_api_core.py + test_cli.py: 54 passed
- ruff check src/ tests/: clean; mypy --strict src: clean (102 files)
- guards: see IMPL commit note (run_all --cloud 9f0c05c)
