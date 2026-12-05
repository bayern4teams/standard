# P0-S02 (docker/ owner): image psycopg single-source fix (2026-12-05)

## Bug (reproduced before the fix)

`tests/contract/p2_s06/test_p2_s06_tools.py::test_P2_S06_T06_..._without_a_network` failed inside
the pinned container: `AttributeError: module 'psycopg_c.pq' has no attribute '__impl__'` while
importing `/usr/lib/python3/dist-packages/psycopg/__init__.py` line 9. Red log:
`~/std-logs/q3-psycopg-image-red.log` (1 failed, network mode `none` proven by the test itself).

## Root cause (versions)

`run_offline` (P2-S06, same mechanism as P0-S11 T04, 03 §3) starts the pinned `src_pg` image
(`postgres:16.15-trixie`, digest `ca0bd484cb98`) with the test interpreter via its realpath and
mounts `sys.base_prefix` read-only. The repo `.venv` had been rebuilt on Kali's system Python
(`base_prefix=/usr`, `.venv/bin/python -> /usr/bin/python3.13`), so the container mounted the
HOST's `/usr` and its apt layer shadowed the venv:

| layer | psycopg | psycopg_c | interpreter ABI |
|---|---|---|---|
| apt `/usr/lib/python3/dist-packages` (host Kali) | 3.3.5 (pure, shadowed the venv first on `sys.path`) | 3.3.5, `.so` compiled for **python3.14 only** | runs as python3.13 |
| uv venv (pyproject pin, intended single source) | 3.3.6 (`psycopg[binary,pool]==3.3.6`) | absent (`psycopg_binary` 3.3.6 instead) | 3.3.6 self-contained |

Under 3.13 the apt `psycopg/pq/__init__.py` `from psycopg_c import pq` does NOT raise: the only
3.13-visible `psycopg_c/pq` is the extension-less `.pxd` directory, which imports as an empty
namespace package; the ctypes fallback is skipped and line 96 `__impl__ = module.__impl__` raises
AttributeError. Kali's python3 move to 3.14 turned the silent apt-shadow of the venv's psycopg
into this hard crash. Same failure class as P0-S11-T04 `pydantic_core` (HANDOFF 2026-11-04).

## Fix (environment layer; no repo code touched)

This repo builds NO image (no Dockerfile; `docker/` holds only P0-S02 compose stacks, commit
93ab1a5; `docker images` shows only the pinned upstream images). The "system apt psycopg in the
image" is actually the HOST apt layer mounted through `base_prefix=/usr`, so "remove apt
python3-psycopg from the image" is not an image edit here:

- Removing apt `python3-psycopg`/`python3-psycopg-c` was rejected: `pgcli` and `python3-pgspecial`
  hard-Depend on it (owner tooling).
- Applied instead the owner-approved fix for this exact class (HANDOFF 2026-11-04, "yes create
  venv" on a uv-managed Python): reinstalled CPython 3.13.15 under uv and rebuilt `.venv` on it
  (`uv venv --python ~/.local/share/uv/python/cpython-3.13.15.../bin/python3.13` + `uv sync
  --frozen`). `base_prefix` is no longer `/usr`, the container mounts only the uv runtime + venv +
  repo, so NO apt python layer can shadow the venv again — psycopg 3.3.6 (`psycopg_binary`) is the
  single source in container AND host venv. Old venv kept as `.venv.bak-usr-base` (untracked).
- Why not `pyproject` pinning: the mismatch was ABI (apt psycopg_c built for 3.14 vs the 3.13
  base), not a resolvable version skew; pinning cannot make a 3.14-only `.so` importable.
- `ponytail:` tests/support are LOCKED and mount `base_prefix` by design (03 §3); the venv base is
  the only lever that keeps BOTH host and container consistent. Do not rebuild `.venv` on a
  system Python — that reintroduces this whole class (pydantic 2026-11-04, psycopg today).

## Verification (all after the fix)

- `PYTEST_XDIST_AUTO_NUM_WORKERS=1 .venv/bin/python -m pytest
  tests/contract/p2_s06/test_p2_s06_tools.py -q` -> `2 passed in 4.72s`
  (`~/std-logs/q3-psycopg-image-green.log`).
- Image smoke (no built std tag exists; equivalent = pinned image, network none):
  `docker run --rm postgres@sha256:ca0bd484cb98 ... .venv/bin/std --help` through the mounted venv
  exit 0 (`~/std-logs/q3-std-help-image-smoke.log`); inside the same container
  `import psycopg` resolves to `/home/bayern/Projects/standard/.venv/.../psycopg/__init__.py`
  3.3.6 `binary` impl.
- Second containerized smoke: `tests/contract/p0_s11/test_p0_s11_domain.py::
  test_P0_S11_T04_registered_domain_offline` -> `1 passed in 1.06s`
  (`~/std-logs/q3-p0s11-t04-smoke.log`).
- No src/ change -> ruff/mypy untouched. Guards: `scripts/guards/run_all.sh --cloud
  $(git merge-base origin/main HEAD)` (result recorded in the commit run; log
  `~/std-logs/q3-guards.log`).

Not verified: nothing beyond the above was re-run (no full `verify.sh`; environment-layer fix,
contract tests + container smokes are the relevant surface). GPU test `test_p2_s06_gpu.py`
untouched (owner gate).
