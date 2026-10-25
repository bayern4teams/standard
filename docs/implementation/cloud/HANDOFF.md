# Cloud run handoff: the only memory that survives a session

The lead overwrites this file in every `LEAD` and `ACCEPT` commit. A fresh session reads it first, then [60-cloud-run.md](../60-cloud-run.md). Git is the memory; a session's context is not.

**Lock:** 2026-10-25T08:10:29Z · **Autonomy:** unattended-through-phase-3 · **Last heartbeat:** 2026-10-25T08:10:29Z

Lock protocol: a session sets `Lock: <ISO time>`, pushes it, and refreshes it in every commit; a lock older than 75 minutes is stale. `Autonomy` is `off`, `dryrun` (a tick only records what works, [SUPERVISOR.md](SUPERVISOR.md) step 1b) or `unattended-through-phase-3`. Only the owner changes it.

**Branch:** `impl/phases-0-3` · **Current phase:** 0 (P0-S01: red-team round 12 passed; owner answer #152 to apply, then ACCEPT) · **Argilla in cloud:** not checked yet (P0-S02, #133)

## Steps

States (60-cloud-run.md §6): `todo` · `in-progress` · `cloud-accepted` · `cloud-accepted, deferred` · `cloud-accepted, owner-review` (#154) · `blocked-owner`.

| step | title | state | last commit | lead verdict |
|---|---|---|---|---|
| P2-S01 | Schema | todo | | |
| P2-S02 | Model client, System-One adapter, retries, queue (D28, models.md §7, #66, #107) | todo | | |
| P2-S03 | Tier 1 lexical retrieval (S1, D32, #88) | todo | | |
| P2-S04 | Embedding index and vector retrieval (D32, #89) | todo | | |
| P2-S05 | Reranking and the k cut (D25, #61) | todo | | |
| P2-S06 | Tier 2 and tier 3 (D25, D26, D27, #59, #60, #62, #63) | todo | | |
| P2-S07 | Review queue, bulk confirm, alias growth, new entities, relation suggestions (D29, #8, #15, #70, #114, #120, #129) | todo | | |
| P2-S08 | Phase commands and orchestration (#130) | todo | | |
| P2-S09 | Benchmark harness (D30, #75–#87; ground-truth-guide.md §8) | todo | | |
| P2-S10 | Owner approval → policy (D30a, #86) | todo | | |
| P2-S11 | Phase-2 exit (X2.1, X2.2) | todo | | |
| P1-S01 | Schema (migration `stdwork/0003_bindings_values.sql`) | todo | | |
| P1-S02 | Distinct-value streaming and multi-value splitting (D9, D12, D15) | todo | | |
| P1-S03 | Column-type detection and confirmation (D8, #27) | todo | | |
| P1-S04 | Write modes and column actions (D16, D19, #47, #128) | todo | | |
| P1-S05 | Tier-0 matcher (D25, D26, D11, #8, #9, #11, #12, #13, #115, #120, #121) | todo | | |
| P1-S06 | `std run` with tier 0 and mapping history (X1.1) | todo | | |
| P1-S07 | Invalid values and recovery suggestions (D10, #28, #121) | todo | | |
| P1-S08 | DDL scripts and own DDL (D14, D15, D19, #37, #117, #119, #126) | todo | | |
| P1-S09 | PostgreSQL chunked write-back (D14, D15, D18 basis, #31, #119) | todo | | |
| P1-S10 | Undo (X1.2) | todo | | |
| P1-S11 | In-place correction (D16, D17, #33, #35, #42–#45, #128) | todo | | |
| P1-S12 | ClickHouse map refresh (D14, #40, #117, #126) | todo | | |
| P1-S13 | Argilla adapter, hardening, XSS attack (#70, #80, #105) | todo | | |
| P1-S14 | 5% audit, Clopper-Pearson, pause and resume (D5, D29, #68, #69, #118, #127) | todo | | |
| P1-S15 | Phase-1 exit and read-only acceptance | todo | | |
| P3-S01 | Daily check job (D23, #52, #53) | todo | | |
| P3-S02 | Release diff (D23, #17) | todo | | |
| P3-S03 | Impact analysis (D23, #17) | todo | | |
| P3-S04 | Apply (X3.1) | todo | | |
| P3-S05 | Merges (D33, #18) | todo | | |
| P3-S06 | Splits (D33, #18) | todo | | |
| P3-S07 | Propagation (D18, #41) and point in time (D33, #19) | todo | | |
| P3-S08 | Nightly orphan check (D20a) | todo | | |
| P3-S09 | Backups and restore test (D20a, #122) | todo | | |
| P3-S10 | Phase-3 exit | todo | | |
| P0-S01 | Repository bootstrap, test harness, guards, CI | in-progress | 763798b | Red-team round 7 (93839a0) on c7193b8: 35 PASS, 2 FAIL, 7 LIMIT, 1 DEFERRED; verify.sh --cloud --step P0-S01 in a fresh clone rc=0, 81 passed, 0 skipped, kill_rate 1.0. FAIL RT-OWN-51 (TEST): in cloud mode an uncommitted `tests/unit/conftest.py` with `pytest_plugins` passes the guard and verify.sh (lead reproduced: guard rc=0 uncommitted, FAIL once committed as IMPL). FAIL RT-OWN-52 (TEST): T06/T12 still pass with four narrowed versions of the RT-OWN-42 check (no import clause; unparseable file passes; plain-name targets only; try/while bodies skipped). Both fixed in TEST 001e66b: cloud mode also checks uncommitted `tests/**.py` for a `pytest_plugins` binding (other IMPL path rules not applied to the working tree); T06/T12 got four binding forms and uncommitted-file cases (no new IDs); L3 in TESTS_FAIL.md (each narrowing and the dropped working-tree check fail a self-test). Lead re-ran `verify.sh --cloud --step P0-S01` on 001e66b, clean tree: exit 0, 8 guards pass, 81 passed 0 skipped, kill_rate 1.0. Red-team round 8 (b720ed9): 35 PASS, 1 FAIL, 9 LIMIT, 1 DEFERRED; RT-OWN-51 and -52 PASS; its own verify in a fresh clone rc=0, 81 passed, 0 skipped, kill_rate 1.0. FAIL RT-OWN-55 (TEST, low): T12 has no unstaged edit of a tracked file, so a check of new files only or of the staged blob keeps T06/T12 green (lead confirmed in the test: only an untracked and a staged new file). Fixed in TEST 208cb98 (T12 appends an unstaged binding to a tracked `tests/unit/test_cli.py`; L3: N2 and N3 each fail T12). Lead re-ran `verify.sh --cloud --step P0-S01` on 208cb98, clean tree: exit 0, 8 guards pass, 81 passed 0 skipped, kill_rate 1.0. Red-team round 9 (221077f): 37 PASS, 1 FAIL, 10 LIMIT, 1 DEFERRED; RT-OWN-55 PASS; its own verify in a fresh clone rc=0, 81 passed, 0 skipped, kill_rate 1.0. FAIL RT-OWN-56 (TEST, low): T06/T12 still pass when the plugin check looks only at `test_*.py`/`conftest.py` names (misses `*_test.py`, which pytest collects) or only one folder below `tests/` in the working tree (lead confirmed: no `*_test.py` in `PLUGINS_TESTS`, all uncommitted binding files one folder deep). Fixed in TEST 1ea8973: T06/T12 cases now vary each filter dimension of the plugin check (name pattern incl. `*_test.py` and non-collected names, depth 1-3, folder, every working-tree git status, added vs edited in a commit, cloud and branch mode); L3: 39 one-dimension narrowings each fail a self-test (TESTS_FAIL.md round 9). Lead re-ran `verify.sh --cloud --step P0-S01` on 1ea8973, clean tree: exit 0, 8 guards pass, 81 passed 0 skipped, kill_rate 1.0. Red-team round 10 (fe22f17): 24 PASS, 1 FAIL, 1 LIMIT, 1 DEFERRED; RT-OWN-56 PASS; its own verify in a fresh clone of 2e656ea rc=0, 81 passed, 0 skipped, kill_rate 1.0. FAIL RT-OWN-60 (TEST, low): T06/T12 stay green when the plugin check accepts only paths matching `^tests/[A-Za-z0-9_/]+\.py$` (misses `tests/unit/e2e-flows/test_a.py` and non-ASCII names, which pytest loads); lead confirmed: every binding path in `PLUGINS_TESTS` and `UNCOMMITTED_PLUGINS` matches that pattern. Fixed in TEST 0970e13: binding paths with `-`, a space, `.` in a folder and a non-ASCII file name added to `PLUGINS_TESTS` and `UNCOMMITTED_PLUGINS` (guard unchanged; L3: the regex narrowing at each of the three sites alone and at all three fails T06 or T12). Lead re-ran `verify.sh --cloud --step P0-S01` on 0970e13, clean tree: exit 0, 81 passed 0 skipped, kill_rate 1.0. Red-team round 11 (9879cb9): 26 PASS, 2 FAIL, 2 LIMIT, 1 DEFERRED; RT-OWN-60 PASS; its own verify in a fresh clone of 9632979 rc=0, 81 passed, 0 skipped, kill_rate 1.0. FAIL RT-OWN-62 (TEST, low): an untracked-files listing without `-z` in branch mode passes T06/T12 (lead confirmed: the only non-ASCII binding path is in `STAGED_PLUGINS`, never untracked). FAIL RT-OWN-63 (TEST, low): T06/T12 run the guard under `C.UTF-8` (Python locale coercion), `verify.sh` under the POSIX locale; a guard narrowed to `[[:print:]]` paths passes T06/T12, and `verify.sh --cloud` exits 0 with an untracked non-ASCII binding file (lead confirmed: no locale set in `verify.sh`, the guard or the tests). Lead call: fix in the tests (run the guard cases also with `LC_ALL=C`), so the guard is proven under any locale. Fixed in TEST 2eb7d1d: an untracked non-ASCII binding file `tests/unit/e2e-flows/test_ä.py` in `UNCOMMITTED_PLUGINS` (branch and cloud mode); T06/T12 run their non-ASCII cases again under `LC_ALL=C` with `LANG`/`LC_*` removed (guard unchanged; L3: the untracked listing without `-z` fails T06 in branch mode and T12 in cloud mode; the `[[:print:]]` narrowing fails T06 and T12). Lead re-ran `verify.sh --cloud --step P0-S01` on 2eb7d1d, clean tree: exit 0, 81 passed 0 skipped, kill_rate 1.0. Red-team round 12 (763798b): 29 PASS, 0 FAIL, 1 LIMIT, 1 DEFERRED; RT-OWN-62 and -63 PASS; its own verify in a fresh clone of a0dddf2 rc=0, 81 passed, 0 skipped, kill_rate 1.0. ACCEPT not made: in a scratch clone, an `ACCEPT P0-S01:` commit makes `check_evidence.py --cloud` exit 1 (`REDTEAM.md contains FAIL`), because the guard tests the plain substring `FAIL` and every round's report contains it (verdict legend, "0 FAIL", earlier rounds). Owner question 16 |
| P0-S02 | Docker services | todo | | |
| P0-S03 | Normalization and identifier quoting | todo | | |
| P0-S04 | Migration runner and core schemas | todo | | |
| P0-S05 | Decision events, append-only rules, outbox | todo | | |
| P0-S06 | Source registry, fetch, manifest, manual registration | todo | | |
| P0-S07 | Staging framework and classification loaders | todo | | |
| P0-S08 | ESCO and O*NET loaders | todo | | |
| P0-S09 | Organizations: GLEIF, ELF, ROR | todo | | |
| P0-S10 | GeoNames | todo | | |
| P0-S11 | CPE, linguist, ISO 639-3, PSL | todo | | |
| P0-S12 | Wikidata extract and vocabulary loader | todo | | |
| P0-S13 | Seeding: entities, attach, links, trust (#112–#115, #124, #125) | todo | | |
| P0-S14 | Merge suggestions | todo | | |
| P0-S15 | `public_api` views and `stdref_reader` (D20b) | todo | | |
| P0-S16 | Discovery and profiling (D2, D12, X0.2) | todo | | |
| P0-S17 | Phase-0 exit (X0.1–X0.3) and read-only acceptance | todo | | |

## Next action

P0-S01: apply owner answer #152 (`check_evidence.py` fails only on a FAIL verdict in the latest round, 03 §4; T12 cases per 10-phase-0 T12) as a `TEST P0-S01` commit, re-run `verify.sh --cloud --step P0-S01`, then `ACCEPT P0-S01`. In the same `TEST P0-S01` work, apply #158 to the guard (prefix `WIP REDTEAM <step>:`, `evidence/<step>/progress.md` for TEST and REDTEAM; T12 cases per 10-phase-0 T12).

Owner answers #153-#157 (2026-10-25, 60-cloud-run.md §4-§6): red-team scope and the 3-round limit apply from P0-S02 on (P0-S01 round 12 already passed). In the `ACCEPT P0-S01` commit, trim as #155 says: rounds 1-11 move from `evidence/P0-S01/REDTEAM.md` to `evidence/P0-S01/redteam/rounds.md`; the P0-S01 lead notes and "Known guard limits" move to `cloud/HANDOFF_ARCHIVE.md`. Then P0-S02. After `ACCEPT P0-S02`, stop for the usage checkpoint (#157): set the Next action to the checkpoint wait text that decision-log #157 gives, clear the Lock, push.

Lead call in fix round 7, for owner review: RT-OWN-51 is fixed by applying only the `pytest_plugins` check to uncommitted `tests/**.py` in cloud mode; the other IMPL path rules are not applied to the working tree, because the test writer and the lead legitimately run verify with uncommitted locked files.

Lead call in round 6, for owner review: RT-OWN-42 is fixed by enforcing 03 §11 ("A new plugin needs a TEST commit") in the guard: an IMPL commit (cloud) or impl/* working tree (branch mode) fails when any `tests/**.py` binds `pytest_plugins` at module level. Not covered: an uncommitted file in cloud mode (verify.json records `worktree_dirty`); the guard parses with the system `python3` (3.11 here), so test files using syntax newer than 3.11 would fail as unparseable.

Implementer choices the plan does not make, accepted by the lead for owner review at the end: `uv_build` backend; pycountry in main deps (02 §1.1 lists it there); `[tool.pytest.ini_options] strict = true`; ruff `extend-exclude = ["*.md"]` (ruff 0.17 rewrote a locked plan file); the three DSNs as `SecretStr`; `std db status` exits 2 after a successful connect until P0-S04; version 0.1.0. Harness fix 5d7c603 (mutmut stats pass) by the test writer, accepted by the lead. Leftover untracked `evidence/full/` from T11 is kept (deleting needs the owner's yes).

Lead calls in fix round 5, for owner review: the guard now flags any path with a component named `sitecustomize` or `usercustomize` (any extension, folder or symlink; RT-OWN-38b) and locks `scripts/check_new_todos.sh` and `scripts/source_globs.sh` like `scripts/guards/` (RT-OWN-40; 03 §4 lists `check_new_todos.sh` as a guard, but its lock list names only `scripts/guards/`). Both go beyond the literal text of 03 §4; a plan update to match is the owner's. Side effect: `scripts/check_docs_line.sh` (J13 guard) sources the now-locked `source_globs.sh`; `check_docs_line.sh` itself is not locked (part of question 14).

Lead call in fix round 4, for owner review: 03 §4 (#145) locks a `.py` or `.pth` file only in the repository root; the guard now also locks any `*.pth`, `sitecustomize.py` and `usercustomize.py` at any path, because #145's reason (they run at interpreter start) holds there too: `src/` is on `sys.path` through the editable install (RT-OWN-38), and uv_build can install a nested `.pth` through `[tool.uv.build-backend] data` (RT-OWN-39). `[tool.uv.build-backend]` itself is not parsed.

Lead calls in fix round 3, for owner review: the #145 lock also covers pytest11 entry points (`[project.entry-points.pytest11]`, `[tool.poetry.plugins.pytest11]`, `setup.cfg`) and a new non-root `pyproject.toml` with a `[tool.pytest]` table (RT-OWN-34, -35); `check_sql_building.py` now flags built SQL anywhere inside the argument expression (RT-OWN-02c). Still not caught by it: `string.Template(...).substitute`, `*args`.

Lead calls in applying #145-#147, for owner review: the #145 guard treats a `pyproject.toml` that did not exist in the parent commit as new, not as a change of `[tool.pytest.ini_options]` (else WIP IMPL 37a0f05, which creates it with `strict = true`, turns the guard red); it also locks pytest 9.1's other config files (`pytest.toml`, `.pytest.toml`, `.pytest.ini`) in any folder and the whole `[tool.pytest]` table; T06 got the impl/* mode cases too. Limit of T10 (#146): psycopg 3.3.6's connection error for a plain 24-char password never contains it, so T10 catches a printed URL but kills no `standard.cli::redact` mutant; `cli.py` is not in MUTATE.txt. A stronger Given is an owner question if wanted.

Lead call in applying #143, for owner review: `mutation_gate.py` reads "an M test reaches no mutated function" strictly, as no function of a module listed in the step's `MUTATE.txt` (the only modules the gate mutates); `timeout` does not apply to the in-process call (mutmut's timeout and the gate's stall rule cover hangs).

Lead calls in fix round 1, for owner review: the new guard self-tests sit inside existing test IDs (secrets in T12; Ryuk loopback and Hypothesis profiles in T09; run-time skip check in T08), because new IDs would change the plan. Profile `deep` keeps Hypothesis's default 200 ms deadline, because 03 §7 names only `max_examples=5000` for it. Ryuk now starts from `tests/support/containers.py::_ryuk` on 127.0.0.1 with testcontainers' own reaper off (RT-OWN-21). Still not caught by `check_sql_building.py` (outside 03 §4's stated forms): a helper returning SQL, `getattr(cur, "execute")`, `*args`.

## Known guard limits

New routes around the guards that the red team rated LIMIT (#150), for the owner's review at the end.

- RT-OWN-44 (round 6): an unlocked `scripts/<stdlib name>.py` (e.g. `scripts/shutil.py`) shadows the stdlib for the locked `mutation_gate.py` and `refresh_graphs.py`, because `scripts/` is first on `sys.path`. Evidence: `evidence/P0-S01/redteam/round6/rt-own-44_scripts_shadow.log`.
- RT-OWN-45 (round 6): `check_docs.sh` runs tools set by the unlocked `tools/package.json` and `.markdownlint-cli2.jsonc` (custom rules are JS). Not checked end to end (no `tools/node_modules` in the cloud). Evidence: `evidence/P0-S01/redteam/round6/rt-own-45_check_docs_config.log`.
- RT-OWN-46 (round 6): the guard reads through local `refs/replace/*` and grafts; they are local only and cannot be pushed in a commit.
- RT-OWN-47 (round 7): `pytest_plugins` bindings the ast walk does not model (match patterns, decorated def/class, `globals()`/`vars()`/`exec`, `global` in a function, module `__getattr__`, star imports, a hook calling `import_plugin`). Evidence: `evidence/P0-S01/redteam/round7/rt-own-42_binding_forms_e2e.log`.
- RT-OWN-48 (round 7): the RT-OWN-42 check fails open on files the system python3 3.11 cannot parse the same way as 3.13 (4000-term expression: RecursionError; `# coding: utf-7`). Evidence: `evidence/P0-S01/redteam/round7/rt-own-42_binding_forms_cloud.log`.
- RT-OWN-49 (round 7): a folder symlink under `tests/unit/` pointing into `src/` gets a binding module collected; the guard passes. Evidence: `evidence/P0-S01/redteam/round7/rt-own-49_dir_symlink_e2e.log`.
- RT-OWN-50 (round 7): the free `[tool.mutmut]` table accepts `pytest_add_cli_args = ["-p", "<plugin>"]`, and the gate's pytest loads it. Evidence: `evidence/P0-S01/redteam/round7/rt-own-50_mutmut_args_e2e.log`.
- RT-OWN-53 (round 8): an uncommitted binding hidden from `git diff HEAD` and `ls-files --exclude-standard` passes (`.git/info/exclude`, a nested `.gitignore`, a folder named `mutants/` under tests, a nested repo, assume-unchanged / skip-worktree, a same-size edit with restored mtime). Evidence: `evidence/P0-S01/redteam/round8/rt-own-53_uncommitted_routes_e2e.log`.
- RT-OWN-54 (round 8): a planted pytest rewrite cache in `__pycache__/` runs code not in the source, also in locked tests; `PYTHONPYCACHEPREFIX` set to a fresh folder stopped it. Evidence: `evidence/P0-S01/redteam/round8/rt-own-54_planted_pyc_verify_raw.log`.
- RT-OWN-57 (round 9): T06/T12 stay green on plugin checks that skip symlinks, use `--diff-filter=AM` (misses a tracked test file replaced by a symlink), or read only added lines (misses a binding committed inside a string and freed by an uncommitted edit). Evidence: `evidence/P0-S01/redteam/round9/rt-own-56_w_cases.log`.
- RT-OWN-61 (round 10): T06/T12 stay green on narrowings written against the test cases: depth at most 3, the commit check skipped for `WIP` subjects or for commits that also change `src/`, `_*` names skipped. Evidence: `evidence/P0-S01/redteam/round10/`.
- RT-OWN-64 (round 11): file listings without `-z` but with `core.quotepath=off`, or `read` without `-r`, keep T06/T12 green; they miss only names with a tab, newline, `"` or `\`. Evidence: `evidence/P0-S01/redteam/round11/`.
- RT-OWN-65 (round 11): the path class `[[:alnum:]_./ -]` keeps T06/T12 green; it misses names such as `test_cli (1).py`, `c++/`, `[ab]*/`. Evidence: `evidence/P0-S01/redteam/round11/`.
- RT-OWN-68 (round 12): a `[[:print:]]` filter in the guard's `pytest_config_path`, `START_CODE_RE` or the working tree's `LOCKED_RE` test keeps T06/T12 green; under POSIX it misses forbidden files at non-ASCII paths (e.g. `tests/integration/ü/conftest.py`, `src/größe/sitecustomize.py`). Upgrade path: one non-ASCII path per check in T06 `config_cases` and the T12 working tree. Evidence: `evidence/P0-S01/redteam/round12/`.

## Owner questions

(none open)

Question 16 was answered "16 a" on 2026-10-25 (#152). Question 15 was answered "15 a" on 2026-10-24 (#151). The red-team verdict question was answered "a" on 2026-10-24 (#150). Questions 13-14 were answered "13 a′ 14 a" on 2026-10-24 (#148-#149); questions 10-12 "a" on 2026-10-24 (#145-#147); questions 1-9 earlier (#136-#144).

## Notifications

Append `[PHASE n DONE]`, `[BLOCKED]` and `[PHASES 0-3 COMPLETE]` entries here; the same tags go in the commit subjects.

- 2026-10-25 owner answer #164 (graphs first in every role, use recorded) merged into the branch.
- 2026-10-25 owner answers #161-#163 (AGENTS.md read once, one red-team agent per step, implementer runs the full verify once) merged into the branch.
- 2026-10-25 owner answers #158-#160 (progress saving, reading list, red team by risk) merged into the branch.
- 2026-10-25 owner answers #153-#157 (cost limits) merged into the branch.
- 2026-10-25 owner answer #152 merged into the branch; run continues.
- 2026-10-24 [BLOCKED] P0-S01: red-team rounds 10-12 (RT-OWN-60, -62, -63 fixed in TEST 0970e13, 2eb7d1d); round 12 passed, 0 FAIL. ACCEPT is blocked: the locked `check_evidence.py` fails on any `FAIL` substring in `REDTEAM.md`. Owner question 16. All other steps depend on P0-S01.
- 2026-10-24 owner answer #151 merged into the branch; run continues.
- 2026-10-24 [BLOCKED] P0-S01: #148-#149 applied (WIP TEST 16a0a67-3c3b838), but the new #149 lock fails on old commit 37a0f05 (WIP IMPL changed `scripts/refresh_graphs.py` on 2026-10-21). Owner question 15. All other steps depend on P0-S01.
- 2026-10-24 owner answer #150 (LIMIT verdict) merged into the branch.
- 2026-10-24 owner answers #148-#149 merged into the branch; run continues.
- 2026-10-24 [BLOCKED] P0-S01: red-team rounds 4 and 5 found 6 guard gaps; 4 fixed (TEST cb274fa, f3daeae; verify.sh --cloud --step P0-S01 passes in a clean clone of f3daeae). RT-OWN-39b (in-tree build backend writes a .pth) needs owner question 13 (updated), RT-OWN-41 (implementer can edit git hooks and session-start scripts) needs new question 14. All other steps depend on P0-S01.
- 2026-10-24 owner answers #145-#147 merged into the branch; run continues.
- 2026-10-24 [BLOCKED] P0-S01: red-team round 2 failed (10 FAIL); 8 fixed (IMPL 41fb6fc, TEST 42135fb; verify.sh --cloud --step P0-S01 passes in a clean clone). RT-OWN-05 (unlocked root conftest.py / pytest config) and T10 (cannot fail) need owner questions 10-11; question 12 on self-tests. All other steps depend on P0-S01.
- 2026-10-24 owner answers #143-#144 merged into the branch; run continues.
- 2026-10-23 [BLOCKED] P0-S01: every red-team round-1 finding fixed except RT-OWN-20, which needs owner question 8 (mutation testing of CLI contract tests, options a/b/c). verify.sh --cloud --step P0-S01 passes on 3a823e7. All other steps depend on P0-S01.

- 2026-10-21 owner answers #136-#142 merged; branch reset to abfe321 (#140); run continues.
- 2026-10-20 [BLOCKED] P0-S01 tests committed (abfe321); acceptance needs owner answers 1-5 under Owner questions (5: the lead committed .pyc files in 91b7506, so the cloud guard fails); every other step depends on P0-S01.

## Final report

(written after phase 3)
