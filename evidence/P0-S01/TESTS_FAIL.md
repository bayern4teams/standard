# P0-S01 test failures before implementation

Step P0-S01 is in `tests/pending.txt`, so every test carries a strict xfail (03-test-strategy.md §2).
This run is on the updated contract (decisions #136, #138, #139, #141, #142): T09 uses `src_pg`, T11 carries the marker `full_verify`.

Command (no `pyproject.toml` exists yet, so the packages come from `uv run --with`, pinned as in 02 §1.1):

```text
PYTHONDONTWRITEBYTECODE=1 uv run --no-project --python 3.13 --with pytest==9.1.1 \
  --with "testcontainers[postgres,clickhouse]==4.15.0" --with "psycopg[binary]==3.3.6" \
  --with mutmut==3.8.0 pytest tests/contract/p0_s01 --strict -p no:cacheprovider -rA
```

Result: `7 failed, 6 xfailed`, exit 1 (Python 3.13.16). The reasons below come from the same command with `--runxfail --tb=short`.

| Test | Outcome | Class | Reason (exception and message excerpt) |
|---|---|---|---|
| P0-S01-T01 | XFAIL | missing CLI | `AssertionError: stderr does not name the fix chmod 600`: stderr is `error: Failed to spawn: std` (no `pyproject.toml`, no `std` entry point) |
| P0-S01-T02 | XFAIL | missing module | `ModuleNotFoundError: No module named 'standard'` (`from standard.config import Settings`) |
| P0-S01-T03 | XFAIL | missing module | `ModuleNotFoundError: No module named 'standard'` |
| P0-S01-T04 | FAILED: `[XPASS(strict)] pending step` | guard self-test passes (#138) | `scripts/guards/check_no_mocks.py` is part of this TEST commit |
| P0-S01-T05 | FAILED: `[XPASS(strict)]` | guard self-test passes (#138) | `check_sql_building.py` is in this commit |
| P0-S01-T06 | FAILED: `[XPASS(strict)]` | guard self-test passes (#138) | `check_contract_untouched.sh` is in this commit |
| P0-S01-T07 | FAILED: `[XPASS(strict)]` | guard self-test passes (#138) | `check_test_quality.py` is in this commit |
| P0-S01-T08 | FAILED: `[XPASS(strict)]` | guard self-test passes (#138) | `check_skips.py` is in this commit |
| P0-S01-T09 | XFAIL | missing config | `AssertionError: mutation_gate: FAIL: /home/user/standard/pyproject.toml missing: the mutmut configuration lives in pyproject.toml [tool.mutmut] (03 §6; created by IMPL P0-S01)` (`assert 1 == 0`) |
| P0-S01-T10 | XFAIL | missing CLI | ``AssertionError: `std --help` failed: error: Failed to spawn: `std` `` (`assert 2 == 0`) |
| P0-S01-T11 | XFAIL (marker `full_verify`) | missing pyproject, lint and test tools | `verify.sh --no-gpu` exit 1: guards pass, then lint fails (ruff runs without the project config, 9 findings) and pytest exits 4 (`unrecognized arguments: -n --timeout`: pytest-xdist and pytest-timeout come with the IMPL dev group) |
| P0-S01-T12 | FAILED: `[XPASS(strict)]` | guard self-test passes (#138) | `check_contract_untouched.sh --cloud` and `check_evidence.py --cloud` are in this commit |
| P0-S01-T13 | FAILED: `[XPASS(strict)]` | guard self-test passes (#138) | `check_cloud_deferred.py` is in this commit |

The seven XPASS(strict) failures are accepted for P0-S01 only (#138): the guards and their self-tests land in the same TEST commit. RT-GUARD-06 (break each guard, its self-test fails) replaces the "fail first" proof (L3). They pass normally once IMPL P0-S01 removes `P0-S01` from `tests/pending.txt`.

T11 runs here because the command selects no marker; `verify.sh --cloud` and CI deselect it (`not full_verify`, #139), and the local `verify.sh` runs it in its last pytest stage.

Infrastructure check run in a scratch copy (not committed, not a contract test): `mutation_gate.py --probe` with `process_isolation = "fork"` and the probe test on `src_pg` (Ryuk pinned through `RYUK_CONTAINER_IMAGE`): the first run ended with mutmut's stats run failing (`1 error`, the one mutant `not checked`; cause not checked, possibly the first pull of the pinned Ryuk image); three later gate runs passed with 1 mutant, 1 killed, no hang.
