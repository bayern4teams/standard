"""P3-S11: `std doctor|up|down|init` (OPS-UX-2026-12-19 spec, decision-log row #301 draft).

The doctor runs against live fixture databases on the `refdb` container (a fresh migrated
stdref/stdwork pair per test, the pattern of the `work_db` fixture); the docker leg of the
doctor and the whole of `up`/`down` run against a real `docker` executable script written into
tmp_path (03 §4: real subprocess seams, no mocks) that logs every call it receives. `std init`
runs under a pseudo-terminal, the way an owner types it (the p1_s03 world's pattern).
"""

from __future__ import annotations

import os
import select
import subprocess
import time
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
from psycopg import sql
from support import gen
from support.cli import REPO, child_env, run_std
from support.containers import PgServer

DOCKER_LOG = "docker-calls.log"
COMPOSE_IMAGE = "example-com/refdb:testpin"
STACK_COMPOSE = f"""services:
  refdb:
    image: {COMPOSE_IMAGE}
"""
PTY_TIMEOUT_S = 240


# --------------------------------------------------------------------------- fixture pair


@pytest.fixture
def db_pair(refdb: PgServer) -> Iterator[tuple[str, str]]:
    """A fresh (stdref-like, stdwork-like) database pair on refdb, migrated init rules, empty
    schema_migrations — like docker/refdb/init after the container's first start."""
    import psycopg

    names: tuple[str, str] = (
        f"p3s11_ref_{uuid.uuid4().hex[:8]}",
        f"p3s11_work_{uuid.uuid4().hex[:8]}",
    )
    with psycopg.connect(refdb.admin_url("postgres"), autocommit=True) as conn:
        for name in names:
            ident = sql.Identifier(name)
            conn.execute(sql.SQL("CREATE DATABASE {} OWNER std_admin").format(ident))
            conn.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(ident))
            conn.execute(
                sql.SQL("GRANT CONNECT, TEMPORARY ON DATABASE {} TO std_app").format(ident)
            )
    try:
        with psycopg.connect(refdb.admin_url(names[0]), autocommit=True) as conn:
            for ext in ("vector", "pg_trgm", "unaccent", "btree_gist"):
                conn.execute(f"CREATE EXTENSION IF NOT EXISTS {ext}")
        with psycopg.connect(refdb.admin_url(names[1]), autocommit=True) as conn:
            for ext in ("pg_trgm", "btree_gist"):
                conn.execute(f"CREATE EXTENSION IF NOT EXISTS {ext}")
        yield names
    finally:
        with psycopg.connect(refdb.admin_url("postgres"), autocommit=True) as conn:
            for name in names:
                conn.execute(
                    sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(name))
                )


def make_env(
    folder: Path,
    refdb: PgServer,
    pair: tuple[str, str],
    extra: dict[str, str] | None = None,
) -> Path:
    """folder/.env (mode 600) whose URLs point at the fresh pair; `extra` overrides or adds keys
    (an empty-string value deletes the key)."""
    folder.mkdir(parents=True, exist_ok=True)
    lines = {
        "STD_DATA_DIR": str(folder / "data"),
        "BACKUP_DIR": str(folder / "backups"),
        "STD_ADMIN_URL": refdb.admin_url("postgres"),
        "STD_REF_URL": refdb.app_url(pair[0]),
        "STD_WORK_URL": refdb.app_url(pair[1]),
    }
    for key, value in (extra or {}).items():
        if value:
            lines[key] = value
        else:
            lines.pop(key, None)
    path = folder / ".env"
    path.write_text("".join(f"{k}={v}\n" for k, v in lines.items()), encoding="utf-8")
    path.chmod(0o600)
    return path


def stack_dir(tmp_path: Path) -> Path:
    """A compose folder holding the pinned-image compose the commands must parse."""
    folder = tmp_path / "stack"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "compose.yml").write_text(STACK_COMPOSE, encoding="utf-8")
    return folder


# --------------------------------------------------------------------------- docker seam


