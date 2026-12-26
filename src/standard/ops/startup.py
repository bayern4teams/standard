"""`std doctor|up|down|init` — one-command startup (P3-S11, OPS-UX-2026-12-19 spec, row #301).

`doctor` reads `.env` the way the file is (it must work while the file is broken) and prints one
page of `PASS`/`WARN`/`FAIL` lines, each failure with a `Fix:` line (J11). It only reads: no
connection writes, no state changes, and a URL never prints with its password. Exit 0 only when
every required check passed; model endpoints are `WARN`, never `FAIL` (the owner starts the
models by hand, #107).

`up` is OFFLINE-SAFE (the teammate runs it on an isolated server): every image of the compose
stack is checked with `docker image inspect` first and a missing one fails with
`Fix: docker load <release-media>/<image>.tar` — `up` never pulls. It then brings the stack up
(`up -d --no-pull`), applies `std db migrate` and prints the doctor; re-running when everything
is up is a no-op that still prints the doctor.

`down` stops only the repo-owned compose stack and never a volume (no `-v`): the plan's warm
`std-test-refdb` cache and every other stack on the machine stay untouched. `stdwork` has no
compose stack of its own (it lives in the refdb server), so `std down stdwork` refuses and
points at `std down refdb`.

`init` walks the keys of `.env.example` in order and writes a fresh `.env` (created 600): secret
keys are read with terminal echo off, an empty answer takes the printed default, and an existing
`.env` is never overwritten.
"""

from __future__ import annotations

import os
import subprocess
import sys
import termios
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

import httpx
import psycopg
import yaml

from standard.db import migrate as migrations

COMPOSE_FILE = "compose.yml"
STACK_DEFAULT = Path("docker") / "refdb"
REQUIRED_KEYS = ("STD_ADMIN_URL", "STD_REF_URL", "STD_WORK_URL")
MODEL_KEYS = ("STD_EMBED_URL", "STD_RERANK_URL", "STD_DECISION_URL", "STD_LLM_URL")
CONNECT_TIMEOUT_S = 5
DOCKER_TIMEOUT_S = 300


class StartupError(Exception):
    """A startup command that cannot go on. The message says how to fix it (J11)."""


# --------------------------------------------------------------------------- .env parsing


def parse_env_text(text: str) -> dict[str, str]:
    """KEY=VALUE lines of a `.env`; a trailing ` # comment` is not part of the value (the same
    reading as the settings file: empty values count as not set)."""
    out: dict[str, str] = {}
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, _, value = stripped.partition("=")
        out[key.strip()] = value.split(" #", 1)[0].strip().strip('"').strip("'")
    return out


def read_env(env_path: Path) -> dict[str, str]:
    try:
        return parse_env_text(env_path.read_text(encoding="utf-8"))
    except OSError:
        return {}


# --------------------------------------------------------------------------- display


def display_url(url: str) -> str:
    """`user:password@host:port/db` as `host:port/db`: a URL is never displayed with its
    password, and a URL that does not parse displays as `malformed URL` only (02 §3.2)."""
    try:
        parts = urlsplit(url)
        host = parts.hostname or "?"
        if parts.port is not None:
            host = f"{host}:{parts.port}"
        return f"{host}/{parts.path.lstrip('/')}"
    except ValueError:
        return "malformed URL"


@dataclass(frozen=True)
class CheckLine:
    kind: Literal["PASS", "WARN", "FAIL"]
    detail: str
    fix: str = ""

    def render(self) -> list[str]:
        if self.kind == "PASS":
            return [f"PASS {self.detail}"]
        return [f"{self.kind} {self.detail}", f"  Fix: {self.fix}"]


# --------------------------------------------------------------------------- docker seam


def _run(cmd: list[str]) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(  # noqa: S603
            cmd, capture_output=True, text=True, timeout=DOCKER_TIMEOUT_S, check=False
        )
    except FileNotFoundError as exc:
        raise StartupError(
            f"{cmd[0]} is not installed. Fix: install Docker (see LOCAL-START.md), then run "
            "`std doctor` again"
        ) from exc


def docker_images(stack_dir: Path) -> list[str]:
    """The pinned images of the compose stack (services without an image are skipped)."""
    data: Any = yaml.safe_load(_compose_text(stack_dir))
    services = (data or {}).get("services") or {}
    if not isinstance(services, dict):
        raise StartupError(
            f"{_compose_path(stack_dir)} has no `services` mapping. Fix: restore the repo's "
            "docker/refdb/compose.yml"
        )
    return [
        str(spec["image"])
        for spec in services.values()
        if isinstance(spec, dict) and spec.get("image")
    ]


