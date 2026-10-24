"""P0-S01 contract tests T01-T03 and T10: settings, .env rules, secret handling (10-phase-0.md).

`standard.*` is imported inside the test bodies (03 §2), so collection works before the code exists.
"""

from __future__ import annotations

import contextlib
import json
import os
import socket
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from support import gen
from support.cli import REPO, run_std

# Keys of 02 §3.2 that Settings reads from the environment as well as from .env.
SETTINGS_KEYS = [
    "STD_DATA_DIR",
    "BACKUP_DIR",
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
    "STD_ARGILLA_URL",
    "STD_ARGILLA_API_KEY",
    "STD_ARGILLA_WORKSPACE",
    "STD_LIBPOSTAL_URL",
    "STD_GROUND_TRUTH_DIR",
]


def closed_port() -> int:
    """A loopback port with nothing listening (bound once, then released)."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def base_env(tmp_path: Path) -> dict[str, str]:
    """The 02 §3.2 keys, pointing the reference server at a closed loopback port."""
    port = closed_port()
    env = {k: "" for k in SETTINGS_KEYS}
    env.update(
        {
            "STD_DATA_DIR": str(tmp_path / "data"),
            "BACKUP_DIR": str(tmp_path / "backups"),
            "STD_ADMIN_URL": f"postgresql://std_admin:@127.0.0.1:{port}/postgres",
            "STD_REF_URL": f"postgresql://std_app:@127.0.0.1:{port}/stdref",
            "STD_WORK_URL": f"postgresql://std_app:@127.0.0.1:{port}/stdwork",
            "STD_GPU_CONNECT_TIMEOUT_S": "5",
            "STD_GPU_READ_TIMEOUT_S": "120",
            "STD_GPU_MAX_RETRIES": "5",
            "STD_GPU_MAX_CONCURRENCY": "4",
            "STD_ARGILLA_URL": "http://127.0.0.1:6900",
            "STD_ARGILLA_WORKSPACE": "standard",
            "STD_LIBPOSTAL_URL": "http://127.0.0.1:8090",
            "STD_GROUND_TRUTH_DIR": str(tmp_path / "ground-truth"),
        }
    )
    return env


def src_block(name: str, kind: str, password: str) -> dict[str, str]:
    p = f"SRC_{name}_"
    return {
        p + "KIND": kind,
        p + "HOST": "127.0.0.1",
        p + "PORT": str(closed_port()),
        p + "DATABASE": "db_" + name.lower(),
        p + "USER": "user_" + name.lower(),
        p + "PASSWORD": password,
        p + "SECURE": "false",
    }


def write_env(folder: Path, values: dict[str, str], mode: int) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / ".env"
    path.write_text("".join(f"{k}={v}\n" for k, v in values.items()), encoding="utf-8")
    path.chmod(mode)
    return path


@contextlib.contextmanager
def working_dir(path: Path) -> Iterator[None]:
    """Settings() reads .env from the working directory (02 §3.1)."""
    old = Path.cwd()
    os.chdir(path)
    try:
        yield
    finally:
        os.chdir(old)


def settings_env_in_process() -> list[str]:
    """Settings keys or SRC_* blocks set in this process (they would override .env)."""
    return sorted(k for k in os.environ if k.startswith("SRC_") or k in SETTINGS_KEYS)


def test_P0_S01_T01_env_mode_644_is_refused(tmp_path: Path) -> None:
    env_file = write_env(tmp_path / "app", base_env(tmp_path), 0o644)

    r = run_std(["db", "status"], env_file)

    assert r.returncode != 0, (
        f"std db status accepted a .env with mode 644; stdout={r.stdout[-500:]!r}"
    )
    assert "chmod 600" in r.stderr, (
        f"stderr does not name the fix `chmod 600`: {r.stderr[-1000:]!r}"
    )


def test_P0_S01_T02_settings_discovers_source_blocks_and_hides_passwords(tmp_path: Path) -> None:
    pw_a, pw_b = gen.secret(24), gen.secret(24)
    values = base_env(tmp_path)
    values.update(src_block("A", "postgres", pw_a))
    values.update(src_block("B", "clickhouse", pw_b))
    folder = tmp_path / "app"
    write_env(folder, values, 0o600)
    assert settings_env_in_process() == [], (
        "the test process must not set Settings keys or SRC_* blocks"
    )

    from standard.config import Settings

    with working_dir(folder):
        settings = Settings()

    assert set(settings.sources) == {"a", "b"}
    assert settings.sources["a"].kind == "postgres"
    assert settings.sources["b"].kind == "clickhouse"
    text = repr(settings) + str(settings)
    assert pw_a not in text, "repr(settings) contains the SRC_A password"
    assert pw_b not in text, "repr(settings) contains the SRC_B password"


def test_P0_S01_T03_unknown_source_kind_lists_allowed_kinds(tmp_path: Path) -> None:
    values = base_env(tmp_path)
    values.update(src_block("X", "oracle", gen.secret(24)))
    folder = tmp_path / "app"
    write_env(folder, values, 0o600)
    assert settings_env_in_process() == [], (
        "the test process must not set Settings keys or SRC_* blocks"
    )

    from standard.config import Settings

    with working_dir(folder), pytest.raises((Exception, SystemExit)) as excinfo:
        Settings()

    assert "postgres, clickhouse" in str(excinfo.value), f"message: {excinfo.value}"


CHILD_ENV_SCRIPT = (
    "import json, sys\n"
    "sys.path.insert(0, sys.argv[1])\n"
    "from support.cli import child_env\n"
    "print(json.dumps(child_env()))\n"
)


def test_P0_S01_T10_verbose_connect_failure_does_not_leak_password(tmp_path: Path) -> None:
    password, ref_password = gen.secret(24), gen.secret(24)
    values = base_env(tmp_path)
    values.update(src_block("A", "postgres", password))
    # `std db status` connects only to STD_REF_URL, so only its password can reach a connection
    # error (#146); the port is closed, so the connection fails.
    values["STD_REF_URL"] = f"postgresql://u:{ref_password}@127.0.0.1:{closed_port()}/db"
    env_file = write_env(tmp_path / "app", values, 0o600)

    # The CLI must really run (02 §4: one argparse program with sub-commands, `db` among them);
    # otherwise "no password in the output" would hold for a missing program too.
    helped = run_std(["--help"], env_file)
    assert helped.returncode == 0, f"`std --help` failed: {helped.stderr[-1000:]!r}"
    assert "db" in helped.stdout, (
        f"`std --help` does not list the db commands: {helped.stdout[-1000:]!r}"
    )

    r = run_std(["db", "status", "--verbose"], env_file)

    assert r.returncode != 0, "std db status succeeded although the reference server port is closed"
    assert password not in r.stdout, "the SRC_A password appears on stdout"
    assert password not in r.stderr, "the SRC_A password appears on stderr"
    assert ref_password not in r.stdout, "the STD_REF_URL password appears on stdout"
    assert ref_password not in r.stderr, "the STD_REF_URL password appears on stderr"

    # The child environment run_std builds (#147, RT-OWN-28b): pydantic-settings reads names in
    # any case, and BACKUP_DIR has no prefix (02 §3.2), so none of these may reach `std`. It is
    # read in a fresh interpreter started with them set, so this process stays unchanged.
    planted = {
        name: gen.secret(24)
        for name in (
            "BACKUP_DIR",
            "backup_dir",
            "std_ref_url",
            "Std_Data_Dir",
            "src_a_password",
            "Src_A_Kind",
        )
    }
    unrelated = {"P0_S01_T10_UNRELATED": gen.secret(24)}
    caller = {
        k: v
        for k, v in os.environ.items()
        if not (k.upper().startswith(("STD_", "SRC_")) or k.upper() == "BACKUP_DIR")
    }
    shown = subprocess.run(
        [sys.executable, "-c", CHILD_ENV_SCRIPT, str(REPO / "tests")],
        env={**caller, **planted, **unrelated},
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert shown.returncode == 0, shown.stderr[-2000:]
    child = json.loads(shown.stdout)
    assert sorted(set(planted) & set(child)) == [], "child_env() keeps settings keys"
    assert child.get("P0_S01_T10_UNRELATED") == unrelated["P0_S01_T10_UNRELATED"]