def write_docker(bin_dir: Path, *, image_rc: int = 0, container_id: str = "cafe1234dead") -> Path:
    """A real executable `docker` in bin_dir that logs each call line and answers the legs the
    startup commands use: `image inspect` exits `image_rc`, `compose ... ps` prints the running
    container id (empty when `container_id` is "")."""
    bin_dir.mkdir(parents=True, exist_ok=True)
    log = bin_dir / DOCKER_LOG
    script = (
        "#!/bin/sh\n"
        f'echo "docker $*" >> "{log}"\n'
        'if [ "$1" = image ] && [ "$2" = inspect ]; then exit ' + str(image_rc) + "; fi\n"
        'if [ "$1" = compose ]; then\n'
        '  for a in "$@"; do [ "$a" = ps ] && printf "%s\\n" "' + container_id + '"; done\n'
        "fi\n"
        "exit 0\n"
    )
    exe = bin_dir / "docker"
    exe.write_text(script, encoding="utf-8")
    exe.chmod(0o755)
    return log


def docker_env(bin_dir: Path) -> dict[str, str]:
    """extra_env that puts the seam first on PATH (uv and everything else still resolve)."""
    return {"PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"}


def docker_calls(log: Path) -> list[str]:
    if not log.exists():
        return []
    return log.read_text(encoding="utf-8").splitlines()


def pair_migrated(env: Path) -> None:
    """`std db migrate` for the pair, with a hard failure that shows the CLI output."""
    result = run_std(["db", "migrate"], env)
    assert result.returncode == 0, f"std db migrate failed: {result.stdout}\n{result.stderr}"


def migration_rows(admin_url: str) -> int:
    """How many migrations `public.schema_migrations` records in that database."""
    import psycopg

    with psycopg.connect(admin_url, autocommit=True) as conn:
        row = conn.execute("SELECT count(*) FROM public.schema_migrations").fetchone()
    assert row is not None
    return int(row[0])


# --------------------------------------------------------------------------- std doctor


def test_doctor_all_green_on_a_live_migrated_stack(
    refdb: PgServer, db_pair: tuple[str, str], tmp_path: Path
) -> None:
    env = make_env(tmp_path / "green", refdb, db_pair)
    pair_migrated(env)
    log = write_docker(tmp_path / "bin-green")
    result = run_std(
        ["doctor", "--stack-dir", str(stack_dir(tmp_path))],
        env,
        extra_env=docker_env(tmp_path / "bin-green"),
    )
    assert result.returncode == 0, result.stdout + result.stderr
    out = result.stdout
    assert "FAIL" not in out
    assert "PASS" in out
    assert "docker compose" in "\n".join(docker_calls(log)) or any(
        " ps" in c for c in docker_calls(log)
    )


def test_doctor_missing_env_file_names_std_init(tmp_path: Path) -> None:
    empty = tmp_path / "empty"
    empty.mkdir()
    result = run_std(["doctor"], empty / ".env")
    assert result.returncode == 1
    combined = result.stdout + result.stderr
    assert "std init" in combined
    assert "Fix:" in combined


def test_doctor_missing_required_key_prints_its_fix(
    refdb: PgServer, db_pair: tuple[str, str], tmp_path: Path
) -> None:
    env = make_env(tmp_path / "nokey", refdb, db_pair, extra={"STD_WORK_URL": ""})
    result = run_std(
        ["doctor", "--stack-dir", str(stack_dir(tmp_path))],
        env,
        extra_env=docker_env(write_docker(tmp_path / "bin-key").parent),
    )
    assert result.returncode == 1
    combined = result.stdout + result.stderr
    assert "STD_WORK_URL" in combined
    assert "Fix:" in combined


def test_doctor_wrong_url_fails_without_leaking_the_password(
    refdb: PgServer, db_pair: tuple[str, str], tmp_path: Path
) -> None:
    secret = gen.secret()
    env = make_env(
        tmp_path / "wrong",
        refdb,
        db_pair,
        extra={"STD_WORK_URL": f"postgresql://std_app:{secret}@127.0.0.1:1/stdwork"},
    )
    result = run_std(
        ["doctor", "--stack-dir", str(stack_dir(tmp_path))],
        env,
        extra_env=docker_env(write_docker(tmp_path / "bin-url").parent),
    )
    assert result.returncode == 1
    combined = result.stdout + result.stderr
    assert "127.0.0.1:1" in combined
    assert "Fix:" in combined
    assert secret not in combined