def _compose_path(stack_dir: Path) -> Path:
    return stack_dir / COMPOSE_FILE


def _compose_text(stack_dir: Path) -> str:
    path = _compose_path(stack_dir)
    try:
        return path.read_text(encoding="utf-8")
    except OSError as exc:
        raise StartupError(
            f"cannot read {path} ({exc.strerror}). Fix: run from the repository checkout or pass "
            "--stack-dir docker/refdb"
        ) from exc


def _compose_argv(stack_dir: Path, *args: str) -> list[str]:
    return [
        "docker",
        "compose",
        "-f",
        str(_compose_path(stack_dir)),
        "--project-directory",
        str(stack_dir),
        *args,
    ]


def _service_names(stack_dir: Path) -> list[str]:
    data: Any = yaml.safe_load(_compose_text(stack_dir))
    services = (data or {}).get("services") or {}
    return [str(name) for name in services] if isinstance(services, dict) else []


# --------------------------------------------------------------------------- std doctor


def _connect(url: str) -> None:
    with psycopg.connect(url, autocommit=True, connect_timeout=CONNECT_TIMEOUT_S) as conn:
        conn.execute("SELECT 1")


def _check_env_file(env_path: Path) -> tuple[list[CheckLine], dict[str, str]]:
    if not env_path.exists():
        return (
            [
                CheckLine(
                    "FAIL",
                    f"env-file: {env_path} does not exist",
                    "create it with `std init` (or copy .env.example and fill it in)",
                )
            ],
            {},
        )
    mode = env_path.stat().st_mode & 0o777
    if mode != 0o600:
        return (
            [
                CheckLine(
                    "FAIL",
                    f"env-file: {env_path} has mode {mode:03o}, it holds secrets",
                    f"chmod 600 {env_path}",
                )
            ],
            {},
        )
    env = read_env(env_path)
    lines = [CheckLine("PASS", f"env-file: {env_path} present (mode 600)")]
    for key in REQUIRED_KEYS:
        if not env.get(key):
            lines.append(
                CheckLine(
                    "FAIL",
                    f"env-keys: required key {key} is missing or empty",
                    f"set {key} in .env (what it holds: see .env.example; `std init` asks for it)",
                )
            )
    return lines, env


def _check_reachable(env: dict[str, str], key: str) -> CheckLine:
    url = env[key]
    try:
        _connect(url)
    except (psycopg.Error, OSError) as exc:
        return CheckLine(
            "FAIL",
            f"{key}: cannot reach {display_url(url)} ({type(exc).__name__})",
            "start the server with `std up refdb` and re-check the host, port and password of "
            f"{key} in .env",
        )
    return CheckLine("PASS", f"{key}: {display_url(url)} answers")


def _check_migrations(env: dict[str, str]) -> list[CheckLine]:
    apps = {"stdref": env["STD_REF_URL"], "stdwork": env["STD_WORK_URL"]}
    root = migrations.migrations_dir()
    lines: list[CheckLine] = []
    for db in migrations.DATABASES:
        url = migrations.database_url(env["STD_ADMIN_URL"], apps[db])
        try:
            files = migrations.load(db, root)
            with psycopg.connect(url, autocommit=True, connect_timeout=CONNECT_TIMEOUT_S) as conn:
                done = migrations.applied(conn)
        except (migrations.MigrationError, psycopg.Error, OSError) as exc:
            lines.append(
                CheckLine(
                    "FAIL",
                    f"migrations {db}: {type(exc).__name__}: {exc}",
                    "start the server with `std up refdb` and check STD_ADMIN_URL in .env",
                )
            )
            continue
        if set(done) != {m.version for m in files}:
            lines.append(
                CheckLine(
                    "FAIL",
                    f"migrations {db}: {len(done)} of {len(files)} files applied",
                    "`std db migrate`",
                )
            )
            continue
        try:
            migrations.check_unchanged(files, done)
        except migrations.MigrationError as exc:
            lines.append(
                CheckLine(
                    "FAIL", f"migrations {db}: {exc}", "restore the edited file with `git checkout`"
                )
            )
            continue
        lines.append(CheckLine("PASS", f"migrations {db}: head ({len(files)} files)"))
    return lines


