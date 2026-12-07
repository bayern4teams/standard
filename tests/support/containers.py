"""Container fixtures (03-test-strategy.md §3). LOCKED after P0-S01.

Rules enforced here (03 §3):

- every image is started by its pinned digest (02 §1.2), and the running image digest is checked
  and recorded as a run fact (verify.sh puts it into verify.json);
- ports bind to one address only, and the binding is checked after start: 127.0.0.1, or
  STD_TEST_DOCKER_IP for a remote Docker (its LAN address, #247), which the fixtures also connect
  to. That includes testcontainers' Ryuk reaper, which `_ryuk` starts here (RT-OWN-21);
- containers carry the label `std.test=1` and a memory limit; each fixture removes only the
  containers it started. The cached `std-test-refdb-<key>` volume is kept (B4);
- `refdb_loaded` checks free disk first (G2).

Every password is drawn by `gen.secret()`, so verify.sh can scan the logs for it; so is
STD_TEST_DOCKER_IP (#201).
Fixtures fail (never skip) with a message that names the fix (J11).
"""

from __future__ import annotations

import atexit
import hashlib
import http.client
import json
import os
import shutil
import socket
import subprocess
import tarfile
import threading
import time
import uuid
from collections.abc import Iterator
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Protocol, cast
from urllib.parse import quote, urlsplit

import pytest

from support import gen
from support.cli import run_std
from support.evidence import REPO, record_fact, register_secret

LOOPBACK = "127.0.0.1"
# #247: the Docker host's address for published ports. Set per command, never in a file.
DOCKER_IP = os.environ.get("STD_TEST_DOCKER_IP") or LOOPBACK
if DOCKER_IP != LOOPBACK:
    register_secret(DOCKER_IP)
LABELS = {"std.test": "1"}

# 02 §1.2. Pinned by digest.
IMAGES: dict[str, tuple[str, str]] = {
    "refdb": (
        "pgvector/pgvector:0.8.7-pg17-trixie",
        "sha256:7a7e9f22015b67edb4bef5c59daeebcd7e74bfa570df6ce60ae01237c8648a84",
    ),
    "src_pg": (
        "postgres:16.15-trixie",
        "sha256:ca0bd484cb98bf4b24eb1010e73fb3fcbd6714d240fbc1a10eea5b7dbecb641d",
    ),
    "src_ch": (
        "clickhouse/clickhouse-server:26.8.2.7",
        "sha256:fa394da808cc53f76d0344429421d6c422a6ee85fe7450135c0e3cff4df9bcbb",
    ),
}
LIBPOSTAL_IMAGE = "normalization-libpostal:latest"
# Fallback path only (#296): used when STD_LIBPOSTAL_URL is unset. Owner accepted 2026-11-05
# (docs/implementation/cloud/HANDOFF.md Next action item 0; the image ID pin in 02 §1.2 is now
# 46bd74b69bcd per owner decision #295, 2026-12-06, superseding 99103e2b82da — the config digest
# below is UNCHANGED, which is why this constant does not move):
# local only, never rebuilt, retagged or deleted. The prefix of the image's config digest (owner,
# LIBPOSTAL-2, 2026-11-07), compared by image_config_digest.
LIBPOSTAL_IMAGE_ID = "673d476e6c91"
# #296: the primary path pins the STD_LIBPOSTAL_URL service by this model_sha256 — its /health
# must report exactly this value (the pinned local build's model, byte-identical outputs proven
# by the owner's batch comparison, docs/decision-log.md #296).
LIBPOSTAL_MODEL_SHA = "736a25416fdec0cd187777690aa6d7d3d2880d9087f4ecb92796f3a373011558"

# ponytail: memory limits are fixed starting values for the 15 GB cloud machine (60-cloud-run.md §1)
# and the owner's host; libpostal's 3g is from P0-S02. Raise them here if a fixture is OOM-killed.
MIGRATIONS = REPO / "src" / "standard" / "migrations"
MEM_LIMIT = {"refdb": "4g", "src_pg": "1g", "src_ch": "2g", "libpostal": "3g"}

START_TIMEOUT_S = 180
PGDATA = "/var/lib/postgresql/data"
LOADED_MARKER = f"{PGDATA}/std_test_loaded"

# Names of the fixture source databases in .env blocks (SRC_<NAME>_*, 02 §3.2).
SRC_PG_NAME = "TESTPG"
SRC_CH_NAME = "TESTCH"

GPU_KEYS = [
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
]


# --------------------------------------------------------------------------- owner .env (read only)


def repo_env() -> dict[str, str]:
    """KEY=VALUE pairs of the repository's .env, read only (GPU keys, STD_DATA_DIR)."""
    path = REPO / ".env"
    out: dict[str, str] = {}
    if not path.is_file():
        return out
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        value = value.split(" #", 1)[0].strip().strip('"').strip("'")
        out[key.strip()] = value
    return out