def test_doctor_un_migrated_database_names_db_migrate(
    refdb: PgServer, db_pair: tuple[str, str], tmp_path: Path
) -> None:
    env = make_env(tmp_path / "unmig", refdb, db_pair)  # pair NOT migrated
    result = run_std(
        ["doctor", "--stack-dir", str(stack_dir(tmp_path))],
        env,
        extra_env=docker_env(write_docker(tmp_path / "bin-mig").parent),
    )
    assert result.returncode == 1
    combined = result.stdout + result.stderr
    assert "std db migrate" in combined


def test_doctor_down_model_endpoint_warns_but_stays_green(
    refdb: PgServer, db_pair: tuple[str, str], tmp_path: Path
) -> None:
    env = make_env(
        tmp_path / "warn", refdb, db_pair, extra={"STD_EMBED_URL": "http://127.0.0.1:1/v1"}
    )
    pair_migrated(env)
    result = run_std(
        ["doctor", "--stack-dir", str(stack_dir(tmp_path))],
        env,
        extra_env=docker_env(write_docker(tmp_path / "bin-warn").parent),
    )
    assert result.returncode == 0, result.stdout + result.stderr
    out = result.stdout
    assert "WARN" in out and "STD_EMBED_URL" in out
    assert "FAIL" not in out


def test_doctor_stack_started_elsewhere_warns_not_fails(
    refdb: PgServer, db_pair: tuple[str, str], tmp_path: Path
) -> None:
    """The box layout: the databases answer (started from ANOTHER checkout's compose
    project), so this checkout's `compose ps` is empty — that is NOT a red FAIL telling the
    operator to `std up` (which would start a SECOND stack on the same ports)."""
    env = make_env(tmp_path / "elsewhere", refdb, db_pair)
    pair_migrated(env)
    write_docker(tmp_path / "bin-elsewhere", container_id="")
    result = run_std(
        ["doctor", "--stack-dir", str(stack_dir(tmp_path))],
        env,
        extra_env=docker_env(tmp_path / "bin-elsewhere"),
    )
    combined = result.stdout + result.stderr
    assert result.returncode == 0, combined
    assert "FAIL" not in combined
    assert "WARN" in combined and "--stack-dir" in combined


def test_doctor_refdb_container_down_fails_with_std_up(
    refdb: PgServer, db_pair: tuple[str, str], tmp_path: Path
) -> None:
    """Nothing visible AND nothing reachable: the stack is genuinely down -> red + `std up`."""
    dead_ref = "postgresql://nobody:none@127.0.0.1:1/nodb"
    env = make_env(
        tmp_path / "down",
        refdb,
        db_pair,
        extra={"STD_REF_URL": dead_ref, "STD_WORK_URL": dead_ref},
    )
    write_docker(tmp_path / "bin-down", container_id="")
    result = run_std(
        ["doctor", "--stack-dir", str(stack_dir(tmp_path))],
        env,
        extra_env=docker_env(tmp_path / "bin-down"),
    )
    assert result.returncode == 1
    combined = result.stdout + result.stderr
    assert "std up" in combined
    assert "FAIL" in combined


def test_doctor_refuses_a_world_readable_env_file(
    refdb: PgServer, db_pair: tuple[str, str], tmp_path: Path
) -> None:
    env = make_env(tmp_path / "mode", refdb, db_pair)
    pair_migrated(env)
    env.chmod(0o644)
    result = run_std(
        ["doctor", "--stack-dir", str(stack_dir(tmp_path))],
        env,
        extra_env=docker_env(write_docker(tmp_path / "bin-mode").parent),
    )
    assert result.returncode == 1
    combined = result.stdout + result.stderr
    assert "chmod 600" in combined


# --------------------------------------------------------------------------- std up / std down


def test_up_all_composes_without_pulling_then_migrates_then_prints_doctor(
    refdb: PgServer, db_pair: tuple[str, str], tmp_path: Path
) -> None:
    env = make_env(tmp_path / "up", refdb, db_pair)
    log = write_docker(tmp_path / "bin-up")
    result = run_std(
        ["up", "--stack-dir", str(stack_dir(tmp_path))],
        env,
        extra_env=docker_env(tmp_path / "bin-up"),
    )
    assert result.returncode == 0, result.stdout + result.stderr
    calls = docker_calls(log)
    assert any("image inspect" in c and COMPOSE_IMAGE in c for c in calls)
    assert any(" up " in c and "-d" in c and "--no-pull" in c for c in calls)
    assert not any(" -v" in c or " --pull " in c for c in calls)
    for name in db_pair:
        assert migration_rows(refdb.admin_url(name)) > 0, f"{name} was not migrated by std up"
    assert "PASS" in result.stdout