def _check_container(stack_dir: Path, *, dbs_ok: bool = False) -> list[CheckLine]:
    if not _compose_path(stack_dir).is_file():
        return [
            CheckLine(
                "FAIL",
                f"refdb container: no {_compose_path(stack_dir)}",
                "run from the repository checkout or pass --stack-dir docker/refdb",
            )
        ]
    running: list[str] = []
    for name in _service_names(stack_dir):
        out = _run(_compose_argv(stack_dir, "ps", "-q", name)).stdout.strip()
        if out:
            running.append(name)
    if running:
        return [CheckLine("PASS", f"refdb container: {', '.join(running)} running")]
    if dbs_ok:
        # box layout: the databases answer but this checkout's compose project shows no
        # containers — the stack runs UNDER ANOTHER CHECKOUT. Red FAIL + "std up" here would
        # invite starting a second stack on the same ports; warn and name the real lever.
        return [
            CheckLine(
                "WARN",
                "refdb container: not started from this checkout's compose project "
                "(the databases answer anyway)",
                "it runs under another checkout/dir — pass --stack-dir of that checkout to "
                "doctor/up/down, or stop it with docker; `std up` HERE would start a second "
                "stack on the same ports",
            )
        ]
    return [
        CheckLine(
            "FAIL",
            "refdb container: the repo compose stack is not running",
            "`std up`",
        )
    ]


def _check_model_endpoints(env: dict[str, str]) -> list[CheckLine]:
    lines: list[CheckLine] = []
    for key in MODEL_KEYS:
        url = env.get(key, "")
        if not url:
            continue
        try:
            answer = httpx.get(url, timeout=5.0)
            status = answer.status_code
        except Exception:  # ponytail: any transport error means the same WARN line
            status = -1
        if 0 <= status < 400:
            lines.append(CheckLine("PASS", f"model endpoint {key}: HTTP {status}"))
        else:
            shown = "not answering" if status < 0 else f"HTTP {status}"
            lines.append(
                CheckLine(
                    "WARN",
                    f"model endpoint {key}: {shown} at {display_url(url)}",
                    "start the model (the owner starts the endpoints, #107); `std run` needs it, "
                    "the rest of the app does not",
                )
            )
    return lines


def doctor_report(env_path: Path, stack_dir: Path) -> tuple[list[str], int]:
    """Every doctor check as rendered lines, plus the exit code (0 only with no FAIL)."""
    lines: list[str] = []
    failed = False

    def emit(checks: list[CheckLine]) -> None:
        nonlocal failed
        for line in checks:
            failed = failed or line.kind == "FAIL"
            lines.extend(line.render())

    env_lines, env = _check_env_file(env_path)
    emit(env_lines)
    dbs_ok = False
    if env:
        ready = all(env.get(key) for key in REQUIRED_KEYS)
        if ready:
            work = _check_reachable(env, "STD_WORK_URL")
            ref = _check_reachable(env, "STD_REF_URL")
            emit([work])
            emit([ref])
            dbs_ok = work.kind == "PASS" and ref.kind == "PASS"
            emit(_check_migrations(env))
    if env or env_path.exists():
        emit(_check_container(stack_dir, dbs_ok=dbs_ok))
    emit(_check_model_endpoints(env))
    return lines, 1 if failed else 0


# --------------------------------------------------------------------------- std up / down


def _tar_name(image: str) -> str:
    return image.replace("/", "-").replace(":", "-")


def compose_up(stack_dir: Path) -> None:
    """Offline-safe stack start: inspect every pinned image first, never pull, then
    `up -d --no-pull`."""
    for image in docker_images(stack_dir):
        if _run(["docker", "image", "inspect", image]).returncode != 0:
            raise StartupError(
                f"image {image} is not on this machine and `std up` never pulls. Fix: "
                f"docker load <release-media>/{_tar_name(image)}.tar (the release media holds "
                "one tar per pinned image), then run `std up` again"
            )
    answer = _run(_compose_argv(stack_dir, "up", "-d", "--no-pull"))
    if answer.returncode != 0:
        tail = "\n".join((answer.stderr or answer.stdout or "").strip().splitlines()[-5:])
        raise StartupError(
            f"docker compose up failed ({tail or 'no output'}). Fix: `std doctor` shows the "
            "state; the compose file is " + str(_compose_path(stack_dir))
        )