def std_data_dir() -> Path | None:
    value = os.environ.get("STD_DATA_DIR") or repo_env().get("STD_DATA_DIR", "")
    return Path(value) if value else None


def release_dir(source: str, version: str) -> Path:
    """The real release folder of 03 §9, or a failure that the cloud deferral check recognizes."""
    data_dir = std_data_dir()
    path = data_dir / "releases" / source / version if data_dir else None
    if path is None or not path.is_dir():
        where = f" (looked in {path})" if path else " (STD_DATA_DIR is not set)"
        pytest.fail(
            f"release {source}/{version} missing{where}: run `std refdata fetch --source {source}` "
            "(or the manual ESCO download, 90-owner-actions.md §2)",
            pytrace=False,
        )
    return path


# --------------------------------------------------------------------------- server handles


@dataclass
class PgServer:
    role: str
    host: str
    port: int
    admin_user: str
    admin_password: str
    database: str
    container: Any = field(repr=False)
    app_password: str = field(default="", repr=False)
    reader_password: str = field(default="", repr=False)

    def url(self, user: str, password: str, db: str) -> str:
        auth = f"{quote(user, safe='')}:{quote(password, safe='')}"
        return f"postgresql://{auth}@{self.host}:{self.port}/{quote(db, safe='')}"

    def admin_url(self, db: str = "postgres") -> str:
        return self.url(self.admin_user, self.admin_password, db)

    def app_url(self, db: str) -> str:
        return self.url("std_app", self.app_password, db)

    def reader_url(self, db: str = "stdref") -> str:
        return self.url("stdref_reader", self.reader_password, db)

    def __repr__(self) -> str:  # never print passwords
        return f"PgServer(role={self.role!r}, host={self.host!r}, port={self.port})"


@dataclass
class ChServer:
    host: str
    port: int  # HTTP
    user: str
    password: str = field(repr=False)
    database: str = "src"
    container: Any = field(default=None, repr=False)


@dataclass
class WorkDb:
    name: str
    server: PgServer

    def admin_url(self) -> str:
        return self.server.admin_url(self.name)

    def app_url(self) -> str:
        return self.server.app_url(self.name)


@dataclass
class HttpService:
    url: str
    api_key: str = field(default="", repr=False)
    env: dict[str, str] = field(default_factory=dict, repr=False)
    # Set on the #296 remote-libpostal path: the per-fixture counting-proxy log, one
    # `POST /parse` line per forwarded request (tests read the count from here). None elsewhere.
    count_log: Path | None = None


# --------------------------------------------------------------------------- container start


_REAPER: list[socket.socket] = []  # this process's connection to its Ryuk (at most one)


def _ryuk() -> None:
    """Start testcontainers' Ryuk reaper once per process: the pinned image of
    RYUK_CONTAINER_IMAGE (tests/conftest.py, #142), port 8080 on DOCKER_IP only (03 §3, RT-OWN-21).

    It does what testcontainers' own Reaper does, which tests/conftest.py disables because that one
    publishes 8080 on every interface: Ryuk removes the containers labelled with this session's ID
    once this process's connection closes, also after a crash. At a normal exit the connection is
    closed and Ryuk is stopped, as testcontainers does.
    """
    if _REAPER:
        return
    from testcontainers.core.config import testcontainers_config as tc
    from testcontainers.core.labels import LABEL_SESSION_ID, SESSION_ID

    # The daemon's socket on its own host. tc.ryuk_docker_socket is the local end of DOCKER_HOST,
    # which on a remote Docker is the tunnel's path on this machine.
    # shortcut: a remote Docker is assumed to listen on /var/run/docker.sock (the tunnel's far
    # end, GUIDE §3.3); set TESTCONTAINERS_DOCKER_SOCKET_OVERRIDE if a remote one does not.
    socket_path = tc.ryuk_docker_socket
    if DOCKER_IP != LOOPBACK and not os.environ.get("TESTCONTAINERS_DOCKER_SOCKET_OVERRIDE"):
        socket_path = "/var/run/docker.sock"
    c = _start(
        "ryuk",
        tc.ryuk_image,
        port=8080,
        env={"RYUK_RECONNECTION_TIMEOUT": tc.ryuk_reconnection_timeout},
        digest=tc.ryuk_image.partition("@")[2] or None,
        volumes=[(socket_path, "/var/run/docker.sock", "rw")],
        extra={"privileged": tc.ryuk_privileged, "auto_remove": True},
        name=f"testcontainers-ryuk-{SESSION_ID}",
    )
    port, error = _host_port(c, 8080), None
    for _ in range(50):
        s = socket.socket()
        s.settimeout(1)
        try:
            s.connect((DOCKER_IP, port))
        except OSError as e:
            s.close()
            error = e
            time.sleep(0.5)
            continue
        s.sendall(f"label={LABEL_SESSION_ID}={SESSION_ID}\r\n".encode())
        _REAPER.append(s)
        atexit.register(_stop_ryuk, c, os.getpid())
        return
    c.stop()
    pytest.fail(f"ryuk: no connection to DOCKER_IP port {port} ({error}); logs:\n{_logs_tail(c)}")


