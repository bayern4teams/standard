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

## Red-team round 1: new self-test cases (TEST fixes)

Cases added for the TEST findings of [REDTEAM.md](REDTEAM.md). L3: the new test files ran against the guards and harness of `f47cda9` (before the fix) in a scratch clone: `uv run --frozen pytest tests/contract/p0_s01 -m "not full_verify" -n 4` gave `5 failed, 7 passed`. A test stops at its first failing assertion, so the later cases were also run one by one against the old code (scratch scripts, not committed).

| Test | Finding | New cases | Failure before the fix (excerpt) |
|---|---|---|---|
| P0-S01-T04 | RT-OWN-01 | `__import__(…, fromlist=["mock"])`, `builtins.__import__`, `importlib.__import__`, `getfixturevalue("monkey" + "patch")`, `pytest.MonkeyPatch`, `exec`, `eval`, `pkgutil.resolve_name`, `type("FakeDb", …)` in `src/`; legitimate forms not flagged | `AssertionError` on the case table: every case `(0, False)`; one by one, `check_no_mocks: OK` (rc 0) for all 9 |
| P0-S01-T05 | RT-OWN-02 | annotated, walrus, tuple, a name holding a literal, a concatenated name, a module name, `fmt.format`, `pct % col`, `str.format`, `sql.SQL(f"…")`, `", ".join`, a module f-string, a loop variable, a nested def; composed SQL not flagged | `assert 0 == 1`: `check_sql_building: OK` on the file with 14 flagged lines expected |
| P0-S01-T07 | RT-OWN-10, RT-OWN-03 | tuple assert, `except …: ...`, assert only in an uncalled nested def, `assert 1 == 1`, `or 1`, `contextlib.suppress`, `pytest.raises(BaseException)` around an assert, `mark.skip`, `pt.mark.xfail`, `skip()`, `unittest.SkipTest`, `getattr(pytest.mark, …)`; a called helper, an aliased `parametrize` and a narrow `raises` not flagged | `assert 0 == 1`: `check_test_quality: OK` on the file with 12 flagged lines expected |
| P0-S01-T08 | RT-OWN-03 | `mark.skip`, `pt.mark.skip`, `skip()`, `unittest.SkipTest`, `getattr(pytest.mark, "sk" + "ip")`; pytest with this repository's `tests/conftest.py` on tests that skip at run time and at module level | `assert 0 == 1`: `check_skips: OK`. Run-time skips: pytest rc 0, all 3 `skipped`; module-level skip: rc 5, `skipped` |
| P0-S01-T09 | RT-OWN-21, RT-ALL-02 | this session's Ryuk publishes only on `127.0.0.1`; profiles `ci` and `deep` registered with the 03 §7 values, `ci` loaded by default | `AssertionError: Ryuk binds ['0.0.0.0']`; Hypothesis: `ci` was Hypothesis's built-in profile (`max_examples` 100), `InvalidArgument: Profile 'deep' is not registered` |
| P0-S01-T12 | RT-GUARD-06b | `check_no_secrets.py --base <base>`: a `*_PASSWORD=` line, a YAML `- *_API_KEY=` line, a `.env` key value and a `.env` URL password in committed files, a staged `.env`; `.example` and `${…}` not flagged; no value printed | passes on the unbroken guard (it already worked); with `sys.exit(0)` in `main`: `1 failed` (`leak.returncode == 1`), with `sys.exit(1)`: `1 failed` (the flagged file set); restored: `1 passed` (the RT-GUARD-06 proof, #138) |

After the fix: `12 passed` (`-m "not full_verify"`, `-n 4`).

## Owner answer 8 (#143): CLI contract tests under mutation (RT-OWN-20)

Change: `tests/support/cli.py::run_std` calls `standard.cli.main(args)` in the test process while `MUTANT_UNDER_TEST` is set (the stats pass included): cwd = the `.env` folder, `STD_*`/`SRC_*` stripped and `extra_env` applied, cwd and `os.environ` restored, `SystemExit` → return code, stdout and stderr captured. Every other run keeps the subprocess. The stats-pass workaround and the `PYTHONPATH` trick are gone (no subprocess runs under mutmut). `scripts/mutation_gate.py --step` now fails, naming the test, when an M test of `MUTATE.txt` reaches no function of a listed module in `mutants/mutmut-stats.json` (`tests_by_mangled_function_name`, format read from mutmut 3.8.0's `stats.py::save_stats` and a real stats file).

Trial (03 §6), in scratch copies of `src/`, `tests/`, `uv.lock` and `pyproject.toml` with only the `[tool.mutmut]` test selection changed (not committed; the locked `MUTATE.txt` and `pyproject.toml` are unchanged):

```text
cd <scratch copy>   # pytest_add_cli_args_test_selection = [T01, T10]
PYTHONDONTWRITEBYTECODE=1 /home/user/standard/.venv/bin/python -m mutmut run 'standard.config.x*' 'standard.cli.x*'   # rc=0
python -m mutmut results --all true
```

| Selection | killed | survived | no tests | killed per function |
|---|---|---|---|---|
| T01 + T10 | 48 | 144 | 0 | `cli.x_build_parser` 22, `cli.x_main` 20, `config.x_check_env_file_mode` 5, `config.xǁSettingsǁ__init__` 1 |
| T01 alone | 47 | 57 | 88 | `cli.x_build_parser` 21, `cli.x_main` 20, `config.x_check_env_file_mode` 5, `config.xǁSettingsǁ__init__` 1 |

T10 adds `standard.cli.x_build_parser__mutmut_27`. Killed in `config.py` by T01: `x_check_env_file_mode__mutmut_1` (`if not path.exists():` → `if path.exists():`, the RT-OWN-20 survivor), `_2`, `_3`, `_4`, `_6`, and `xǁSettingsǁ__init____mutmut_1`. `x_check_env_file_mode__mutmut_5` (`0o600` → `385`, i.e. `0o601`) survives T01 and T10: a 644 file still differs from 601. Stats mapping of the T01 + T10 run: T01 reaches `cli.x_main`, `cli.x_build_parser`, `config.x_check_env_file_mode`, `config.xǁSettingsǁ__init__`; T10 reaches those plus `cli.x_db_status`, `cli.x_redact`, `cli.x__password_candidates`, `config.x_collect_sources`, `config.x_check_source_kind`.