def _migrate_all(env: dict[str, str]) -> None:
    apps = {"stdref": env["STD_REF_URL"], "stdwork": env["STD_WORK_URL"]}
    root = migrations.migrations_dir()
    try:
        for db in migrations.DATABASES:
            url = migrations.database_url(env["STD_ADMIN_URL"], apps[db])
            n = migrations.migrate(db, url, root)
            print(f"{db}: {n} applied")
    except (migrations.MigrationError, psycopg.Error, OSError) as exc:
        raise StartupError(
            f"`std up` could not migrate ({type(exc).__name__}: {exc}). Fix: is the refdb server "
            "up (`std up refdb`)? Is STD_ADMIN_URL in .env correct?"
        ) from exc


def up(target: str, stack_dir: Path, env_path: Path) -> int:
    if target in ("refdb", "all"):
        compose_up(stack_dir)
    if target in ("stdwork", "all"):
        env = read_env(env_path)
        if not all(env.get(key) for key in REQUIRED_KEYS):
            raise StartupError(
                f"`std up {target}` needs the keys {', '.join(REQUIRED_KEYS)} in {env_path}. "
                "Fix: `std init` (or `std doctor` to see what is missing)"
            )
        _migrate_all(env)
    print(f"std up {target}: done. std doctor:")
    lines, _ = doctor_report(env_path, stack_dir)
    print("\n".join(lines))
    return 0


def down(target: str, stack_dir: Path) -> int:
    if target == "stdwork":
        raise StartupError(
            "stdwork has no compose stack of its own: it lives in the refdb server. Fix: "
            "`std down refdb` stops the container that also serves stdwork"
        )
    answer = _run(_compose_argv(stack_dir, "down"))
    if answer.returncode != 0:
        tail = "\n".join((answer.stderr or answer.stdout or "").strip().splitlines()[-5:])
        raise StartupError(f"docker compose down failed ({tail or 'no output'})")
    print(f"std down {target}: stack stopped (no volume was touched)")
    return 0


# --------------------------------------------------------------------------- std init

SECRET_SUFFIXES = ("_PASSWORD", "_API_KEY", "_URL")
DEFAULT_MARK = "> "


def _is_secret(key: str) -> bool:
    return key.endswith(SECRET_SUFFIXES)


def example_entries(example_path: Path) -> list[tuple[str, str]]:
    """The non-comment `KEY=value` entries of .env.example, in file order (defaults included)."""
    try:
        text = example_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise StartupError(
            f"cannot read {example_path} ({exc.strerror}). Fix: run from the repository "
            "checkout (std init needs .env.example beside it)"
        ) from exc
    out: list[tuple[str, str]] = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, _, value = stripped.partition("=")
        out.append((key.strip(), value.split(" #", 1)[0].strip().strip('"').strip("'")))
    return out


def _read_secret(prompt: str) -> str:
    """Print `prompt` and read one line with terminal echo OFF (the value never appears on the
    screen, in a transcript or in a log)."""
    if not sys.stdin.isatty():
        raise StartupError("std init is interactive. Fix: run it yourself in a terminal")
    fd = sys.stdin.fileno()
    old = termios.tcgetattr(fd)
    now = list(old)
    now[3] = now[3] & ~termios.ECHO
    termios.tcsetattr(fd, termios.TCSADRAIN, now)
    try:
        sys.stdout.write(prompt)
        sys.stdout.flush()
        line = sys.stdin.readline()
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old)
    sys.stdout.write("\n")
    sys.stdout.flush()
    return line.rstrip("\r\n")


def init(example_path: Path, env_path: Path) -> int:
    """Write a fresh .env (mode 600) key by key; never echo a secret; an empty answer takes the
    printed default; never overwrite an existing .env."""
    if env_path.exists():
        raise StartupError(
            f"{env_path} already exists and std init never overwrites it. Fix: check the setup "
            "with `std doctor`, or delete the file yourself to regenerate it"
        )
    values: dict[str, str] = {}
    defaulted: list[str] = []
    for key, default in example_entries(example_path):
        if _is_secret(key):
            values[key] = _read_secret(f"{DEFAULT_MARK}{key} (typed, not echoed): ")
            continue
        prompt = f"{DEFAULT_MARK}{key} [{default}]: " if default else f"{DEFAULT_MARK}{key}: "
        answer = input(prompt)
        if not answer and default:
            defaulted.append(f"{key}={default} (default)")
            answer = default
        values[key] = answer
    fd = os.open(env_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write("".join(f"{key}={values[key]}\n" for key in values))
    for line in defaulted:
        print(line)
    print(f"std init: wrote {env_path} (mode 600). Run `std doctor` to check it.")
    return 0