def _stop_ryuk(c: Any, pid: int) -> None:
    if os.getpid() != pid:  # a forked child (mutmut) inherits the handler; only the starter stops
        return
    _REAPER.pop().close()
    c.stop()  # Ryuk waits RYUK_RECONNECTION_TIMEOUT after the close, so it is still there


def _start(
    role: str,
    image: str,
    *,
    port: int,
    env: dict[str, str],
    digest: str | None,
    volumes: list[tuple[str, str, str]] | None = None,
    extra: dict[str, Any] | None = None,
    name: str | None = None,
) -> Any:
    from testcontainers.core.container import DockerContainer

    if role != "ryuk":
        _ryuk()
    c = DockerContainer(image, name=name)
    c.with_envs(**env)
    # docker-py takes (host_ip, host_port); None picks a free port. One address only (03 §3, #105).
    ports: dict[str, Any] = c.ports
    ports[f"{port}/tcp"] = (DOCKER_IP, None)
    for host, target, mode in volumes or []:
        c.with_volume_mapping(host, target, mode)
    c.with_kwargs(labels=dict(LABELS), mem_limit=MEM_LIMIT.get(role), **(extra or {}))
    c.start()
    try:
        _check_started(c, role, image, port, digest)
    except BaseException:
        c.stop()
        raise
    return c


def _check_started(c: Any, role: str, image: str, port: int, digest: str | None) -> None:
    wrapped = c.get_wrapped_container()
    wrapped.reload()
    bindings = wrapped.attrs["NetworkSettings"]["Ports"].get(f"{port}/tcp") or []
    ips = {b.get("HostIp") for b in bindings}
    if ips != {DOCKER_IP}:  # the message never prints DOCKER_IP, a secret (#201)
        pytest.fail(
            f"{role}: port {port} is bound to {sorted(ips - {DOCKER_IP})}, not only DOCKER_IP"
        )
    running = c.get_docker_client().client.images.get(wrapped.attrs["Image"])
    if digest is not None:
        repo_digests = running.attrs.get("RepoDigests") or []
        if not any(d.endswith("@" + digest) for d in repo_digests):
            pytest.fail(
                f"{role}: running image digests {repo_digests} do not include the pinned {digest} "
                "(02 §1.2); pull the pinned image or ask the owner"
            )
        record_fact("image", role, image)
    else:
        record_fact("image", role, running.id)


def _host_port(c: Any, port: int) -> int:
    return int(c.get_exposed_port(port))


def _logs_tail(c: Any, n: int = 30) -> str:
    out, err = c.get_logs()
    text = (out or b"").decode(errors="replace") + (err or b"").decode(errors="replace")
    return "\n".join(text.splitlines()[-n:])


def _wait_pg(c: Any, role: str, user: str, db: str) -> None:
    """Wait until the final server accepts TCP (during init it listens on a socket only)."""
    deadline = time.monotonic() + START_TIMEOUT_S
    wrapped = c.get_wrapped_container()
    while time.monotonic() < deadline:
        wrapped.reload()
        if wrapped.status not in ("created", "running"):
            pytest.fail(f"{role}: container stopped while starting; logs:\n{_logs_tail(c)}")
        rc, _ = wrapped.exec_run(["pg_isready", "-h", LOOPBACK, "-p", "5432", "-U", user, "-d", db])
        if rc == 0:
            return
        time.sleep(1)
    pytest.fail(f"{role}: not ready within {START_TIMEOUT_S} s; logs:\n{_logs_tail(c)}")


def _connect_check(url: str, role: str) -> None:
    import psycopg

    last: Exception | None = None
    for _ in range(30):
        try:
            with psycopg.connect(url, connect_timeout=5) as conn:
                conn.execute("SELECT 1")
            return
        except psycopg.OperationalError as e:  # the port mapping can lag the server by a moment
            last = e
            time.sleep(1)
    pytest.fail(f"{role}: cannot connect from the host: {type(last).__name__}")


# --------------------------------------------------------------------------- .env for the app