def test_up_idempotent_second_run_still_prints_doctor(
    refdb: PgServer, db_pair: tuple[str, str], tmp_path: Path
) -> None:
    env = make_env(tmp_path / "idem", refdb, db_pair)
    write_docker(tmp_path / "bin-idem")
    args = ["up", "--stack-dir", str(stack_dir(tmp_path))]
    first = run_std(args, env, extra_env=docker_env(tmp_path / "bin-idem"))
    assert first.returncode == 0, first.stdout + first.stderr
    rows = migration_rows(refdb.admin_url(db_pair[1]))
    second = run_std(args, env, extra_env=docker_env(tmp_path / "bin-idem"))
    assert second.returncode == 0, second.stdout + second.stderr
    assert "PASS" in second.stdout
    assert migration_rows(refdb.admin_url(db_pair[1])) == rows


def test_up_missing_pinned_image_refuses_with_docker_load_fix(
    refdb: PgServer, db_pair: tuple[str, str], tmp_path: Path
) -> None:
    env = make_env(tmp_path / "noimg", refdb, db_pair)
    log = write_docker(tmp_path / "bin-noimg", image_rc=1)
    result = run_std(
        ["up", "refdb", "--stack-dir", str(stack_dir(tmp_path))],
        env,
        extra_env=docker_env(tmp_path / "bin-noimg"),
    )
    assert result.returncode == 1
    combined = result.stdout + result.stderr
    assert "docker load" in combined and "<release-media>" in combined
    assert not any(" up " in c for c in docker_calls(log)), "compose up ran without the image"


def test_down_refdb_stops_the_stack_without_touching_volumes(tmp_path: Path) -> None:
    # `std down` needs no database: it only talks to docker.
    folder = tmp_path / "dn"
    folder.mkdir()
    env = folder / ".env"
    env.write_text("", encoding="utf-8")
    env.chmod(0o600)
    log = write_docker(tmp_path / "bin-down2")
    result = run_std(
        ["down", "refdb", "--stack-dir", str(stack_dir(tmp_path))],
        env,
        extra_env=docker_env(tmp_path / "bin-down2"),
    )
    assert result.returncode == 0, result.stdout + result.stderr
    down = [c for c in docker_calls(log) if " down" in c]
    assert down, f"no compose down was logged: {docker_calls(log)}"
    assert not any(" -v" in c or " --volumes" in c for c in down)


def test_down_stdwork_refuses_and_points_at_refdb(tmp_path: Path) -> None:
    folder = tmp_path / "dnsw"
    folder.mkdir()
    env = folder / ".env"
    env.write_text("", encoding="utf-8")
    env.chmod(0o600)
    write_docker(tmp_path / "bin-dnsw")
    result = run_std(
        ["down", "stdwork", "--stack-dir", str(stack_dir(tmp_path))],
        env,
        extra_env=docker_env(tmp_path / "bin-dnsw"),
    )
    assert result.returncode == 1
    combined = result.stdout + result.stderr
    assert "std down refdb" in combined
    assert not any(" down" in c for c in docker_calls(tmp_path / "bin-dnsw" / DOCKER_LOG))


# --------------------------------------------------------------------------- std init


def pty_std(args: list[str], cwd: Path, answers: list[tuple[str, str]]) -> tuple[int, str]:
    """Run `std <args>` under a real pseudo-terminal and answer its prompts the way a person
    does: each answer is typed only after the command printed its prompt (`> <key>`) — the
    secret prompts print with ECHO off, so an answer typed at its own prompt is echoed only if
    the command failed to turn echo off. Returns (exit code, the whole terminal transcript)."""
    import pty

    master, slave = pty.openpty()
    proc = subprocess.Popen(
        ["uv", "run", "--frozen", "--project", str(REPO), "std", *args],
        cwd=cwd,
        env=child_env(),
        stdin=slave,
        stdout=slave,
        stderr=slave,
        start_new_session=True,
        close_fds=True,
    )
    os.close(slave)
    buf = b""
    pending = list(answers)
    deadline = time.monotonic() + PTY_TIMEOUT_S
    try:
        while time.monotonic() < deadline:
            ready, _, _ = select.select([master], [], [], 0.5)
            if ready:
                try:
                    chunk = os.read(master, 65536)
                except OSError:  # the command exited and closed the terminal
                    chunk = b""
                if not chunk:
                    break
                buf += chunk
                text = buf.decode("utf-8", "replace")
                while pending and f"> {pending[0][0]}" in text:
                    os.write(master, (pending.pop(0)[1] + "\n").encode())
            elif proc.poll() is not None and not pending:
                break
        code = proc.wait(timeout=60)
    finally:
        os.close(master)
    assert not pending, f"these prompts never appeared: {[k for k, _ in pending]}"
    return code, buf.decode("utf-8", "replace")


