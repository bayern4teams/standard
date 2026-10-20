# P0-S01 test failures before implementation

Step P0-S01 is in `tests/pending.txt`, so every test carries a strict xfail (03-test-strategy.md §2).

Command (no `pyproject.toml` exists yet, so the packages come from `uv run --with`, pinned as in 02 §1.1):

```text
uv run --no-project --python 3.13.16 --with pytest==9.1.1 \
  --with "testcontainers[postgres,clickhouse]==4.15.0" --with "psycopg[binary]==3.3.6" \
  --with mutmut==3.8.0 pytest tests/contract/p0_s01 --strict -p no:cacheprovider -rA
```

Result: `7 failed, 6 xfailed`, exit 1. The underlying reasons below come from the same command with `--runxfail --tb=line`.

| Test | Outcome | Class | Reason (exception and message excerpt) |
|---|---|---|---|
| P0-S01-T01 | XFAIL | missing CLI | `AssertionError: stderr does not name the fix chmod 600`: stderr is `error: Failed to spawn: std` (no `pyproject.toml`, no `std` entry point) |
| P0-S01-T02 | XFAIL | missing module | `ModuleNotFoundError: No module named 'standard'` (`from standard.config import Settings`) |
| P0-S01-T03 | XFAIL | missing module | `ModuleNotFoundError: No module named 'standard'` |
| P0-S01-T04 | FAILED: `[XPASS(strict)] pending step` | guard self-test passes | the guard `scripts/guards/check_no_mocks.py` is part of this TEST commit, so the test passes before any implementation |
| P0-S01-T05 | FAILED: `[XPASS(strict)]` | guard self-test passes | `check_sql_building.py` is in this commit |
| P0-S01-T06 | FAILED: `[XPASS(strict)]` | guard self-test passes | `check_contract_untouched.sh` is in this commit |
| P0-S01-T07 | FAILED: `[XPASS(strict)]` | guard self-test passes | `check_test_quality.py` is in this commit |
| P0-S01-T08 | FAILED: `[XPASS(strict)]` | guard self-test passes | `check_skips.py` is in this commit |
| P0-S01-T09 | XFAIL | missing config | `AssertionError: mutation_gate: FAIL: /home/user/standard/pyproject.toml missing: the mutmut configuration lives in pyproject.toml [tool.mutmut]` (exit 1) |
| P0-S01-T10 | XFAIL | missing CLI | `AssertionError: std --help failed: error: Failed to spawn: std` (`assert 2 == 0`) |
| P0-S01-T11 | XFAIL | missing pyproject, lint and test tools | `verify.sh --no-gpu` exit 1: guards pass, then lint fails (no project ruff config) and pytest exits 4 (`unrecognized arguments: -n --timeout`: pytest-xdist and pytest-timeout come with the IMPL dev group) |
| P0-S01-T12 | FAILED: `[XPASS(strict)]` | guard self-test passes | `check_contract_untouched.sh --cloud` and `check_evidence.py --cloud` are in this commit |
| P0-S01-T13 | FAILED: `[XPASS(strict)]` | guard self-test passes | `check_cloud_deferred.py` is in this commit |

The seven XPASS(strict) failures are expected in this step only: the guards and their self-tests are written together, in the same TEST commit (10-phase-0.md P0-S01). They show that each guard rejects the bad input and accepts the good input that the test builds. They pass normally once IMPL P0-S01 removes `P0-S01` from `tests/pending.txt`.

Infrastructure checks run in a scratch copy (not committed, not contract tests):

- `src_pg`, `src_ch` and the refdb container start: pinned digests are confirmed, ports are bound to `127.0.0.1` only, the label is `std.test=1`, the memory limit is set, and passwords are reset on volume reuse. Scratch init scripts were used, because `docker/refdb/init` comes in P0-S02.
- `mutation_gate.py --probe` with `process_isolation = "fork"`, the probe test pointed at `src_pg`: 1 mutant, 1 killed, no hang, 22 s.
- conftest: a pending test whose fixture raises is reported as ERROR, a pending test that fails is XFAIL, a pending test that passes is `XPASS(strict)`, and a run without strict options stops with a usage error.
