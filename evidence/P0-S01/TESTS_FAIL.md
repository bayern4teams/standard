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

## Red-team round 2: TEST fixes

Fixes for the TEST findings of [REDTEAM.md](REDTEAM.md) round 2 (RT-OWN-27, RT-OWN-29, RT-OWN-26, RT-GUARD-01, RT-OWN-03b, RT-OWN-02b, RT-OWN-28b). L3: the new self-test cases ran against the guards of `a8aceb7` (before the fix): `uv run pytest tests/contract/p0_s01/test_p0_s01_guards.py -k "T04 or T05 or T07 or T08"` gave `4 failed`, and `-k T12` gave `1 failed`. After the fix: `7 passed`. The same forms were also run one by one through each guard, old and new (scratch script after the red team's `guardcase.sh`, not committed).

| Test | Finding | New cases | Failure before the fix (excerpt) |
|---|---|---|---|
| P0-S01-T12 | RT-OWN-27 | a normal `Merge main into work` twice (main changes a plan and the decision log) passes; a merge that takes a weakened contract test from an orphan root commit `LEAD: snapshot`, and a merge with `<base>` as second parent that deletes the contract test, each fail naming the merge; the root commit is named too | `AssertionError: check_contract_untouched: … OK` (`assert 0 == 1`) for the snapshot merge; the drop merge alone: `check_contract_untouched: OK`, rc 0. The red team's `rt-own-27_repro.sh` in a scratch clone: rc 0 before, rc 1 after (`2428d66 Merge snapshot: git merge-tree cannot merge its parents (unrelated histories, …)` and every file of `f1cbcd1 LEAD: snapshot`) |
| P0-S01-T04 | RT-GUARD-01 | `from importlib import import_module as im; im(…)`, `load = importlib.import_module`, `vars(builtins)["__import__"](…)`, `builtins.__dict__["__im" + "port__"](…)`, `getattr(importlib, "import_" + "module")(…)`, `sys.modules["unittest.mock"]`, `runpy.run_module`, `find_spec`; dict dispatch, `find_spec("json")`, `getattr` on a string and `"json" in sys.modules` not flagged | `AssertionError` on the case table: every case `(0, False)`; one by one, `check_no_mocks: OK` (rc 0) for all 8 and for the red team's `rt-guard-01_bypass_test.py` |
| P0-S01-T05 | RT-OWN-02b | concatenation inside `if/else`, `or`, `and`, the same through a name, `.format_map`, `.__mod__`, `.__add__`; `"select 1" if c else "select 2"` and `q or "select 3"` not flagged | `AssertionError`: lines 36-38, 40-43 of the case file missing from the findings (`check_sql_building: OK` on each form alone) |
| P0-S01-T07 | RT-OWN-03b (`check_test_quality.py` shares `check_skips.py::aliases`) | `m = pytest.mark` then `@m.xfail` | `AssertionError`: line 74 missing from the findings |
| P0-S01-T08 | RT-OWN-03b | `m = pytest.mark` then `@m.xfail(reason='pending step', strict=True)` and `@m.skip`; `@m.parametrize` not flagged | `AssertionError: check_skips: OK` (`assert 0 == 1`) |

Fixes without a contract test ID of their own (the plan names none; reproduced in scratch clones, not committed):

| Finding | Change | Before | After |
|---|---|---|---|
| RT-OWN-26 | `scripts/mutation_gate.py::unreached_tests` counts only node IDs `tests/contract/<step folder>/<file>.py::test_<ID>…` | in-process path of `run_std` off plus `tests/unit/test_shadow.py::test_P0_S01_T01_shadow`: `mutation_gate: OK`, rc 0 | `P0-S01-T01: reaches no function of src/standard/config.py …`, `mutation_gate: FAIL`, rc 1 |
| RT-OWN-29 | `mutation_gate.py --step` clears `mutants/` before its runs, under a lock in the system temp folder (one gate run per clone at a time) | warm `mutants/`, unit and property tests replaced by no-op tests: `{'killed': 31}`, rc 0; `mutants/tests/unit/` still holds `test_cli.py`, `test_config.py` | `{'killed': 28, 'survived': 3}` (the fresh result), rc 0; `mutants/tests/unit/` holds only `test_noop.py`. RT-OWN-23 (two runs 3 s apart): A rc 0, B rc 0, `killed 31`. RT-OWN-24 (SIGKILL of the process group during `Running stats`, then a re-run): re-run rc 0, `killed 31` |
| RT-OWN-28b | `tests/support/cli.py::child_env` drops `STD_*`/`SRC_*` in any case and `BACKUP_DIR` (the one key of 02 §3.2 without a prefix) | `BACKUP_DIR`, `Std_Data_Dir`, `std_ref_url`, `src_a_kind` kept | all four removed; `STD_TEST_CRASH_X` from `extra_env` and other variables kept |

## Owner answers 10-12 (#145, #146, #147)

### #146: T10 puts a password into `STD_REF_URL`, T10 is an M test

Change: T10 also sets `STD_REF_URL=postgresql://u:<gen.secret(24)>@127.0.0.1:<closed port>/db` and asserts that this password is on neither stdout nor stderr of `std db status --verbose`. `MUTATE.txt` lists `P0-S01-T10`. Command: `uv run pytest tests/contract/p0_s01/test_p0_s01_config.py -k T10 -p no:cacheprovider`. Source changes in this table were local and temporary (restored with `cp`, `git status src/` clean; not committed).

| Source state | Result | Excerpt |
|---|---|---|
| `src/` of `41fb6fc` (current) | `1 passed` | |
| `standard.cli::redact` gutted (`return text` as its first line) | `1 passed` | psycopg 3.3.6's connection error does not contain the password: `connection failed: connection to server at "127.0.0.1", port 9 failed: Connection refused` (own check with `psycopg.connect("postgresql://u:<pw>@127.0.0.1:9/db")`). The gutted `redact` alone still cannot make T10 fail |
| `redact` gutted, and the verbose `detail:` line also prints `STD_REF_URL` | `1 failed` | `AssertionError: the STD_REF_URL password appears on stderr` (`assert '<pw>' not in '…:38981/db\n'`) |
| real `redact`, and the verbose `detail:` line prints `STD_REF_URL` | `1 passed` | `redact` removes it |

So T10 now fails against an implementation that prints the reference URL unredacted, which the old Given could not show (RT-GUARD-05). It still kills no mutant of `redact` while `db_status` prints only the driver's message, because that message never holds the password.

### #147: self-tests for the harness fixes of `42135fb`

The harness already had the behaviour (`42135fb`); this commit adds only the assertions. T09 runs `scripts/mutation_gate.py --step P9-S99` in a scratch repository: one module `src/standard/m.py`, M test T01 that calls it, M test T02 that does not, `tests/unit/test_shadow.py::test_P9_S99_T02_shadow` that borrows T02's name and calls it, and a stale `mutants/tests/unit/test_deleted.py`. Expected, from that input: the stale file is gone, `unreached_tests == ["P9-S99-T02"]`, exit 1 naming T02. T10 starts a fresh interpreter with `BACKUP_DIR`, `backup_dir`, `std_ref_url`, `Std_Data_Dir`, `src_a_password`, `Src_A_Kind` and one unrelated variable set, and reads `support.cli.child_env()`: none of the six, the unrelated one kept. Command: `uv run pytest tests/contract/p0_s01 -k "T09 or T10" -p no:cacheprovider`. Old files were swapped in locally and restored (`git show HEAD:<path> > <path>`; not committed).

| Harness | Result | Excerpt |
|---|---|---|
| current (`42135fb`) | `2 passed` | |
| `mutation_gate.py` and `tests/support/cli.py` of `a8aceb7` (before `42135fb`) | `2 failed` | T10: `AssertionError: child_env() keeps settings keys` (`assert ['BACKUP_DIR', … 'std_ref_url'] == []`, 6 kept); T09: `AssertionError: mutation_gate.py --step kept an earlier run's copy of a deleted test in mutants/` |
| current `mutation_gate.py` with only the reach check of `a8aceb7` (`re.search("::test_<ID>…")`) | `1 failed` (T09) | `assert [] == ['P9-S99-T02']`; the gate printed `mutation_gate: OK` |

### #145: locked pytest configuration in `check_contract_untouched.sh`

Change: both modes fail when an implementation adds or changes a `conftest.py` outside `tests/unit/` and `tests/property/`; a `pytest.ini`, `tox.ini`, `setup.cfg`, or one of pytest 9.1.1's other config files `pytest.toml`, `.pytest.toml`, `.pytest.ini` (`_pytest/config/findpaths.py::determine_setup` lists all seven; `pytest.toml` outranks `pyproject.toml`), in any folder; the `[tool.pytest]` table (with `ini_options`) of a `pyproject.toml`; a `.py` or `.pth` file in the repository root. A `pyproject.toml` that did not exist in the parent is not a change of the table (`37a0f05 WIP IMPL P0-S01` creates it). Cloud mode also fails on an uncommitted change to those paths. New cases: T12 (cloud mode) `IMPL` commits adding a root `conftest.py`, a `sitecustomize.py`, and changing `[tool.pytest.ini_options]` (adds `addopts = "--deselect …"`) each exit 1 naming the commit; an `IMPL` commit changing `[tool.ruff]` exits 0; an untracked root `sitecustomize.py` is named. T06 (impl/* mode): the same three cases exit 1 naming the file; the `[tool.ruff]` change exits 0. Command: `uv run pytest tests/contract/p0_s01/test_p0_s01_guards.py -k "T06 or T12" -p no:cacheprovider`; old guard swapped in locally and restored.

| Guard | Result | Excerpt |
|---|---|---|
| new | `2 passed` | |
| `check_contract_untouched.sh` of `8dab1d6` (before) | `2 failed` | T06: `{'conftest.py': (0, False), 'sitecustomize.py': (0, False), 'pyproject.toml': (0, False)}`; T12: `assert {'tests/contr…/conftest.py'} == {'sitecustomi…/conftest.py'}` (untracked `sitecustomize.py` not named) |
| before, with the untracked `sitecustomize.py` case removed from a local copy of T12 | `1 failed` | `{'IMPL adds sitecustomize.py': (0, False)}`, `{'IMPL changes [tool.pytest.ini_options]': (0, False)}`, `{'IMPL adds a root conftest.py': (0, False)}` instead of `(1, True)` |
| new, but `pyproject.toml` locked as a whole file (over-blocking) | `2 failed` | `assert 1 == 0` (the `[tool.ruff]` change) in T06 and T12 |

On this branch: `check_contract_untouched.sh --cloud 24ab745` passes all commits; `37a0f05` passes only through the new-file rule above.

## Red-team round 3: TEST fixes

### RT-OWN-02c: built SQL anywhere inside the argument (`check_sql_building.py`)

Change at the root: the SQL argument of `execute`/`executemany`/`copy`/`query`/`command`, the text of `sql.SQL(...)`, a value assigned to a name and the items of a loop list are flagged when any expression inside them (`ast.walk`) is an f-string, a `%` format of a string, a `.format`/`.format_map`/`.join` on a string, or a string concatenation. A psycopg.sql construction (`sql.SQL`, `Identifier`, `Literal`, `Placeholder`, `Composed`, or `.format()`/`.join()` on one) is judged as a whole; its `sql.SQL` text is still checked where it is built. New T05 cases: `cur.execute(("SELECT " + col, 1)[0])`, `picked = [f"SELECT {col}"][0]; cur.execute(picked)`, `cur.execute(sql.SQL(("SELECT " + col, 1)[0]))` flagged; `cur.execute(("select 4", 1)[0])` and `sql.SQL("select {}").format(sql.Identifier("t_" + col))` accepted. All earlier T05 cases (the 02b cases included) unchanged. Command: `uv run pytest tests/contract/p0_s01/test_p0_s01_guards.py -k T05 -p no:cacheprovider`.

| Guard | Result | Excerpt |
|---|---|---|
| new | `1 passed` | the real `src/`: `check_sql_building: OK` |
| `check_sql_building.py` of `5b15b1f` (before) | `1 failed` | `Extra items in the right set: 44, 46, 47` (the three new cases not flagged) |
| new, without the psycopg.sql exception | `1 failed` | `src/standard/c.py:15: .execute() gets SQL from a string concatenation` (the `Identifier("t_" + col)` form) |

### RT-OWN-34, RT-OWN-35: new pyproject.toml files and pytest11 entry points (`check_contract_untouched.sh`)

Change: the guard compares the pytest settings of every `pyproject.toml`: its `[tool.pytest]` table and its pytest11 entry points (`[project.entry-points.pytest11]`, and `[tool.poetry.plugins.pytest11]` in case the build backend changes). If the old version is missing, the guard compares against an empty file. The only exception is the `[tool.pytest]` table of the root `pyproject.toml` when that file is new (IMPL P0-S01 creates it; this is the lead's call). A pytest11 entry point in that new root file still fails. `setup.cfg` (with `[options.entry_points]`) and `setup.py` were already locked, as a config file name and as a root `.py`; T12 now covers both. New cases:
- T12 (cloud mode): IMPL commits that add `tests/pyproject.toml` with `[tool.pytest.ini_options]`, a pytest11 entry point with its plugin module, `setup.cfg` with a pytest11 entry point, or `setup.py` each exit 1 naming the commit. An untracked `tests/pyproject.toml` is named. An IMPL commit that creates the root `pyproject.toml` with `[tool.pytest]` exits 0; the same file with a pytest11 entry point exits 1 naming the commit.
- T06 (impl/* mode): a new `tests/pyproject.toml` exits 1 naming it.

Command: `uv run pytest tests/contract/p0_s01/test_p0_s01_guards.py -k "T06 or T12" -p no:cacheprovider`. I swapped the old guard in locally and restored it afterwards.

| Guard | Result | Excerpt |
|---|---|---|
| new | `2 passed` | on this branch `--cloud 24ab745`: OK (`37a0f05` creates the root file without pytest11) |
| `check_contract_untouched.sh` of `515e876` (before) | `2 failed` | T06: `'tests/pyproject.toml': (0, False)`; T12: the untracked `tests/pyproject.toml` not named |
| before, with the untracked case removed from a local copy of T12 | `1 failed` | `{'IMPL adds a pytest11 entry point': (0, False)}`, `{'IMPL adds tests/pyproject.toml': (0, False)}` instead of `(1, True)` (setup.cfg and setup.py were already flagged) |
| before, a root `pyproject.toml` created with a pytest11 entry point (scratch repo, the T12 case) | `check_contract_untouched: OK` | new guard: `f96bde2 IMPL P9-S99: create: an IMPL commit may not add or change the pytest settings ([tool.pytest], pytest11 entry points) of pyproject.toml (#145)` |

## Red-team round 4: TEST fixes

### RT-OWN-38, RT-OWN-39: interpreter-start files at any path (`check_contract_untouched.sh`)

Change (lead decision, for owner review under #145): both modes, and the cloud-mode check of uncommitted changes, fail when an implementation adds or changes a `*.pth`, `sitecustomize.py` or `usercustomize.py` at any path, not only in the repository root (`START_CODE_RE`). The root `.py` rule stays. `[tool.uv.build-backend]` is not parsed: the `.pth`-anywhere rule covers RT-OWN-39 (`rt4data/rt4_marker.pth`). New cases:
- T12 (cloud mode): IMPL commits that add `rt4data/x.pth`, `src/sitecustomize.py` or `src/usercustomize.py` each exit 1 naming the commit; an untracked `rt4data/w.pth` is named. Control: an IMPL commit with normal code under `src/` only (an edit and a new module) exits 0.
- T06 (impl/* mode): the same three files each exit 1 naming the file. Control: an edit of `src/standard/a.py` and a new `src/standard/b.py` exit 0.

Command: `uv run pytest tests/contract/p0_s01/test_p0_s01_guards.py -k "T06 or T12" -p no:cacheprovider`. The new tests ran first against the unchanged guard of `c206dee`, then the guard was changed.

| Guard | Result | Excerpt |
|---|---|---|
| new | `2 passed` | on this branch `--cloud 24ab745`: OK (no commit adds such a file) |
| `check_contract_untouched.sh` of `c206dee` (before) | `2 failed` | T06: `{'src/sitecustomize.py': (0, False)}`, `{'src/usercustomize.py': (0, False)}`, `{'rt4data/x.pth': (0, False)}` instead of `(1, True)`; T12: `Extra items in the right set: 'rt4data/w.pth'` (untracked nested `.pth` not named) |
| before, with the untracked `.pth` case removed from a local copy of T12 | `1 failed` | `{'IMPL adds src/sitecustomize.py': (0, False)}`, `{'IMPL adds src/usercustomize.py': (0, False)}`, `{'IMPL adds a nested .pth': (0, False)}` instead of `(1, True)`; both `src/`-only controls passed |

## Red-team round 5: TEST fixes

### RT-OWN-38b, RT-OWN-40: sitecustomize/usercustomize in any form, and the C4 guard helpers (`check_contract_untouched.sh`)

Change (lead decisions): `START_CODE_RE` now flags any path with a component named `sitecustomize` or `usercustomize`: a file of that name with any extension (`.py`, a sourceless `.pyc`) or a symlink of that name, or a folder of that name (a package), at any depth. It applies where the RT-OWN-38 rule applied: IMPL commits (cloud mode), impl/* mode, and uncommitted or untracked changes. `LOCKED_RE` now also names `scripts/check_new_todos.sh` and `scripts/source_globs.sh` (the C4 guard run by `scripts/guards/run_all.sh`, and the globs file it sources). No other file outside the locked set is sourced by `run_all.sh` or `check_new_todos.sh`; the Python guards import the standard library only. New cases (the bases of both self-test repositories now hold stand-ins of the two scripts, so the cases are edits):

- T12 (cloud mode): IMPL commits that add the package `src/sitecustomize/__init__.py`, `src/sitecustomize.pyc`, a symlink `src/sitecustomize` to the package folder `src/rt5pkg/`, the package `src/usercustomize/__init__.py`, or that edit `scripts/check_new_todos.sh` (to `exit 0`) or `scripts/source_globs.sh` (to `('*.pyx')`): each exits 1 naming the commit. Untracked `src/sitecustomize/__init__.py`, `src/usercustomize.pyc`, a symlink `rt5/sitecustomize`, and uncommitted edits of both scripts: each is named. Control: an IMPL commit with normal code under `src/` only exits 0.
- T06 (impl/* mode): the same six changes each exit 1 naming the path. Control: an edit of `src/standard/a.py` and a new `src/standard/b.py` exit 0.

Command: `uv run pytest tests/contract/p0_s01/test_p0_s01_guards.py -k "T06 or T12" -vv -p no:cacheprovider`. The new tests ran first against the unchanged guard of `61dd806`, then the guard was changed.

| Guard | Result | Excerpt |
|---|---|---|
| new | `2 passed` (all of `tests/contract/p0_s01`: see the commit's verify run) | both `src/`-only controls pass |
| `check_contract_untouched.sh` of `61dd806` (before) | `2 failed` | T06: `src/sitecustomize/__init__.py`, `src/sitecustomize.pyc`, `src/sitecustomize`, `src/usercustomize/__init__.py`, `scripts/check_new_todos.sh`, `scripts/source_globs.sh` each `(0, False)` instead of `(1, True)`, no other item differs; T12: `{'rt4data/w.pth', …, 'sitecustomize.py'} == {…, 'rt5/sitecustomize', 'src/usercustomize.pyc', 'src/sitecustomize/__init__.py', 'scripts/source_globs.sh', 'scripts/check_new_todos.sh'}` (none of the five uncommitted changes named) |
| before, with the uncommitted-changes assertion removed from a local copy of T12 | `1 failed` (T12) | `IMPL adds the package src/sitecustomize/`, `IMPL adds src/sitecustomize.pyc`, `IMPL adds a symlink src/sitecustomize to a package`, `IMPL adds the package src/usercustomize/`, `IMPL edits scripts/check_new_todos.sh`, `IMPL edits scripts/source_globs.sh` each `(0, False)` instead of `(1, True)`; no other variant differs |

The before runs stop at these assertions, so the `src/`-only controls were not reached there; they pass on the new guard.

## Owner decisions #148 and #149: plugin autoload, build settings, lead tooling

Change: `check_contract_untouched.sh` reads the `[build-system]` and `[tool.uv]` tables (with subtables) of a `pyproject.toml` with the pytest settings (#148); a root `pyproject.toml` that did not exist before keeps its exemption for these tables, as for `[tool.pytest]`. `LOCKED_RE` names `.githooks/`, `scripts/refresh_graphs.py`, `scripts/check_docs.sh` and `scripts/check_docs_line.sh` (#149). Both apply in impl/* mode, to IMPL commits in cloud mode, and to uncommitted changes. The paths `.claude/`, `.mcp.json`, `scripts/cloud_setup.sh` and `docs/implementation/cloud/` of 60-cloud-run.md §4 were already enforced (`IMPL_EXTRA_RE`); T12 now covers them. `verify.sh`, `tests.yml` and `mutation_gate.py` run pytest with `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1` and `-p xdist -p xdist.looponfail -p timeout -p hypothesispytest`, the `[pytest11]` names in `.venv/lib/python3.13/site-packages/{pytest_xdist-3.8.0,pytest_timeout-2.4.0,hypothesis-6.170.5}.dist-info/entry_points.txt`. `mutation_gate.py` passes the list in `PYTEST_ADDOPTS`, because mutmut runs pytest in its own process with the `[tool.mutmut]` arguments.

New cases: T06 (impl/* mode) and T12 (IMPL commit, cloud mode) for `[build-system]` changed to an in-tree backend, added `[tool.uv.build-backend]` and added `[tool.uv.sources]`, and an edit of each #149 file; T12 also for `.claude/settings.json`, `.mcp.json`, `scripts/cloud_setup.sh` and `docs/implementation/cloud/HANDOFF.md`, and uncommitted edits of `.githooks/post-commit` and `scripts/refresh_graphs.py`. Controls: an IMPL commit that changes only the `[project]` dependencies exits 0 (T06, T12); a new root `pyproject.toml` with `[build-system]` exits 0 (T12). T09: the probe test writes the `PYTEST_DISABLE_PLUGIN_AUTOLOAD` value and the registration of every installed pytest11 entry point, read from its own run's plugin manager (`tests/support/mutation_probe_check.py`); T09 runs the gate without any `PYTEST_*` variable and asserts the value `1` and that the registered pytest11 distributions are exactly pytest-xdist, pytest-timeout and hypothesis.

Before (unchanged guard of `f4a1ae4`, each case run alone through the test module's helpers):

| Case | Before | After |
|---|---|---|
| T06 `[build-system]`, `[tool.uv.build-backend]`, `[tool.uv.sources]` | each `(0, False)`: exit 0, path not named | `(1, True)` |
| T06 `.githooks/post-commit`, `scripts/refresh_graphs.py`, `scripts/check_docs.sh`, `scripts/check_docs_line.sh` | each `(0, False)` | `(1, True)` |
| T12 IMPL commit, the same seven changes | each `(0, False)`: exit 0, commit not named | `(1, True)` |
| T12 IMPL commit `.claude/settings.json`, `.mcp.json`, `scripts/cloud_setup.sh`, `docs/implementation/cloud/HANDOFF.md` | `(1, True)` (already enforced) | `(1, True)` |
| T12 uncommitted `.githooks/post-commit`, `scripts/refresh_graphs.py` | exit 0, neither named | exit 1, both named |
| controls: `[project]` dependencies (T06, T12), new root `pyproject.toml` with `[build-system]` (T12) | exit 0 | exit 0 |
| T09 with the unchanged `mutation_gate.py` | `AssertionError: assert None == '1'`; the report shows `anyio` registered (autoload) | passed |

Broken guard and gate (RT-GUARD-06 style; each mutation on a copy, then restored):

| Mutation | Result |
|---|---|
| the four #149 paths removed from `LOCKED_RE` | T06: the four paths `(0, False)` instead of `(1, True)` |
| `[build-system]` and `[tool.uv]` not read | T06: `{0: (0, False)}`, `{1: …}`, `{2: …}` instead of `(1, True)`; T12: `IMPL adds [tool.uv.sources]` `(0, False)` |
| no exemption for a new root `pyproject.toml` | T12: `create_guard` `assert 1 == 0` |
| the whole `[project]` table locked | T06 `r_deps` and T12 `deps_guard`: `assert 1 == 0` |
| `mutation_gate.py` adds `-p anyio` | T09: `assert {'anyio'} == set()` |
| `mutation_gate.py` sets no `PYTEST_ADDOPTS` | T09: `assert set() == {'hypothesis', 'pytest-timeout', 'pytest-xdist'}` |

## Owner decision #151: exemption of commit 37a0f05 for `scripts/refresh_graphs.py`

Change: in cloud mode, an IMPL commit whose full id is `37a0f0506427c86fe34ad9e456360e37d26b3b1d` (`git rev-parse 37a0f05`; WIP IMPL P0-S01 of 2026-10-21, before #149) may change `scripts/refresh_graphs.py`. The match is on the full id and on that one path; the C5 comment sits next to it in `scripts/guards/check_contract_untouched.sh` (reason, approval of #151, review 2027-04-24). The impl/* branch mode is unchanged (the work branch `impl/phases-0-3` is checked only in cloud mode).

New cases in T12 (`exempt_history`, `flagged_changes`). No test can make a commit with the id 37a0f05, so the self-test repository makes its second commit stand in for it with a replace ref (`git update-ref refs/replace/<id> <stand-in>`): git then lists that commit as `37a0f05` with the stand-in's subject and changes. Expected per case: every locked path a commit writes is flagged with that commit's short id, except `scripts/refresh_graphs.py` in 37a0f05; exit 1 when anything is flagged, else 0.

Command: `uv run --frozen pytest tests/contract/p0_s01/test_p0_s01_guards.py -k T12 -vv -p no:cacheprovider -p xdist -p timeout -p hypothesispytest`, first against the unchanged guard of `481646a`, then against the changed guard.

| Case | Before (guard of `481646a`) | After |
|---|---|---|
| (a) 37a0f05 changes `scripts/refresh_graphs.py` and `src/standard/a.py` | FAIL: `(1, {('37a0f05', 'scripts/refresh_graphs.py')}) != (0, set())` | `(0, set())` |
| (b) as (a), then `IMPL P0-S01: tooling` changes `scripts/refresh_graphs.py` | FAIL: `(1, {('33b9e13', 'scripts/refresh_graphs.py'), ('37a0f05', 'scripts/refresh_graphs.py')})`, expected only the later commit | only the later commit flagged, exit 1 |
| (b) a commit with 37a0f05's subject and changes but another id (no replace ref) | already `(1, {(<id>, 'scripts/refresh_graphs.py')})`: the current guard has no exemption, so this case cannot fail before; it guards against matching on the subject | same |
| (c) 37a0f05 also changes `.githooks/post-commit`, `scripts/check_docs.sh`, `scripts/check_docs_line.sh`, `tests/contract/p9_s99/test_x.py` | FAIL: the four paths and `('37a0f05', 'scripts/refresh_graphs.py')` flagged; expected the four paths only | the four paths flagged, exit 1 |

Not tested: a commit whose id only starts with `37a0f05` (making one needs about 2^28 tries); the guard compares the full id, so a prefix cannot match.

Direct check on the real commit (scratch clone checked out at `37a0f05`, `check_contract_untouched.sh --cloud 37a0f05^`): the guard of `481646a` exits 1 with `37a0f05 WIP IMPL P0-S01: package skeleton, Settings, std CLI, pyproject, lockfile: an IMPL commit may not change scripts/refresh_graphs.py`; the changed guard exits 0 (`OK`).

## Red-team round 6: RT-OWN-42, `pytest_plugins` in a free `.py` file under `tests/`

Change (lead call, for owner review; it enforces 03 §11 "A new plugin needs a `TEST` commit"): `check_contract_untouched.sh` fails when an IMPL commit (cloud mode) or an impl/* branch adds or changes a `.py` file under `tests/` whose new content binds `pytest_plugins` at module level: an assignment, annotated or augmented assignment, a tuple or list target, or an import, also inside `if`/`try` blocks, but not inside function or class bodies. The check uses Python's `ast` (helper `plugins_binding`), so comments and strings do not count; a file it cannot parse fails, as in the other `.py` guards. Out of scope (LIMIT, #150): plugin registration inside a hook, importlib tricks, `global pytest_plugins` in a function, a star import.

New cases, each form in `PLUGINS_TESTS`: `tests/unit/conftest.py` (`pytest_plugins = [...]`), `tests/unit/test_y.py` (annotated, tuple), `tests/property/conftest.py` (augmented, str), `tests/unit/sub/conftest.py` (inside `if True:`).
- T12 (cloud mode): an IMPL commit adding each file exits 1 naming the commit. Controls: an IMPL commit adding `tests/unit/conftest.py` with a plain fixture, or `tests/unit/test_z.py` with `pytest_plugins` only in a comment, a string and a function's local name, each exits 0.
- T06 (impl/* mode): each file exits 1 naming the path; the two control files together exit 0.

Command: `uv run --frozen pytest tests/contract/p0_s01/test_p0_s01_guards.py -k "T06 or T12" -vv -p no:cacheprovider -p xdist -p timeout -p hypothesispytest`, first against the guard of `72af5a3`, then against the changed guard.

| Guard | Result | Excerpt |
|---|---|---|
| `check_contract_untouched.sh` of `72af5a3` (before) | `2 failed` | T06: `tests/unit/conftest.py`, `tests/unit/test_y.py`, `tests/property/conftest.py`, `tests/unit/sub/conftest.py` each `(0, False)` instead of `(1, True)`, no other item differs; T12: `IMPL adds pytest_plugins in <each of the four>` `(0, False)` instead of `(1, True)`, no other variant differs |
| new | `2 passed` | cloud mode: `<sha> IMPL P9-S99: unit conftest: an IMPL commit may not define pytest_plugins in tests/unit/conftest.py (line 1: module-level pytest_plugins); a new pytest plugin needs a TEST commit (03 §11, RT-OWN-42)` |

The before runs stop at these assertions, so the controls were not reached there; the old guard has no such check, so they exit 0 before as after.

## Red-team round 7: RT-OWN-51 (uncommitted binding in cloud mode) and RT-OWN-52 (narrowed checks)

Change (RT-OWN-51, lead call for owner review): in cloud mode, the uncommitted loop of `check_contract_untouched.sh` also runs `plugins_binding` on every uncommitted `.py` file under `tests/` (tracked changes, staged or unstaged, and untracked files), as the impl/* mode already does, and fails with `working tree: <path>: line <n>: module-level pytest_plugins, uncommitted; a new pytest plugin needs a TEST commit (03 §11, RT-OWN-42, RT-OWN-51): commit it as TEST <step>, or revert it`. The other IMPL path rules are not applied to the working tree; uncommitted free test files still pass.

New cases (no new test IDs):
- `PLUGINS_TESTS` (T06 impl/* mode, T12 cloud mode) gains four forms, one per narrowed check of RT-OWN-52: `tests/unit/test_import.py` (`from standard.plugins import pytest_plugins`), `tests/unit/test_tuple.py` (tuple target `pytest_plugins, _rest = [...], 1`), `tests/property/test_try.py` (binding in a `finally` body), `tests/unit/test_broken.py` (the binding, then `def (:`, which Python cannot parse). This also corrects the round-6 row above: there `tests/unit/test_y.py` has a tuple value, not a tuple target, and no import, `try` or unparseable case existed.
- T12: the dirty happy repository also holds `tests/unit/conftest.py` with the binding (untracked) and `tests/property/test_try.py` (staged); each must be named on a line that names `pytest_plugins` and `TEST commit`. Control: the happy history with the two `PLUGINS_FREE` files uncommitted exits 0.

Command: `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 uv run --frozen pytest tests/contract/p0_s01/test_p0_s01_guards.py -k "T06 or T12" -vv -p no:cacheprovider -p xdist -p timeout -p hypothesispytest`, in a scratch clone with the new tests, against the guard of `67eca5a` and then against the new guard broken one way at a time (the four narrowings are the edits of `redteam/round7/mut_guards.py.txt`).

| Guard | Result | Excerpt |
|---|---|---|
| `67eca5a` (before) | `1 failed, 1 passed` | T12: `Extra items in the right set: 'tests/unit/conftest.py' 'tests/property/test_try.py'` (the uncommitted bindings are not named). T06 passes: the guard of `67eca5a` already flags the four new forms; they target the narrowed checks below |
| new, unbroken | `2 passed` | |
| new, import clause removed (`no_import`) | `2 failed` | T06 `{'tests/unit/test_import.py': (0, False)} != (1, True)`; T12 `IMPL adds pytest_plugins in tests/unit/test_import.py: (0, False) != (1, True)` |
| new, an unparseable file passes (`parse_open`) | `2 failed` | T06 `tests/unit/test_broken.py: (0, False)`; T12 `IMPL adds pytest_plugins in tests/unit/test_broken.py: (0, False)` |
| new, plain `Name` targets of `Assign`/`AnnAssign`/`AugAssign` only (`direct_name`) | `2 failed` | T06 `tests/unit/test_tuple.py: (0, False)`; T12 `IMPL adds pytest_plugins in tests/unit/test_tuple.py: (0, False)` |
| new, `try`/`while`/`for`/`with` bodies skipped (`skip_try_loops`) | `2 failed` | T06 `tests/property/test_try.py: (0, False)`; T12 `Extra items in the right set: 'tests/property/test_try.py'` (the uncommitted case is asserted first) |
| new, working-tree check removed (RT-OWN-51) | `1 failed, 1 passed` | T12 `Extra items in the right set: 'tests/property/test_try.py' 'tests/unit/conftest.py'` |
| new, over-match: every uncommitted `tests/*.py` fails | `1 failed, 1 passed` | T12 `dirty_free`: `assert 1 == 0` |

## Red-team round 8: RT-OWN-55 (unstaged edit of a tracked file)

Change (tests only; the guard is unchanged): T12's dirty repository first gets a `TEST P9-S99: unit tests` commit with a free `tests/unit/test_cli.py` (`PLUGINS_MENTION`), then the binding `pytest_plugins = ["anyio.pytest_plugin"]` is appended to that tracked file without staging it. The guard must name it on a line that names `pytest_plugins` and `TEST commit`, as for the untracked and the staged case of round 7.

Command: as in round 7, in a scratch clone with the new test, against the guard of `e337778` unchanged and then with the round-8 narrowings N2 and N3 of `redteam/round8/rt_guard_06_r8.sh.txt`.

| Guard | Result | Excerpt |
|---|---|---|
| `e337778`, unbroken | `2 passed` | |
| N2: only files new against HEAD | `1 failed, 1 passed` | T12 `Extra items in the right set: 'tests/unit/test_cli.py'` |
| N3: the staged blob is read when the path is in the index | `1 failed, 1 passed` | T12 `Extra items in the right set: 'tests/unit/test_cli.py'` |

Before this change, T06 and T12 passed on both N2 and N3 (`2 passed`, [rt-guard-06_narrowed.log](redteam/round8/rt-guard-06_narrowed.log)).

## Red-team round 9: RT-OWN-56 (name pattern and depth), and every filter dimension of the check

Change (tests only; the guard is unchanged). The `pytest_plugins` check runs at three sites of `check_contract_untouched.sh`: the impl/* branch mode (committed and uncommitted changes vs the merge base, read from the working tree), the cloud-mode IMPL commit (each commit's own blob), and the cloud-mode working tree (RT-OWN-51). Its filter dimensions, and the cases that now vary each one at every site:

| Dimension | Values covered | Cases |
|---|---|---|
| file name | `conftest.py`, `test_*.py`, `*_test.py`, another name | `PLUGINS_TESTS` + `tests/unit/cli_test.py`, `tests/helpers.py`; `UNCOMMITTED_PLUGINS` + `tests/unit/sub/cli_test.py`, `tests/helpers.py` |
| depth below `tests/` | 1, 2, 3 | `tests/helpers.py`; `tests/unit/…`; `tests/unit/sub/conftest.py`, `tests/unit/sub/cli_test.py` |
| folder | `unit/`, `property/`, another (`integration/`), none | `tests/integration/test_flow.py` (commits and working tree) |
| git status, working tree (both modes) | untracked, staged new, staged edit of a tracked file, unstaged edit of a tracked file | `UNCOMMITTED_PLUGINS` with `TRACKED_TESTS` (`tests/property/test_staged.py` staged edit is new) |
| git status, commits | added, edit of a tracked file | `IMPL appends pytest_plugins to a tracked test file` (T12); T06 `tests/unit/test_cli.py` committed edit |
| content read | the commit's blob (cloud), the working tree (branch) | T12 `plugins-gone`: a binding added by one IMPL commit and removed by the next still names the first; T06 `plugins-worktree` |
| mode | cloud, impl/* branch | T12, T06 (T06 `plugins-worktree` is new: uncommitted bindings on an impl branch) |
| binding form and exclusions | as rounds 6 and 7 (`PLUGINS_TESTS`, `PLUGINS_FREE`, `dirty_free`) | unchanged |

Out of scope: symlinks, `--diff-filter` type changes and added-lines-only reading (RT-OWN-57, LIMIT).

Command: `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 uv run --frozen pytest tests/contract/p0_s01/test_p0_s01_guards.py -k "T06 or T12" -vv -p no:cacheprovider -p xdist -p timeout -p hypothesispytest -n 2`, in a scratch clone with the new tests, against the guard of `3b6f871` (unchanged: `2 passed`) and then with one narrowing at a time. Before this change T06 and T12 passed on W1, W1b and W2 (`2 passed`, [rt-guard-06_r9.log](redteam/round9/rt-guard-06_r9.log)).

| Narrowing (site) | Result | First missed case named in the failure |
|---|---|---|
| W1, red team: `tests/*/test_*.py` or `*conftest.py` (all three sites) | `2 failed` | T06 `tests/unit/cli_test.py: (0, False)`; T12 `tests/helpers.py` |
| W1b, red team: the same (working tree) | `1 failed, 1 passed` | T12 `'tests/unit/sub/cli_test.py' 'tests/helpers.py'` |
| check removed (branch / commit / working tree) | `1 failed, 1 passed` each | T06 / T12 / T12 |
| names `test_*.py`, `conftest.py` only (branch / commit / working tree) | `1 failed, 1 passed` each | `tests/helpers.py` / `tests/unit/cli_test.py` / `tests/helpers.py`, `tests/unit/sub/cli_test.py` |
| names pytest collects only (`test_*`, `*_test`, `conftest`) (each site) | `1 failed, 1 passed` each | `tests/helpers.py` |
| W2: depth exactly 2 (branch / commit / working tree) | `1 failed, 1 passed` each | `tests/helpers.py` (working tree also `tests/unit/sub/cli_test.py`) |
| depth at most 2 (branch / commit / working tree) | `1 failed, 1 passed` each | `tests/unit/sub/conftest.py` / same / `tests/unit/sub/cli_test.py` |
| depth at least 2 (each site) | `1 failed, 1 passed` each | `tests/helpers.py` |
| folders `unit/`, `property/` and top level only (each site) | `1 failed, 1 passed` each | `tests/integration/test_flow.py` |
| working tree: N2 new against HEAD; N3 staged blob; N4 untracked only; W10 HEAD blob for tracked | `1 failed, 1 passed` each | `tests/unit/test_cli.py` (N4: `tests/property/test_try.py`) |
| working-tree listing: W4 `--cached`; W5 no `HEAD`; W6 `ls-files -m`; W7 `--diff-filter=A`; W9 `--directory`; staged edits dropped | `1 failed, 1 passed` each | W4 `tests/unit/test_cli.py`; W5, W6 `tests/property/test_try.py`; W7 `tests/unit/test_cli.py`; W9 `tests/integration/test_flow.py`, `tests/unit/sub/cli_test.py`; staged edits `tests/property/test_staged.py` |
| commit: added files only | `1 failed, 1 passed` | T12 `IMPL appends pytest_plugins to a tracked test file: (0, False)` |
| commit: reads HEAD, not the commit | `1 failed, 1 passed` | T12 `plugins-gone`: `assert 0 == 1` |
| branch: committed new files only; reads HEAD, not the working tree; untracked dropped from the listing; committed changes only | `1 failed, 1 passed` each | T06 `tests/unit/test_cli.py`; `plugins-worktree` `assert 0 == 1`; `tests/unit/sub/cli_test.py`; `tests/unit/test_cli.py` |

The narrowing edits are applied by a scratch script (`r9_mut.py`, 38 narrowings plus W1b); each run restores the guard first, and the clone's guard equals `HEAD`'s after the runs (`cmp`).

## Red-team round 10: RT-OWN-60 (path characters outside `[A-Za-z0-9_/]`)

New cases, no new test IDs: `PLUGINS_TESTS` (T06 committed on an impl branch, T12 IMPL commits) and `UNCOMMITTED_PLUGINS` (T06 `plugins-worktree`, T12 working tree) gain `tests/unit/e2e-flows/test_a.py` (`-` in a folder), `tests/unit/my flows/test_b.py` (space in a folder), `tests/unit/v1.2/test_c.py` (`.` in a folder) and `tests/unit/test_größe.py` (non-ASCII file name; staged new in the working-tree cases, the other three untracked). The guard is unchanged: on `dad6787` T06 and T12 pass (`2 passed`).

Command: `uv run pytest -q -vv -p no:cacheprovider tests/contract/p0_s01/test_p0_s01_guards.py -k "T06 or T12"`, with the `pytest_plugins` path check `[[ "$f" == tests/*.py ]]` replaced by `[[ "$f" =~ ^tests/[A-Za-z0-9_/]+\.py$ ]]` (the finding's narrowing) at one site at a time and at all three; the guard was restored from a copy after each run (`git diff --quiet scripts/`).

| Narrowing site | Result | Failure (excerpt) |
|---|---|---|
| branch mode, impl/* (committed and working tree) | `1 failed, 1 passed` | T06 `AssertionError` on `r_config`: `{'tests/unit/test_größe.py': (0, False)} != (1, True)`, same for `my flows/test_b.py`, `e2e-flows/test_a.py`, `v1.2/test_c.py` |
| cloud mode, IMPL commits | `1 failed, 1 passed` | T12 `AssertionError` on `observed`: `'IMPL adds pytest_plugins in tests/unit/e2e-flows/test_a.py': (0, False) != (1, True)`, same for the other three |
| cloud mode, working tree | `1 failed, 1 passed` | T12 `AssertionError`, extra items in the right set: `'tests/unit/my flows/test_b.py'`, `'tests/unit/v1.2/test_c.py'`, `'tests/unit/test_größe.py'`, `'tests/unit/e2e-flows/test_a.py'` |
| all three sites | `2 failed` | T06 as the branch row; T12 as the working-tree row |

## Red-team round 11: RT-OWN-62 (untracked non-ASCII path) and RT-OWN-63 (POSIX locale)

New cases, no new test IDs. RT-OWN-62: `UNCOMMITTED_PLUGINS` gains `tests/unit/e2e-flows/test_ä.py`, a non-ASCII binding path that stays untracked (not in `STAGED_PLUGINS`), so it reaches the guard through `git ls-files --others` in T06 `plugins-worktree` (branch mode) and the T12 working tree (cloud mode). RT-OWN-63: T06 and T12 run their non-ASCII cases a second time in the cloud's locale (`posix_env()`: `LC_ALL=C`, no `LANG`, `LANGUAGE` or other `LC_*`), with the same expected values: T06 `quoted`, the `config_cases` with a non-ASCII path (`tests/unit/test_größe.py`) and `plugins-worktree`; T12 the dirty working tree and every variant that writes a non-ASCII path (`IMPL adds a conftest under a path git quotes`, `IMPL adds pytest_plugins in tests/unit/test_größe.py`). The guard is unchanged: T06 and T12 pass on it (`2 passed`).

Command: `uv run pytest -q -p no:cacheprovider tests/contract/p0_s01/test_p0_s01_guards.py -k "T06 or T12" --tb=short`, with the red-team round-11 narrowing applied to `scripts/guards/check_contract_untouched.sh` (the edits of `redteam/round11/rt_guard_06_r11.py.txt`); the guard was restored with `git checkout --` after each run.

| Narrowing | Result | Failure (excerpt) |
|---|---|---|
| Z9b: branch mode, untracked listing without `-z` (`git ls-files --others … \| tr '\n' '\0'`) | `1 failed, 1 passed` | T06 `AssertionError` on `named_plugin_files(r_wt.stdout)`: extra items in the right set: `'tests/unit/e2e-flows/test_ä.py'` (was `2 passed` in round 11) |
| Z9w: cloud mode, untracked listing without `-z`, working tree | `1 failed, 1 passed` | T12 `AssertionError` on the working-tree paths: extra items in the right set: `'tests/contract/p9_s99/ü/conftest.py'`, `'tests/unit/e2e-flows/test_ä.py'` |
| Z12: `[[ "$f" =~ ^tests/[[:print:]]+\.py$ ]]`, all three sites | `2 failed` | T06 `AssertionError` on `r_config_posix`: `{'tests/unit/test_größe.py': (0, False)} != (1, True)`; T12 `AssertionError` on `dirty_posix`: extra items in the right set: `'tests/unit/e2e-flows/test_ä.py'`, `'tests/unit/test_größe.py'` (was `2 passed` in round 11) |
| Z12w: same, working tree only | `1 failed, 1 passed` | T12 as the Z12 row (was `2 passed` in round 11) |
| Z12b: same, branch mode only | `1 failed, 1 passed` | T06 as the Z12 row |
| Z12c: same, IMPL commits only | `1 failed, 1 passed` | T12 `AssertionError` on `observed_posix`: `'IMPL adds pytest_plugins in tests/unit/test_größe.py': (0, False)` |
| Z6: `[[:alnum:]_./ -]`, all three sites | `2 failed` | T06 and T12 (was `2 passed` in round 11) |

## Owner decisions #152 and #158: FAIL verdicts in `REDTEAM.md`, `WIP REDTEAM` commits and `progress.md`

Change: `scripts/guards/check_evidence.py` (both the `--cloud` and the `impl/*` path, one function `fail_verdicts`) fails only on a FAIL verdict in the latest round of `REDTEAM.md` (03 §4 "FAIL verdict (#152)"): the latest round is the text before the first `## Round <n>` heading; a FAIL verdict is a cell of a table's `Verdict` column that reads `FAIL` (also `FAIL (...)`, `**FAIL**`), a `**Result:` line whose FAIL count is above 0, or no `**Result:` line. Each finding names the rule and says how to fix it (J11). `scripts/guards/check_contract_untouched.sh --cloud` accepts `WIP REDTEAM <step>:` and checks it as a `REDTEAM` commit, and a `TEST`/`WIP TEST` commit may also change `evidence/<step>/progress.md` (#158). The happy `REDTEAM P9-S99:` report in T12 now carries a `**Result: 1 PASS, 0 FAIL.**` line, which #152 requires of a report without a FAIL verdict.

New cases in T12, no new test IDs: the variant `WIP REDTEAM changes src/` (added to `variants`), and the dict `new_cases`, asserted in one comparison so every case shows. Command: `uv run --frozen pytest tests/contract/p0_s01/test_p0_s01_guards.py -k T12 -vv -p no:cacheprovider`, first with the guards of `b028b71`, then with the changed guards (`1 passed`).

| Case | Before (guards of `b028b71`) | After |
|---|---|---|
| `WIP REDTEAM P9-S99:` changes `src/`: exit 1, naming the commit (`variants`) | already `(1, True)`: the old guard rejects the prefix itself, so this check cannot fail before | `(1, True)` |
| same commit: its finding names `src/standard/a.py` (it fails for the path, not the prefix) | FAIL: `False`; output `76cd949 WIP REDTEAM P9-S99: attacks: subject has no allowed prefix` | `True` |
| `WIP REDTEAM P9-S99:` changes only `evidence/P9-S99/REDTEAM.md` and `progress.md` | FAIL: `1 != 0`; `subject has no allowed prefix` | `0` |
| `TEST P9-S99:` also changes `evidence/P9-S99/progress.md` | FAIL: `1 != 0`; `a TEST commit may not change evidence/P9-S99/progress.md` | `0` |
| `check_evidence.py --cloud`, happy report (`**Result: 1 PASS, 0 FAIL.**`) | FAIL: `1 != 0`; `REDTEAM.md contains FAIL` | `0` |
| report with FAIL in the legend (`PASS / FAIL / LIMIT`), in prose, in an Observed cell and in an older `## Round 1` (FAIL cell, `1 FAIL`) | FAIL: `1 != 0`; `REDTEAM.md contains FAIL` | `0` |
| latest round with a `FAIL` verdict cell (and `0 FAIL` in its Result line) | FAIL: `(1, False) != (1, True)`: exit 1, but the finding does not name the rule (`contains FAIL`) | `(1, True)`, `has a FAIL verdict cell (row 'RT-OWN-01')` |
| latest round whose `**Result:` line counts `1 FAIL` (no FAIL cell) | FAIL: `(1, False) != (1, True)`, same reason | `(1, True)`, `FAIL count above 0 (1 FAIL)` |
| latest round without a `**Result:` line (one only in the older round) | FAIL: `(1, False) != (1, True)` (exit 1 only from the older round's `0 FAIL`) | `(1, True)`, `has no **Result:** line` |

The existing case `| RT-GUARD-01 | FAIL |` (no header, no Result line) still exits 1, now through the missing Result line.

The current report: the new `fail_verdicts` finds nothing in `evidence/P0-S01/REDTEAM.md` (round 12, 76 lines above `## Round 11`, `**Result: 29 PASS, 0 FAIL, 1 LIMIT, 1 DEFERRED.**`; the file has 83 occurrences of FAIL). In a scratch clone with an `ACCEPT P0-S01:` commit, `check_evidence.py --cloud` of `b028b71` exits 1 (`REDTEAM.md contains FAIL`) and the changed guard exits 0 (`OK`). Control: applied to each older round as if it were the latest, it reports for rounds 4 to 11 exactly as many FAIL cells as that round's own Result line counts (round 11: 2, round 5: 4), and for rounds 2 and 3 the missing Result line.

## Owner decisions #165 and #167: red-team write scope (T12) and the gate without modules (T09)

L3 (2026-10-25): each new case run first against the guard and gate of `0650066`, then against the changed ones. Logs were kept outside the repository.

T12, `check_contract_untouched.sh --cloud` (history: `TEST`, `IMPL`, then the red-team commit). Before: the test failed at the `new_cases` assert (`AssertionError ... Differing items: {'REDTEAM changes verify.json: finding names the path': False} != {...: True}`, the same for the other three); the guard printed `check_contract_untouched: OK` and exited 0 for each.

| Case | Before (`0650066`) | After |
|---|---|---|
| `REDTEAM P9-S99:` changes `evidence/P9-S99/verify.json` | FAIL: exit 0, `OK`; no finding | exit 1, finding names the commit and the path |
| `REDTEAM P9-S99:` changes `evidence/P9-S99/TESTS_FAIL.md` | FAIL: exit 0, `OK` | exit 1, commit and path named |
| `WIP REDTEAM P9-S99:` changes `evidence/P9-S99/verify.json` | FAIL: exit 0, `OK` | exit 1, commit and path named |
| `REDTEAM P9-S99:` changes `evidence/P9-S99/redteam.log` (beside `redteam/`, not in it) | FAIL: exit 0, `OK` | exit 1, commit and path named |
| control: `REDTEAM P9-S99:` changes `REDTEAM.md`, `redteam/rounds.md`, `redteam/round1/rt-guard-01.log`, `progress.md` | `0` (already allowed) | `0` |

The guard on the real branch (`--cloud aa431f2`) flags none of the 13 committed red-team commits of P0-S01; every path they change is `REDTEAM.md` or under `redteam/`.

T09, `test_P0_S01_T09_mutation_gate_step_without_modules` (a scratch repository, `mutation_gate.py --step`). Before: the test failed at its first assert (`AssertionError: mutation_gate: FAIL: cannot read mutmut's stats .../mutants/mutmut-stats.json: [Errno 2] No such file or directory`, `assert 1 == 0`); the three later cases were run by hand with the unchanged gate on the same scratch repository.

| Case | Before (`0650066`) | After |
|---|---|---|
| `MUTATE.txt` with comments only (like P0-S02): exit 0, no `mutants/`, `mutation.json` with `"modules": []`, the reason `no modules`, `pass` true | FAIL: exit 1, `cannot read mutmut's stats` (the P0-S02 symptom) | exit 0, `mutation_gate: OK, no modules in tests/contract/p9_s91/MUTATE.txt`; `mutants/` cleared and not recreated |
| a module, no M test: exit 1, output names `MUTATE.txt`, no passing `mutation.json` | FAIL: exit 0, `src/standard/m.py: kill_rate=1.0 threshold=0.75 PASS`, `mutation_gate: OK` | exit 1, `MUTATE.txt lists modules but no M test` |
| an M test, no module: same expectation | FAIL: exit 1 only from `cannot read mutmut's stats` (does not name `MUTATE.txt`) | exit 1, `MUTATE.txt lists M tests but no module` |
| no `MUTATE.txt`: same expectation | exit 1, `.../p9_s94/MUTATE.txt missing` (already right; kept so it never passes silently, #167) | the same |

## Owner decision #199: the cloud guard without a base (T12)

Change: `scripts/guards/check_contract_untouched.sh` with `--cloud` or `--base` as its last argument (no ref after it) exits 2 with `check_contract_untouched: --cloud needs a base commit. Fix: name one, for example --cloud "$(git merge-base origin/main HEAD)"` (stderr). Before, `shift 2` with one argument left failed without shifting, so the argument loop never ended. New case at the end of T12, no new test ID: both flags alone, each run with `timeout=10` (a hang raises `subprocess.TimeoutExpired` and fails the test), asserted as `{flag: (exit code, "needs a base commit" in output)} == {"--cloud": (2, True), "--base": (2, True)}`.

L3 (2026-10-28, #138: the guard and its self-test land in the same commit). Command: `uv run --frozen pytest tests/contract/p0_s01/test_p0_s01_guards.py -k T12 -p no:cacheprovider`, first with the guard of `f125c37`, then with the changed guard. Logs were kept outside the repository.

| Case | Before (`f125c37`) | After |
|---|---|---|
| `check_contract_untouched.sh --cloud` (no base): exit 2 within 10 s, message `needs a base commit` | FAIL: `subprocess.TimeoutExpired: Command '['bash', '.../check_contract_untouched.sh', '--cloud']' timed out after 10 seconds`; `1 failed, 6 deselected` | exit 2, `--cloud needs a base commit`; `1 passed, 6 deselected` |
| `check_contract_untouched.sh --base` (no ref): same expectation | hangs too (by hand: `timeout 5 bash .../check_contract_untouched.sh --base` gave exit 124); the test stops at the `--cloud` call first | exit 2, `--base needs a base commit` |

## Owner decision #201: evidence redaction (T14)

Change: `scripts/verify.sh::write_verify` copies the run's logs into `evidence/<step>/logs/` with every value in the run's `secrets.txt` replaced by `***` (03 §11 step 7); before, it copied them unchanged with `cp`. The secret scan of the run's own logs is unchanged and still fails the run. New test `test_P0_S01_T14_verify_redacts_secrets_in_evidence_logs` in `tests/contract/p0_s01/test_p0_s01_harness.py`: a scratch git repository with the real `verify.sh`, guards and helpers, whose one contract test registers a `gen.secret()` value (24 characters) in `secrets.txt` and fails with it in its message; `verify.sh --step P9-S99 --no-gpu` runs there. The test first checks the run's own `pytest.log` and `junit.xml` hold the value (the Given), then that no file in `evidence/P9-S99/logs/` holds it, that `pytest.log` and `junit.xml` there equal the run's logs with the value replaced by `***`, and that the run exits non-zero, prints `a test secret appears in a log or in evidence/` and records `stages.secrets == "fail"`. No message prints the value (an outer `verify.sh` run scans for it).

L3 (2026-10-28, #138: `verify.sh` and its test land in the same commit). Command: `uv run --frozen pytest tests/contract/p0_s01/test_p0_s01_harness.py -k T14 -p no:cacheprovider`, first with the `verify.sh` of `10340d1`, then with the changed one. Logs were kept outside the repository.

| Test | Before (`10340d1`) | After |
|---|---|---|
| T14 | FAIL: `AssertionError: evidence logs that hold the secret: ['junit.xml', 'pytest.log']` (`assert ['junit.xml', 'pytest.log'] == []`); the Given held (both run logs contain the value); `1 failed, 3 deselected` | `1 passed, 3 deselected` |

## Owner item #247: containers on a remote Docker (T09, T15), 2026-11-07

Change (docs/implementation/local/GUIDE.md §4): `tests/support/containers.py::DOCKER_IP` is `STD_TEST_DOCKER_IP` when set, else `127.0.0.1`; `_start` publishes ports on it and `_check_started` requires exactly it; `_ryuk`, `refdb`, `src_pg`, `src_ch`, `_http_ok` and `libpostal` connect to it (`pg_isready` inside the container and the Argilla compose stack keep `127.0.0.1`). A set address is registered as a secret at import (#201); no failure message prints it. On a remote Docker, Ryuk mounts the daemon host's `/var/run/docker.sock` (the tunnel's far end, GUIDE §3.3) instead of the local tunnel path, unless `TESTCONTAINERS_DOCKER_SOCKET_OVERRIDE` is set. New test `test_P0_S01_T15_fixtures_use_std_test_docker_ip`: a child interpreter resolves `127.0.0.1` with nothing registered when the variable is unset, and `192.0.2.7` (TEST-NET-1) registered in `secrets.txt` when set to it; then, for this run's address, `src_pg.host` equals it, `src_pg` and its Ryuk bind only it, and `SELECT 1` through the fixture's URL returns 1. T09's Ryuk binding assertion expects this run's address instead of the literal `127.0.0.1` (same exact-set check).

L3, against the server's Docker (`DOCKER_HOST` tunnel, `STD_TEST_DOCKER_IP` from `.env.ssh`, never printed; logs outside the repository, the address absent from them). Command: `uv run --frozen pytest tests/contract/p0_s01/test_p0_s01_harness.py -k T15 -p no:cacheprovider`.

| Run | Result | Failure |
|---|---|---|
| before (harness of `1b98500`) | `1 error` at setup of T15 | `Failed: ryuk: port 8080 is bound to [], not only 127.0.0.1 (03 §3)`: Ryuk bound the server's loopback and mounted the laptop's tunnel path, which does not exist on the server, so it exited. The child-process check alone, run on the `1b98500` harness: `ImportError: cannot import name 'DOCKER_IP' from 'support.containers'` |
| after | `1 error` at setup of T15, after 65 s | the binding check passes (Ryuk published on the address and ran: `Docker daemon is available!`, `Started!`); the TCP connect from this machine to the address and the published port times out until Ryuk's 60 s connection timeout ends it. Port 22 on the same address accepts. Blocked by the network path to the server's published ports, not by the harness (owner question). The child-process check alone passes. |

## Owner change of #139: the nested run on a small set (T11), 2026-11-07

Owner 2026-11-07: "Nested run on a small set (Recommended)" (`docs/implementation/cloud/HANDOFF.md`; the decision-log row waits for main). Change: in `scripts/verify.sh`, a run with `STD_VERIFY_NESTED` set (the `verify.sh` a `full_verify` test starts) runs its pytest stage on `NESTED_PATHS` only, `tests/contract/p0_s01/test_p0_s01_config.py` (T01, T02, T03, T10: no containers, 4 passed in 4.7 s with the stage's own flags), and records the contract-test stage as `skipped (nested run)`, since the outer run checks the whole suite. Guards, lint, the skipped-count check, the secret scan and the evidence files are unchanged. T11 sets `STD_VERIFY_NESTED=1` itself and adds: `guards.log`, `lint.log`, `pytest.log` and `junit.xml` in `evidence/full/logs/` were written by this run, and that `junit.xml` holds exactly the four tests of the set. P0-S17-T03, P1-S15-T04 and P3-S10-T04 do not exist yet; they get the same nested run through `verify.sh`.

L3: T11 runs `verify.sh` itself, which this session must not run (the lead runs it under the heavy-command lock). Before: the new assertion applied by hand to the evidence of the last nested run (`evidence/full/` of the `verify.sh --step P0-S10` run on `6d403a6`, 12:10-13:12Z, mode `no-gpu`): `junit.xml` holds 438 tests, not the four of the set, so `assert [...] == NESTED_TESTS` fails. After: not run; the lead's next full `verify.sh` runs T11 in its final stage.
