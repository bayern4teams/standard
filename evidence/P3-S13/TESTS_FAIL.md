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