def write_env(
    folder: Path,
    *,
    refdb: PgServer | None = None,
    work_db: str | None = None,
    src_pg: PgServer | None = None,
    src_ch: ChServer | None = None,
    argilla: HttpService | None = None,
    libpostal: HttpService | None = None,
) -> Path:
    """Write folder/.env (mode 600) with the keys of 02 §3.2, pointing at the given containers."""
    folder.mkdir(parents=True, exist_ok=True)
    owner = repo_env()
    data_dir = std_data_dir()
    lines = {
        "STD_DATA_DIR": str(data_dir) if data_dir else "",
        "BACKUP_DIR": str(folder / "backups"),
        "STD_ADMIN_URL": refdb.admin_url("postgres") if refdb else "",
        "STD_REF_URL": refdb.app_url("stdref") if refdb else "",
        "STD_WORK_URL": refdb.app_url(work_db or "stdwork") if refdb else "",
        "STD_REF_READER_PASSWORD": refdb.reader_password if refdb else "",
        "STD_ARGILLA_URL": argilla.url if argilla else "",
        "STD_ARGILLA_API_KEY": argilla.api_key if argilla else "",
        "STD_ARGILLA_WORKSPACE": argilla.env.get("WORKSPACE", "standard")
        if argilla
        else "standard",
        "STD_LIBPOSTAL_URL": libpostal.url if libpostal else "",
    }
    for key in GPU_KEYS:
        lines[key] = owner.get(key, "")
    from support.evidence import register_secret

    register_secret(lines["STD_GPU_API_KEY"])
    if src_pg:
        lines.update(
            _src_block(
                SRC_PG_NAME,
                "postgres",
                src_pg.host,
                src_pg.port,
                src_pg.database,
                src_pg.admin_user,
                src_pg.admin_password,
            )
        )
    if src_ch:
        lines.update(
            _src_block(
                SRC_CH_NAME,
                "clickhouse",
                src_ch.host,
                src_ch.port,
                src_ch.database,
                src_ch.user,
                src_ch.password,
            )
        )
    path = folder / ".env"
    path.write_text("".join(f"{k}={v}\n" for k, v in lines.items()), encoding="utf-8")
    path.chmod(0o600)
    return path


def _src_block(
    name: str, kind: str, host: str, port: int, db: str, user: str, pw: str
) -> dict[str, str]:
    p = f"SRC_{name}_"
    return {
        p + "KIND": kind,
        p + "HOST": host,
        p + "PORT": str(port),
        p + "DATABASE": db,
        p + "USER": user,
        p + "PASSWORD": pw,
        p + "SECURE": "false",
    }


def _run_or_fail(args: list[str], env_file: Path, what: str) -> None:
    r = run_std(args, env_file)
    if r.returncode != 0:
        tail = "\n".join((r.stderr or "").splitlines()[-20:])
        pytest.fail(f"{what}: `std {' '.join(args)}` exited {r.returncode}:\n{tail}", pytrace=False)


# --------------------------------------------------------------------------- refdb


def _start_refdb(volume: str | None) -> PgServer:
    init = REPO / "docker" / "refdb" / "init"
    if not init.is_dir():
        pytest.fail(
            f"{init} missing: the refdb init scripts are created in P0-S02 (10-phase-0.md)",
            pytrace=False,
        )
    image, digest = IMAGES["refdb"]
    admin_pw, app_pw, reader_pw = gen.secret(), gen.secret(), gen.secret()
    env = {
        "POSTGRES_USER": "std_admin",
        "POSTGRES_PASSWORD": admin_pw,
        "POSTGRES_DB": "std",
        "STD_APP_PASSWORD": app_pw,
        "STDREF_READER_PASSWORD": reader_pw,
    }
    volumes = [(str(init), "/docker-entrypoint-initdb.d", "ro")]
    if volume:
        volumes.append((volume, PGDATA, "rw"))
    c = _start(
        "refdb",
        f"{image}@{digest}",
        port=5432,
        env=env,
        digest=digest,
        volumes=volumes,
        extra={"shm_size": "1g"},
    )
    try:
        _wait_pg(c, "refdb", "std_admin", "postgres")
        srv = PgServer(
            "refdb",
            DOCKER_IP,
            _host_port(c, 5432),
            "std_admin",
            admin_pw,
            "std",
            c,
            app_password=app_pw,
            reader_password=reader_pw,
        )
        if volume:
            _reset_refdb_passwords(srv)
        _connect_check(srv.admin_url("postgres"), "refdb")
    except BaseException:
        c.stop()
        raise
    return srv


def _reset_refdb_passwords(srv: PgServer) -> None:
    """A reused volume keeps the roles of its first start; give them this session's passwords.

    Runs psql inside the container over the local socket; the passwords travel in the exec
    environment and as psql variables, never in the SQL text.
    """
    script = (
        "psql -v ON_ERROR_STOP=1 -q -U std_admin -d postgres "
        '-v a="$A" -v b="$B" -v c="$C" <<\'EOF\'\n'
        "ALTER ROLE std_admin PASSWORD :'a';\n"
        "ALTER ROLE std_app PASSWORD :'b';\n"
        "ALTER ROLE stdref_reader PASSWORD :'c';\n"
        "EOF\n"
    )
    rc, _ = srv.container.get_wrapped_container().exec_run(
        ["sh", "-c", script],
        environment={"A": srv.admin_password, "B": srv.app_password, "C": srv.reader_password},
    )
    if rc != 0:
        pytest.fail(
            "refdb_loaded: resetting role passwords on the reused volume failed", pytrace=False
        )