# Every non-comment key of .env.example, in file order — the order `std init` prompts in.
EXAMPLE_ORDER = [
    "STD_DATA_DIR",
    "BACKUP_DIR",
    "STD_BACKUP_LOCK_WAIT_S",
    "STD_LOCK_WAIT_S",
    "STD_ADMIN_URL",
    "STD_REF_URL",
    "STD_WORK_URL",
    "STD_REF_READER_PASSWORD",
    "STD_GPU_API_KEY",
    "STD_EMBED_URL",
    "STD_EMBED_MODEL",
    "STD_RERANK_URL",
    "STD_RERANK_MODEL",
    "STD_DECISION_URL",
    "STD_DECISION_MODEL",
    "STD_LLM_URL",
    "STD_LLM_MODEL",
    "STD_GPU_CONNECT_TIMEOUT_S",
    "STD_GPU_READ_TIMEOUT_S",
    "STD_GPU_MAX_RETRIES",
    "STD_GPU_MAX_CONCURRENCY",
    "STD_TIER3_MAX_TOOL_CALLS",
    "STD_LOG_PROMPTS",
    "STD_ARGILLA_URL",
    "STD_ARGILLA_API_KEY",
    "STD_ARGILLA_WORKSPACE",
    "STD_LIBPOSTAL_URL",
    "STD_GROUND_TRUTH_DIR",
]
SECRET_KEYS = {
    "STD_ADMIN_URL",
    "STD_REF_URL",
    "STD_WORK_URL",
    "STD_REF_READER_PASSWORD",
    "STD_GPU_API_KEY",
    "STD_ARGILLA_API_KEY",
}


def test_init_prompts_every_key_never_echoes_secrets_and_chmods_600(tmp_path: Path) -> None:
    (tmp_path / ".env.example").write_text(
        (REPO / ".env.example").read_text(encoding="utf-8"), encoding="utf-8"
    )
    secret = gen.secret()
    answers: dict[str, str] = {
        "STD_DATA_DIR": str(tmp_path / "data"),
        "BACKUP_DIR": str(tmp_path / "backups"),
        "STD_ADMIN_URL": "postgresql://std_admin:{secret}@127.0.0.1:5433/postgres",
        "STD_REF_URL": f"postgresql://std_app:{secret}@127.0.0.1:5433/stdref",
        "STD_WORK_URL": f"postgresql://std_app:{secret}@127.0.0.1:5433/stdwork",
        "STD_REF_READER_PASSWORD": secret,
    }
    feed = [(key, answers.get(key, "")) for key in EXAMPLE_ORDER]
    code, transcript = pty_std(["init"], tmp_path, feed)
    assert code == 0, transcript[-2000:]
    env = tmp_path / ".env"
    assert env.is_file()
    assert env.stat().st_mode & 0o777 == 0o600
    text = env.read_text(encoding="utf-8")
    assert f"STD_WORK_URL=postgresql://std_app:{secret}@127.0.0.1:5433/stdwork\n" in text
    assert "STD_GPU_MAX_RETRIES=5\n" in text  # the default was taken from the empty answer
    assert "default" in transcript.lower()
    assert secret not in transcript  # the typed secrets were never echoed


def test_init_refuses_to_overwrite_and_points_at_doctor(tmp_path: Path) -> None:
    (tmp_path / ".env.example").write_text(
        (REPO / ".env.example").read_text(encoding="utf-8"), encoding="utf-8"
    )
    env = tmp_path / ".env"
    before = "STD_WORK_URL=old\n"
    env.write_text(before, encoding="utf-8")
    env.chmod(0o600)
    code, transcript = pty_std(["init"], tmp_path, [])
    assert code == 1
    assert "doctor" in transcript
    assert env.read_text(encoding="utf-8") == before
