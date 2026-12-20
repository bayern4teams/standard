# P3-S11 TESTS_FAIL — one-command startup (`std doctor|up|down|init`)

Branch `impl/ux-2026-12-19` @ 6d8fa92 base, spec `docs/implementation/local/OPS-UX-2026-12-19-spec.md`
(owner rulings, clarify 2026-12-19). Decision-log draft row #301 (see progress.md).

## Red run (this TEST commit)

```
uv run pytest tests/unit/test_startup.py -q --timeout=600     (TMPDIR=/tmp, STD_*_URL unset)
15 failed in 7.80s
```

Every test fails on the same honest cause: the four commands are not in the parser yet —

```
std: error: argument GROUP: invalid choice: 'doctor'
(choose from 'db', 'events', 'refdata', ..., 'ops')
```

Tests (tests/unit/test_startup.py):

| test | red reason |
|---|---|
| test_doctor_all_green_on_a_live_migrated_stack | invalid choice: 'doctor' |
| test_doctor_missing_env_file_names_std_init | invalid choice: 'doctor' |
| test_doctor_missing_required_key_prints_its_fix | invalid choice: 'doctor' |
| test_doctor_wrong_url_fails_without_leaking_the_password | invalid choice: 'doctor' |
| test_doctor_un_migrated_database_names_db_migrate | invalid choice: 'doctor' |
| test_doctor_down_model_endpoint_warns_but_stays_green | invalid choice: 'doctor' |
| test_doctor_refdb_container_down_fails_with_std_up | invalid choice: 'doctor' |
| test_doctor_refuses_a_world_readable_env_file | invalid choice: 'doctor' |
| test_up_all_composes_without_pulling_then_migrates_then_prints_doctor | invalid choice: 'up' |
| test_up_idempotent_second_run_still_prints_doctor | invalid choice: 'up' |
| test_up_missing_pinned_image_refuses_with_docker_load_fix | invalid choice: 'up' |
| test_down_refdb_stops_the_stack_without_touching_volumes | invalid choice: 'down' |
| test_down_stdwork_refuses_and_points_at_refdb | invalid choice: 'down' |
| test_init_prompts_every_key_never_echoes_secrets_and_chmods_600 | invalid choice: 'init' |
| test_init_refuses_to_overwrite_and_points_at_doctor | invalid choice: 'init' |

## Real seams used (no-mocks law)

- doctor/up/down run against live fixture databases on the session `refdb` container (a fresh
  stdref-like/stdwork-like pair per test, the `work_db` fixture pattern).
- the docker leg is a real `/bin/sh` executable written into tmp_path and put first on PATH; it
  logs every call it receives, and the tests assert on the exact call log (`--no-pull`, no `-v`).
- `std init` runs under a real pseudo-terminal (`pty.openpty`, the p1_s03 world pattern); the
  secret-non-echo test types a `gen.secret()` sentinel and asserts it never appears in the
  terminal transcript.

## Green contract (what the IMPL commit must satisfy)

- doctor: one line per check (`PASS`/`WARN`/`FAIL`), a `Fix:` line per failure, exit 0 only when
  all required checks pass; never prints a password; `WARN` for down STD_* model endpoints.
- up: `docker image inspect` before anything, refuse a missing pinned image with
  `Fix: docker load <release-media>/<image>.tar` and no compose call; `up -d --no-pull`;
  then `std db migrate` for the pair; then prints the doctor; idempotent.
- down: `compose down` without any volume flag; `stdwork` target refuses and points at
  `std down refdb` (stdwork shares the refdb server; refusing stops less than asked).
- init: prompts every non-comment key of .env.example in file order, secret keys read with
  ECHO off, empty answers take the printed default, .env written 600, refuses to overwrite.