@pytest.fixture(scope="session")
def refdb(tmp_path_factory: pytest.TempPathFactory) -> Iterator[PgServer]:
    """pgvector pg17 with docker/refdb/init, then `std db migrate`."""
    srv = _start_refdb(volume=None)
    try:
        env_file = write_env(tmp_path_factory.mktemp("refdb-env"), refdb=srv)
        _run_or_fail(["db", "migrate"], env_file, "refdb")
        yield srv
    finally:
        srv.container.stop()


def _manifests(data_dir: Path) -> list[Path]:
    return sorted((data_dir / "releases").glob("*/*/MANIFEST.json"))


def refdb_cache_key(data_dir: Path, migrations_dir: Path = MIGRATIONS) -> str:
    """The 8 hex digits of the cached volume name: the release manifests and every migration
    file (relative path + bytes), so a changed or renamed migration never reuses one."""
    h = hashlib.sha256()
    for m in _manifests(data_dir):
        h.update(str(m.relative_to(data_dir)).encode() + b"\0" + m.read_bytes() + b"\0")
    for f in sorted(p for p in migrations_dir.rglob("*") if p.is_file()):
        h.update(str(f.relative_to(migrations_dir)).encode() + b"\0" + f.read_bytes() + b"\0")
    return h.hexdigest()[:8]


def _active_releases(manifests: list[Path]) -> list[tuple[str, str]]:
    """Per source, the release with the newest MANIFEST `retrieved_at` (P0-S06 manifest format)."""
    newest: dict[str, tuple[str, str]] = {}
    for m in manifests:
        source, version = m.parent.parent.name, m.parent.name
        retrieved = str(json.loads(m.read_text(encoding="utf-8")).get("retrieved_at", ""))
        if source not in newest or retrieved > newest[source][1]:
            newest[source] = (version, retrieved)
    return [(s, v) for s, (v, _) in sorted(newest.items())]


def _folder_bytes(path: Path) -> int:
    return sum(p.stat().st_size for p in path.rglob("*") if p.is_file())


def _docker_root() -> Path:
    r = subprocess.run(
        ["docker", "info", "--format", "{{.DockerRootDir}}"],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    root = Path(r.stdout.strip() or "/")
    return root if root.exists() else Path("/")


@pytest.fixture(scope="session")
def refdb_loaded(tmp_path_factory: pytest.TempPathFactory) -> Iterator[PgServer]:
    """refdb on the named volume std-test-refdb-<key>, with every active release loaded.

    The key hashes the release manifests and the migration files (`refdb_cache_key`). Reused across
    sessions while it is unchanged; a new key gives a new volume.
    Old volumes are never deleted here (B2, B4).
    """
    data_dir = std_data_dir()
    if data_dir is None or not (data_dir / "releases").is_dir():
        pytest.fail(
            "refdb_loaded: STD_DATA_DIR/releases not found: set STD_DATA_DIR in .env (02 §3.2) and "
            "fetch the releases (`std refdata fetch`, 90-owner-actions.md §1-§2)",
            pytrace=False,
        )
    manifests = _manifests(data_dir)
    if not manifests:
        pytest.fail(
            f"refdb_loaded: no MANIFEST.json under {data_dir / 'releases'}: run "
            "`std refdata fetch --source <source>`",
            pytrace=False,
        )
    volume = f"std-test-refdb-{refdb_cache_key(data_dir)}"

    needed = 3 * _folder_bytes(data_dir / "releases")
    free = shutil.disk_usage(_docker_root()).free
    if free < needed:
        pytest.fail(
            f"refdb_loaded: free disk {free / 1e9:.1f} GB is below the needed "
            f"{needed / 1e9:.1f} GB "
            "(3x the release folder, 03 §3, G2); free space before the full load",
            pytrace=False,
        )

    exists = (
        subprocess.run(
            ["docker", "volume", "inspect", volume], capture_output=True, timeout=30, check=False
        ).returncode
        == 0
    )
    if not exists:
        subprocess.run(
            ["docker", "volume", "create", "--label", "std.test=1", volume],
            capture_output=True,
            timeout=30,
            check=True,
        )
    srv = _start_refdb(volume=volume)
    try:
        wrapped = srv.container.get_wrapped_container()
        loaded = wrapped.exec_run(["test", "-f", LOADED_MARKER])[0] == 0
        if exists and not loaded:
            pytest.fail(
                f"refdb_loaded: volume {volume} exists but its load never finished; ask the owner "
                f"to remove it (`docker volume rm {volume}`, B2) and rerun",
                pytrace=False,
            )
        if not loaded:
            env_file = write_env(tmp_path_factory.mktemp("refdb-loaded-env"), refdb=srv)
            _run_or_fail(["db", "migrate"], env_file, "refdb_loaded")
            for source, version in _active_releases(manifests):
                _run_or_fail(
                    ["refdata", "load", "--source", source, "--version", version],
                    env_file,
                    "refdb_loaded",
                )
            if (
                wrapped.exec_run(["sh", "-c", f"date -u > {LOADED_MARKER}"], user="postgres")[0]
                != 0
            ):
                pytest.fail("refdb_loaded: could not write the load marker", pytrace=False)
        record_fact("refdb_volume", volume, "reused" if loaded else "loaded")
        yield srv
    finally:
        srv.container.stop(delete_volume=False)


@pytest.fixture
def work_db(refdb: PgServer, tmp_path: Path) -> Iterator[WorkDb]:
    """A fresh stdwork_<rand> database on refdb, migrated (per-test work state)."""
    import psycopg
    from psycopg import sql

    name = f"stdwork_{uuid.uuid4().hex[:12]}"
    ident = sql.Identifier(name)
    with psycopg.connect(refdb.admin_url("postgres"), autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE DATABASE {} OWNER std_admin").format(ident))
    try:
        with psycopg.connect(refdb.admin_url("postgres"), autocommit=True) as conn:
            # The same database-level rules and extensions as stdwork in docker/refdb/init (P0-S02).
            conn.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(ident))
            conn.execute(
                sql.SQL("GRANT CONNECT, TEMPORARY ON DATABASE {} TO std_app").format(ident)
            )
        with psycopg.connect(refdb.admin_url(name), autocommit=True) as conn:
            conn.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
            conn.execute("CREATE EXTENSION IF NOT EXISTS btree_gist")
        env = write_env(tmp_path / "work-db-env", refdb=refdb, work_db=name)
        _run_or_fail(["db", "migrate", "--target", "stdwork"], env, "work_db")
        yield WorkDb(name, refdb)
    finally:
        with psycopg.connect(refdb.admin_url("postgres"), autocommit=True) as conn:
            conn.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(ident))


