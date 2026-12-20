# P3-S13 TESTS_FAIL — task (1) DEPS, red before the deps exist

Command (2026-12-20, branch impl/api-ui-2026-12-19 from tip 9f0c05c, TMPDIR=/tmp,
STD_GPU_API_KEY/STD_DECISION_URL/STD_EMBED_URL/STD_RERANK_URL/STD_LLM_URL unset):

    uv run pytest tests/unit/test_api_deps.py -q --timeout=600

Result: 2 failed in 0.77 s.

1. `test_pyproject_declares_the_web_stack` — `pyproject [project] dependencies miss
   ['fastapi', 'uvicorn', 'jinja2']` (none are declared today).
2. `test_clean_env_resolves_from_lockfile_offline` — a fresh venv built with
   `uv sync --frozen --offline --extra review` (uv's own no-network proof) then fails
   `ModuleNotFoundError: No module named 'fastapi'` — the lockfile holds no web stack.

Coverage once green: pins declared in [project]; offline lockfile-only resolution into a
clean environment; fastapi/uvicorn/jinja2 importable there. Real seams: uv and python
subprocesses, no mocks.

## Tasks (2)+(3): parity core + auth/bind — RED

    uv run pytest tests/unit/test_api_core.py -q --timeout=600
    -> ERROR tests/unit/test_api_core.py  (1 error in 0.31 s)
    ModuleNotFoundError: No module named 'standard.api' — the collection itself cannot
    import standard.api.gate / standard.api.app: the parity routes, token middleware,
    bind gate and `std console token` do not exist yet.

(The first green-run failures after implementing were two client-side harness bugs, fixed
in the tests before green: the TestClient must present the Bearer token, and the 401-path
test must send none. No assertion was weakened.)

## Task (4): owner-only actions over the web — RED

    uv run pytest tests/unit/test_api_mutate.py -q --timeout=900
    -> 9 failed, 1 passed in 14.24 s

Eight legs KeyError: 'challenge' (POST /api/mutate/* does not exist yet — 404 JSON has no
challenge); the batch leg fails the same way. The only pass is the token-gate leg, which
the task-(2+3) middleware already satisfies. World: real `std profile run` +
`std bindings suggest` on a fresh fixture source (the P3-S12 world pattern).

## Tasks (5)+(6): .env editor + UI pages — RED

(envfile.py parked out of the tree, app.py at HEAD — the routes below do not exist.)

    uv run pytest tests/unit/test_api_env.py tests/unit/test_api_ui.py -q --timeout=900
    -> 13 failed, 2 passed in 12.73 s

The two passes are incidental to the middleware, not the missing features: the anonymous
401 legs hit the task-(3) `/api/*` token gate before the missing route answers, and the
log-absence leg sees only 404s. Every leg that needs GET/POST `/api/env`, any `/ui/*`
page or any `/api/ui/*` read fails on 404/KeyError.

## Task (7): docker deliverables — RED

    uv run pytest tests/unit/test_api_docker.py -q -> 5 failed

`std-api` is absent from docker/refdb/compose.yml (service, pinned image, STD_WEB_* env,
refdb:5432 URLs, the single port map) and docker/api/Dockerfile does not exist, so
`std up`'s image pre-check cannot cover the console image yet.