@pytest.fixture
def env_file(
    request: pytest.FixtureRequest, refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> Path:
    """A temporary .env (mode 600) pointing at refdb, the test's work_db, and every other container
    fixture the test requested (src_pg, src_ch, argilla, libpostal). Fixture names are literals:
    check_no_mocks.py refuses a computed getfixturevalue name (RT-OWN-01)."""
    names = request.fixturenames
    return write_env(
        tmp_path / "env",
        refdb=refdb,
        work_db=work_db.name,
        src_pg=request.getfixturevalue("src_pg") if "src_pg" in names else None,
        src_ch=request.getfixturevalue("src_ch") if "src_ch" in names else None,
        argilla=request.getfixturevalue("argilla") if "argilla" in names else None,
        libpostal=request.getfixturevalue("libpostal") if "libpostal" in names else None,
    )


# --------------------------------------------------------------------------- source fixtures


@pytest.fixture(scope="session")
def src_pg() -> Iterator[PgServer]:
    """PostgreSQL 16.15: the fixture source database."""
    image, digest = IMAGES["src_pg"]
    pw = gen.secret()
    env = {"POSTGRES_USER": "src_admin", "POSTGRES_PASSWORD": pw, "POSTGRES_DB": "src"}
    c = _start("src_pg", f"{image}@{digest}", port=5432, env=env, digest=digest)
    try:
        _wait_pg(c, "src_pg", "src_admin", "src")
        srv = PgServer("src_pg", DOCKER_IP, _host_port(c, 5432), "src_admin", pw, "src", c)
        _connect_check(srv.admin_url("src"), "src_pg")
        yield srv
    finally:
        c.stop()


def _http_ok(port: int, path: str, headers: dict[str, str] | None = None) -> int:
    """HTTP status of GET http://<DOCKER_IP>:<port><path>, or 0 when nothing answers."""
    conn = http.client.HTTPConnection(DOCKER_IP, port, timeout=5)
    try:
        conn.request("GET", path, headers=headers or {})
        return conn.getresponse().status
    except (ConnectionError, TimeoutError, OSError, http.client.HTTPException):
        return 0
    finally:
        conn.close()


@pytest.fixture(scope="session")
def src_ch() -> Iterator[ChServer]:
    """ClickHouse 26.8.2.7: the fixture source database, over HTTP."""
    image, digest = IMAGES["src_ch"]
    pw = gen.secret()
    env = {
        "CLICKHOUSE_USER": "src_admin",
        "CLICKHOUSE_PASSWORD": pw,
        "CLICKHOUSE_DB": "src",
        "CLICKHOUSE_DEFAULT_ACCESS_MANAGEMENT": "1",
    }
    c = _start("src_ch", f"{image}@{digest}", port=8123, env=env, digest=digest)
    try:
        srv = ChServer(DOCKER_IP, _host_port(c, 8123), "src_admin", pw, "src", c)
        headers = {"X-ClickHouse-User": srv.user, "X-ClickHouse-Key": pw}
        deadline = time.monotonic() + START_TIMEOUT_S
        while _http_ok(srv.port, "/?query=SELECT%201", headers) != 200:
            if time.monotonic() > deadline:
                pytest.fail(f"src_ch: not ready within {START_TIMEOUT_S} s; logs:\n{_logs_tail(c)}")
            time.sleep(1)
        yield srv
    finally:
        c.stop()


# --------------------------------------------------------------------------- argilla, libpostal


def _env_example(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, _, value = line.partition("=")
            out[key.strip()] = value.split(" #", 1)[0].strip()
    return out


@pytest.fixture(scope="session")
def argilla(tmp_path_factory: pytest.TempPathFactory) -> Iterator[HttpService]:
    """The Argilla compose stack of docker/argilla/compose.yml under a test project name (marker
    `review`). Empty values of docker/argilla/.env.example are filled with fresh secrets;
    ARGILLA_PORT is a free port and the URL follows it."""
    compose = REPO / "docker" / "argilla" / "compose.yml"
    example = REPO / "docker" / "argilla" / ".env.example"
    if not compose.is_file() or not example.is_file():
        pytest.fail(f"{compose} or {example} missing: they are created in P0-S02", pytrace=False)
    env = {k: (v or gen.secret()) for k, v in _env_example(example).items()}
    with socket.socket() as s:  # a free port: the owner's own argilla may hold 6900 (ARGILLA-PORT)
        s.bind((LOOPBACK, 0))
        port = s.getsockname()[1]
    env["ARGILLA_PORT"] = str(port)
    env_path = tmp_path_factory.mktemp("argilla") / ".env"
    env_path.write_text("".join(f"{k}={v}\n" for k, v in env.items()), encoding="utf-8")
    env_path.chmod(0o600)
    project = f"std-test-argilla-{uuid.uuid4().hex[:8]}"
    base = ["docker", "compose", "-p", project, "-f", str(compose), "--env-file", str(env_path)]
    try:
        up = subprocess.run(
            [*base, "up", "-d", "--wait", "--wait-timeout", "300"],
            capture_output=True,
            text=True,
            timeout=900,
            check=False,
        )
        if up.returncode != 0:
            pytest.fail(
                f"argilla: `docker compose up` exited {up.returncode}:\n{up.stderr[-2000:]}",
                pytrace=False,
            )
        yield HttpService(url=f"http://{LOOPBACK}:{port}", api_key=env.get("API_KEY", ""), env=env)
    finally:
        subprocess.run([*base, "down", "-v"], capture_output=True, timeout=300, check=False)


def image_config_digest(image: str) -> str:
    """The config digest of a local image, or "" if Docker has no such image (LIBPOSTAL-2).

    The classic image store gives it as the image ID. The containerd image store gives the
    manifest digest as the ID (`Descriptor`); the config digest is in that manifest, which this
    reads from the `docker save` stream and then stops it (blobs come sorted by digest).
    """
    r = subprocess.run(
        ["docker", "image", "inspect", image],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    if r.returncode != 0:
        return ""
    info = json.loads(r.stdout)[0]
    manifest = (info.get("Descriptor") or {}).get("digest", "")
    if not manifest:
        return str(info["Id"])
    save = subprocess.Popen(["docker", "save", image], stdout=subprocess.PIPE)
    try:
        with tarfile.open(fileobj=save.stdout, mode="r|") as tar:
            for member in tar:
                if member.name == "blobs/sha256/" + manifest.removeprefix("sha256:"):
                    blob = tar.extractfile(member)
                    return str(json.load(blob).get("config", {}).get("digest", "")) if blob else ""
    finally:
        save.kill()
        save.wait()
    return ""


def _libpostal_health(url: str) -> tuple[int, str]:
    """(HTTP status, model_sha256) of GET <url>/health; (0, "") when nothing answers or the body
    is not the expected JSON. Short timeout: a live service answers at once (#296)."""
    parts = urlsplit(url)
    secure = parts.scheme == "https"
    if not parts.hostname:
        return 0, ""
    conn_cls = http.client.HTTPSConnection if secure else http.client.HTTPConnection
    conn = conn_cls(parts.hostname, parts.port or (443 if secure else 80), timeout=5)
    try:
        conn.request("GET", "/health")
        resp = conn.getresponse()
        body = resp.read()
        try:
            sha = str(json.loads(body).get("model_sha256", ""))
        except ValueError:
            sha = ""
        return resp.status, sha
    except (ConnectionError, TimeoutError, OSError, http.client.HTTPException):
        return 0, ""
    finally:
        conn.close()


_HOP_BY_HOP = frozenset(
    {
        "connection",
        "keep-alive",
        "proxy-connection",
        "te",
        "trailer",
        "transfer-encoding",
        "upgrade",
    }
)


class _ProxyUpstream(Protocol):
    """What the handler reads off its server: the real service and the counting log."""

    upstream: tuple[str, int, bool]
    count_log: Path

    def log_parse_call(self, line: str) -> None: ...


class _CountingProxyHandler(BaseHTTPRequestHandler):
    """Forwards one request verbatim to the real libpostal service (same method, path, body
    bytes; same status and response bytes back) and logs each forwarded `POST /parse`."""

    def _forward(self) -> None:
        proxy = cast(_ProxyUpstream, self.server)
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else b""
        host, port, secure = proxy.upstream
        conn_cls = http.client.HTTPSConnection if secure else http.client.HTTPConnection
        conn = conn_cls(host, port, timeout=60)
        try:
            headers = {k: v for k, v in self.headers.items() if k.lower() not in _HOP_BY_HOP}
            headers["Host"] = f"{host}:{port}"
            conn.request(self.command, self.path, body=body, headers=headers)
            resp = conn.getresponse()
            payload = resp.read()  # reads to EOF (dechunks); bytes stay as the service sent them
        finally:
            conn.close()
        if self.command == "POST" and urlsplit(self.path).path == "/parse":
            proxy.log_parse_call("POST /parse")
        self.send_response(resp.status)
        for k, v in resp.getheaders():
            if k.lower() not in _HOP_BY_HOP and k.lower() != "content-length":
                self.send_header(k, v)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    do_GET = do_POST = do_PUT = do_DELETE = do_HEAD = do_PATCH = _forward

    def log_message(self, format: str, *args: Any) -> None:  # no stderr access log
        pass


class _CountingProxy(ThreadingHTTPServer):
    """Stdlib counting proxy in front of the #296 service: bound to 127.0.0.1 on an ephemeral
    port, one thread per request (daemon), one `POST /parse` log line per forwarded parse."""

    daemon_threads = True

    def __init__(self, upstream_url: str, count_log: Path) -> None:
        parts = urlsplit(upstream_url)
        secure = parts.scheme == "https"
        host = parts.hostname or LOOPBACK
        self.upstream = (host, parts.port or (443 if secure else 80), secure)
        self.count_log = count_log
        self._log_lock = threading.Lock()
        super().__init__((LOOPBACK, 0), _CountingProxyHandler)

    @property
    def url(self) -> str:
        return f"http://{LOOPBACK}:{self.server_address[1]}"

    def log_parse_call(self, line: str) -> None:
        with self._log_lock, self.count_log.open("a", encoding="utf-8") as f:
            f.write(line + "\n")


@pytest.fixture(scope="session")
def libpostal(tmp_path_factory: pytest.TempPathFactory) -> Iterator[HttpService]:
    """normalization-libpostal; marker `libpostal`. #296 primary path: the long-running libpostal
    service on the benchmark box, configured by STD_LIBPOSTAL_URL (.env only, never committed) and
    pinned by /health model_sha256 == LIBPOSTAL_MODEL_SHA — accepted => zero containers started.
    URL set but service not usable => fail, never a silent fallback (explicit over implicit).
    URL unset => the documented fallback for machines without the service: a local container of
    the pinned image (#104, #295), checked by config digest.

    On the primary path the fixture yields a counting proxy in front of the service: it keeps the
    server-side count property (#296 harness-side, independent of std's own log) — every request
    is forwarded unchanged and every forwarded `POST /parse` is one line of `count_log`, so
    helpers can count parses without `docker logs`, which a remote service does not have.
    """
    url = os.environ.get("STD_LIBPOSTAL_URL") or repo_env().get("STD_LIBPOSTAL_URL", "")
    if url:
        status, sha = _libpostal_health(url)
        if status != 200 or sha != LIBPOSTAL_MODEL_SHA:
            pytest.fail(
                "libpostal: STD_LIBPOSTAL_URL is set but the service is not usable "
                f"(health 200 + model_sha256 {LIBPOSTAL_MODEL_SHA} required) — "
                "fix the service or unset the var (#296)",
                pytrace=False,
            )
        count_log = tmp_path_factory.mktemp("libpostal-proxy") / "parse_calls.log"
        count_log.touch()
        proxy = _CountingProxy(url, count_log)
        threading.Thread(target=proxy.serve_forever, daemon=True).start()
        try:
            yield HttpService(url=proxy.url, count_log=count_log)
        finally:
            proxy.shutdown()
            proxy.server_close()
        return
    r = subprocess.run(
        ["docker", "image", "inspect", LIBPOSTAL_IMAGE, "--format", "{{.Id}}"],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    image_id = r.stdout.strip()
    digest = image_config_digest(LIBPOSTAL_IMAGE)
    if r.returncode != 0 or not digest.removeprefix("sha256:").startswith(LIBPOSTAL_IMAGE_ID):
        pytest.fail(
            f"{LIBPOSTAL_IMAGE}: config digest {digest or 'missing'} is not {LIBPOSTAL_IMAGE_ID}: "
            "image changed, ask owner (#104)",
            pytrace=False,
        )
    c = _start("libpostal", image_id, port=8081, env={}, digest=None)
    try:
        port = _host_port(c, 8081)
        url = f"http://{DOCKER_IP}:{port}"
        deadline = time.monotonic() + 300
        while _http_ok(port, "/health") != 200:
            if time.monotonic() > deadline:
                pytest.fail(f"libpostal: /health not 200 within 300 s; logs:\n{_logs_tail(c)}")
            time.sleep(2)
        yield HttpService(url=url, count_log=None)
    finally:
        c.stop()
