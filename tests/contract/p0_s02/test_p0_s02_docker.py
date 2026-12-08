"""P0-S02 contract tests T01-T08: the Docker services (10-phase-0.md P0-S02).

The compose files under docker/ are the code under test. Every compose run happens in the test body
(the `ComposeStack.up` call), never in a fixture's setup: before P0-S02 the files are missing, and
that must fail the test (a strict xfail while the step is pending), not error its setup (03 §2).

Each compose run uses a copy of docker/<service>/ in a temporary folder with its own `.env` and a
`std-test-*` project name, so it never reads or touches the owner's docker/<service>/.env or the
owner's running stack (B4, B5). Passwords come from `gen.secret()` (registered for the log scan).
"""

from __future__ import annotations

import http.client
import json
import os
import re
import shutil
import socket
import subprocess
import time
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import psycopg
import pytest
import yaml
from psycopg import sql
from support import gen
from support.containers import (
    LIBPOSTAL_IMAGE,
    LIBPOSTAL_IMAGE_ID,
    LIBPOSTAL_MODEL_SHA,
    LOOPBACK,
    START_TIMEOUT_S,
    PgServer,
    _libpostal_health,
    image_config_digest,
    repo_env,
)
from support.evidence import REPO, save_sql

DOCKER = REPO / "docker"
SERVICES = ["refdb", "argilla", "libpostal"]
PGDATA = "/var/lib/postgresql/data"


# --------------------------------------------------------------------------- helpers


def _env_example(path: Path) -> dict[str, str]:
    """KEY=VALUE pairs of a .env.example (the same reading as support.containers)."""
    out: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, _, value = line.partition("=")
            out[key.strip()] = value.split(" #", 1)[0].strip()
    return out


def _free_port() -> int:
    with socket.socket() as s:
        s.bind((LOOPBACK, 0))
        port: int = s.getsockname()[1]
        return port


def _copy_service(service: str, dest: Path) -> Path:
    """docker/<service>/ copied to dest/<service>/ without any .env; fails if compose.yml is
    missing."""
    src = DOCKER / service
    compose = src / "compose.yml"
    if not compose.is_file():
        pytest.fail(f"{compose} missing: it is created in P0-S02 (10-phase-0.md)", pytrace=False)
    copy = dest / service
    shutil.copytree(src, copy, ignore=shutil.ignore_patterns(".env"))
    return copy


def _write_env(folder: Path, values: dict[str, str]) -> None:
    path = folder / ".env"
    path.write_text("".join(f"{k}={v}\n" for k, v in values.items()), encoding="utf-8")
    path.chmod(0o600)


def _compose(
    folder: Path, project: str, *args: str, timeout: int = 900
) -> subprocess.CompletedProcess[str]:
    """`docker compose` on folder/compose.yml with folder/.env; the shell environment cannot
    override a key of that .env (compose gives the shell precedence over .env)."""
    env_keys = set(_env_example(folder / ".env")) if (folder / ".env").is_file() else set()
    child_env = {k: v for k, v in os.environ.items() if k not in env_keys}
    return subprocess.run(
        [
            "docker",
            "compose",
            "-p",
            project,
            "--project-directory",
            str(folder),
            "-f",
            str(folder / "compose.yml"),
            *args,
        ],
        cwd=folder,
        env=child_env,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


class ComposeStack:
    """One compose stack of a copied docker/<service>/ folder, started by `up()` in a test body."""

    def __init__(self, service: str, base: Path) -> None:
        self.service = service
        self.base = base
        self.project = f"std-test-{service}-{uuid.uuid4().hex[:8]}"
        self.folder: Path | None = None
        self.env: dict[str, str] = {}
        self.started_at = 0.0
        self._error = ""

    def up(self, values: dict[str, str], *up_args: str, pull: bool = True) -> None:
        """Copy the folder, write .env = .env.example overlaid with `values`, pull (so the start
        time excludes the download), `up -d`."""
        if self._error:
            pytest.fail(self._error, pytrace=False)
        if self.folder is not None:
            return
        folder = _copy_service(self.service, self.base)
        example = folder / ".env.example"
        self.env = {**(_env_example(example) if example.is_file() else {}), **values}
        _write_env(folder, self.env)
        self.folder = folder
        steps = [["pull", "--quiet", "--policy", "missing"]] if pull else []
        for args in [*steps, ["up", "-d", *up_args]]:
            if args[0] == "up":
                self.started_at = time.monotonic()
            r = _compose(folder, self.project, *args)
            if r.returncode != 0:
                self._error = (
                    f"{self.service}: `docker compose {' '.join(args)}` exited {r.returncode}:\n"
                    f"{r.stderr[-2000:]}"
                )
                pytest.fail(self._error, pytrace=False)

    def logs(self) -> str:
        if self.folder is None:
            return ""
        r = _compose(self.folder, self.project, "logs", "--no-color", "--tail", "30", timeout=60)
        return r.stdout[-3000:]

    def down(self) -> None:
        if self.folder is None:
            return
        if self.service == "refdb" and os.getuid() != 0:
            # The server owns the bind-mounted data folder; hand it back so tmp cleanup removes it.
            _compose(
                self.folder,
                self.project,
                "exec",
                "-T",
                "-u",
                "root",
                "refdb",
                "chown",
                "-R",
                f"{os.getuid()}:{os.getgid()}",
                PGDATA,
                timeout=120,
            )
        _compose(self.folder, self.project, "down", "-v", "--remove-orphans", timeout=300)


def _http(
    method: str, url: str, body: Any = None, headers: dict[str, str] | None = None
) -> tuple[int, bytes]:
    """(status, body) of one request to a loopback URL, without any proxy; (0, b"") if nothing
    answers."""
    parts = urlsplit(url)
    conn = http.client.HTTPConnection(parts.hostname or LOOPBACK, parts.port or 80, timeout=10)
    data = json.dumps(body).encode() if body is not None else None
    hdrs = dict(headers or {})
    if data is not None:
        hdrs["Content-Type"] = "application/json"
    try:
        conn.request(method, parts.path or "/", body=data, headers=hdrs)
        resp = conn.getresponse()
        return resp.status, resp.read()
    except (ConnectionError, TimeoutError, OSError, http.client.HTTPException):
        return 0, b""
    finally:
        conn.close()


# --------------------------------------------------------------------------- T01-T03: the files


@pytest.mark.parametrize("service", SERVICES)
def test_P0_S02_T01_compose_config_succeeds(service: str, tmp_path: Path) -> None:
    folder = _copy_service(service, tmp_path)
    example = folder / ".env.example"
    assert example.is_file(), f"docker/{service}/.env.example missing (T01 copies it to .env)"
    shutil.copyfile(example, folder / ".env")
    (folder / ".env").chmod(0o600)
    r = _compose(
        folder, f"std-test-config-{uuid.uuid4().hex[:8]}", "config", "--quiet", timeout=120
    )
    assert r.returncode == 0, (
        f"`docker compose config` for docker/{service} failed:\n{r.stderr[-2000:]}"
    )


_IMAGE_LINE = re.compile(r"^\s*-?\s*image:\s*['\"]?(?P<ref>[^'\"\s#]+)")
_LATEST = re.compile(r":latest\b")


@pytest.mark.parametrize("service", SERVICES)
def test_P0_S02_T02_images_pinned_by_digest(service: str) -> None:
    compose = DOCKER / service / "compose.yml"
    assert compose.is_file(), f"{compose} missing: it is created in P0-S02"
    lines = compose.read_text(encoding="utf-8").splitlines()

    def libpostal_line(line: str) -> bool:
        m = _IMAGE_LINE.match(line)
        return (
            service == "libpostal"
            and m is not None
            and m["ref"].startswith("normalization-libpostal")
        )

    images = [(n, m["ref"]) for n, line in enumerate(lines, 1) if (m := _IMAGE_LINE.match(line))]
    assert images, f"{compose}: no `image:` line"
    unpinned = [
        f"line {n}: {ref}"
        for n, ref in images
        if "@sha256:" not in ref and not libpostal_line(lines[n - 1])
    ]
    assert not unpinned, f"{compose}: image not pinned by digest (02 §1.2): {unpinned}"
    latest = [
        f"line {n}: {line.strip()}"
        for n, line in enumerate(lines, 1)
        if _LATEST.search(line) and "@sha256:" not in line and not libpostal_line(line)
    ]
    assert not latest, f"{compose}: `:latest` without a digest: {latest}"


@pytest.mark.parametrize("service", SERVICES)
def test_P0_S02_T03_ports_bind_loopback_only(service: str) -> None:
    compose = DOCKER / service / "compose.yml"
    assert compose.is_file(), f"{compose} missing: it is created in P0-S02"
    doc = yaml.safe_load(compose.read_text(encoding="utf-8")) or {}
    entries = [
        (name, entry)
        for name, svc in (doc.get("services") or {}).items()
        for entry in ((svc or {}).get("ports") or [])
    ]
    assert entries, f"{compose}: no `ports:` entry"
    exposed = [
        f"{name}: {entry!r}"
        for name, entry in entries
        if not (isinstance(entry, str) and entry.startswith("127.0.0.1:"))
    ]
    assert not exposed, f"{compose}: ports not bound to 127.0.0.1 (#105): {exposed}"


# --------------------------------------------------------------------------- T04-T05: refdb stack


@pytest.fixture(scope="module")
def refdb_stack(tmp_path_factory: pytest.TempPathFactory) -> Iterator[ComposeStack]:
    """A not yet started refdb stack; `refdb_server` starts it in the test body."""
    stack = ComposeStack("refdb", tmp_path_factory.mktemp("refdb-compose"))
    yield stack
    stack.down()


def refdb_server(stack: ComposeStack, limit_s: float) -> PgServer:
    """Start the refdb stack (once) with a temporary data directory and fresh passwords, then wait
    until std_admin connects over TCP (during first init the server listens on a socket only)."""
    data_dir = stack.base / "data"
    data_dir.mkdir(exist_ok=True)
    stack.up(
        {
            "POSTGRES_PASSWORD": gen.secret(),
            "STD_APP_PASSWORD": gen.secret(),
            "STDREF_READER_PASSWORD": gen.secret(),
            "REFDB_PORT": str(_free_port()),
            "REFDB_DATA_DIR": str(data_dir),
        }
    )
    srv = PgServer(
        "refdb-compose",
        LOOPBACK,
        int(stack.env["REFDB_PORT"]),
        "std_admin",
        stack.env["POSTGRES_PASSWORD"],
        "std",
        None,
        app_password=stack.env["STD_APP_PASSWORD"],
        reader_password=stack.env["STDREF_READER_PASSWORD"],
    )
    deadline = stack.started_at + limit_s
    last: Exception | None = None
    while time.monotonic() < deadline:
        try:
            with psycopg.connect(srv.admin_url("postgres"), connect_timeout=5) as conn:
                conn.execute("SELECT 1")
            return srv
        except psycopg.OperationalError as e:
            last = e
            time.sleep(1)
    pytest.fail(
        f"refdb compose stack: std_admin cannot connect within {limit_s:.0f} s "
        f"({type(last).__name__}); logs:\n{stack.logs()}",
        pytrace=False,
    )


STDREF_EXTENSIONS = {"vector", "pg_trgm", "unaccent", "btree_gist"}
STDWORK_EXTENSIONS = {"pg_trgm", "btree_gist"}


def test_P0_S02_T04_refdb_databases_extensions_and_version(refdb_stack: ComposeStack) -> None:
    srv = refdb_server(refdb_stack, 120)
    with psycopg.connect(srv.admin_url("postgres")) as conn:
        q_db = "SELECT datname FROM pg_database WHERE datname IN ('stdref', 'stdwork') ORDER BY 1"
        dbs = [r[0] for r in conn.execute(q_db).fetchall()]
        save_sql("t04_databases", q_db, [(d,) for d in dbs])
        assert dbs == ["stdref", "stdwork"]

        q_avail = (
            "SELECT name, default_version FROM pg_available_extensions "
            "WHERE name IN ('vector', 'pg_trgm', 'unaccent', 'btree_gist') ORDER BY 1"
        )
        avail = dict(conn.execute(q_avail).fetchall())
        save_sql("t04_available_extensions", q_avail, sorted(avail.items()))
        assert set(avail) == STDREF_EXTENSIONS
        assert avail["vector"] == "0.8.7"

        version = conn.execute("SELECT version()").fetchone()
        assert version is not None and str(version[0]).startswith("PostgreSQL 17"), version

    for db, expected in (("stdref", STDREF_EXTENSIONS), ("stdwork", STDWORK_EXTENSIONS)):
        q_ext = "SELECT extname, extversion FROM pg_extension ORDER BY 1"
        with psycopg.connect(srv.admin_url(db)) as conn:
            installed = dict(conn.execute(q_ext).fetchall())
        save_sql(f"t04_extensions_{db}", q_ext, sorted(installed.items()))
        assert expected <= set(installed), f"{db}: missing extensions {expected - set(installed)}"
        if db == "stdwork":
            wrong = (STDREF_EXTENSIONS - STDWORK_EXTENSIONS) & set(installed)
            assert not wrong, f"stdwork: extensions of stdref installed there: {wrong}"


def _connect_as(srv: PgServer, user: str, password: str, db: str) -> tuple[str, str]:
    with psycopg.connect(srv.url(user, password, db), connect_timeout=10) as conn:
        row = conn.execute("SELECT current_user, current_database()").fetchone()
    assert row is not None
    return str(row[0]), str(row[1])


def test_P0_S02_T05_refdb_role_connect_rights(refdb_stack: ComposeStack) -> None:
    srv = refdb_server(refdb_stack, START_TIMEOUT_S)

    for db in ("stdref", "stdwork"):
        assert _connect_as(srv, "std_app", srv.app_password, db) == ("std_app", db)

    assert _connect_as(srv, "stdref_reader", srv.reader_password, "stdref") == (
        "stdref_reader",
        "stdref",
    )
    with pytest.raises(psycopg.OperationalError, match="permission denied for database"):
        _connect_as(srv, "stdref_reader", srv.reader_password, "stdwork")

    # PUBLIC has no CONNECT: a fresh role with no grants is refused by both databases.
    fresh, fresh_pw = f"std_test_public_{uuid.uuid4().hex[:8]}", gen.secret()
    with psycopg.connect(srv.admin_url("postgres"), autocommit=True) as conn:
        conn.execute(
            sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(
                sql.Identifier(fresh), sql.Literal(fresh_pw)
            )
        )
    try:
        for db in ("stdref", "stdwork"):
            with pytest.raises(psycopg.OperationalError, match="permission denied for database"):
                _connect_as(srv, fresh, fresh_pw, db)
    finally:
        with psycopg.connect(srv.admin_url("postgres"), autocommit=True) as conn:
            conn.execute(sql.SQL("DROP ROLE IF EXISTS {}").format(sql.Identifier(fresh)))


# --------------------------------------------------------------------------- T06: libpostal


@pytest.fixture(scope="module")
def libpostal_stack(tmp_path_factory: pytest.TempPathFactory) -> Iterator[ComposeStack]:
    stack = ComposeStack("libpostal", tmp_path_factory.mktemp("libpostal-compose"))
    yield stack
    stack.down()


# libpostal's start budget of support.containers::libpostal (P0-S01); the plan gives none for T06.
LIBPOSTAL_START_S = 300
PARSE_ADDRESS = "10 Downing Street, London SW1A 2AA, United Kingdom"
PARSE_LABELS = {"house_number", "road", "city", "postcode", "country"}


def _parse_labels(response: Any, addresses: list[str]) -> list[str]:
    """The component labels of a /parse response, asserting its only accepted shape (#168).

    `[{"input": <address>, "components": [{"label": <str>, "value": <str>}, ...]}, ...]`, one
    object per address in request order (normalization project, `services/libpostal/server.py`).
    """
    assert isinstance(response, list) and len(response) == len(addresses), (
        f"/parse: expected a JSON list of {len(addresses)} object(s), got {response!r}"
    )
    labels: list[str] = []
    for item, address in zip(response, addresses, strict=True):
        assert isinstance(item, dict) and set(item) == {"input", "components"}, (
            f"/parse: expected an object with exactly `input` and `components`, got {item!r}"
        )
        assert item["input"] == address, f"/parse: input {item['input']!r} is not {address!r}"
        assert isinstance(item["components"], list), f"/parse: components is not a list: {item!r}"
        for comp in item["components"]:
            assert (
                isinstance(comp, dict)
                and set(comp) == {"label", "value"}
                and isinstance(comp["label"], str)
                and isinstance(comp["value"], str)
            ), f"/parse: component {comp!r} is not {{'label': <str>, 'value': <str>}}"
            labels.append(comp["label"])
    return labels


@pytest.mark.libpostal
def test_P0_S02_T06_libpostal_health_and_parse(request: pytest.FixtureRequest) -> None:
    # Placement seam (#296), the same one support.containers::libpostal uses: STD_LIBPOSTAL_URL
    # (process env, or the repo's .env) selects the long-running service on the benchmark box as
    # the primary path, pinned by /health model_sha256 == LIBPOSTAL_MODEL_SHA. Unset => the
    # documented fallback: a local container of the pinned image, checked by config digest
    # (#104, #295, LIBPOSTAL-2). No silent fallback: a set URL whose service is not usable fails.
    url = os.environ.get("STD_LIBPOSTAL_URL") or repo_env().get("STD_LIBPOSTAL_URL", "")
    stack: ComposeStack | None = None
    if url:
        status, sha = _libpostal_health(url)
        if status != 200 or sha != LIBPOSTAL_MODEL_SHA:
            pytest.fail(
                "libpostal: STD_LIBPOSTAL_URL is set but the service is not usable "
                f"(health 200 + model_sha256 {LIBPOSTAL_MODEL_SHA} required) — "
                "fix the service or unset the var (#296)",
                pytrace=False,
            )
        base = url.rstrip("/")
    else:
        # requested in the test body (T07 pattern): the service path starts no containers.
        local: ComposeStack = request.getfixturevalue("libpostal_stack")
        stack = local
        # the config digest, the same on the classic and the containerd image store (LIBPOSTAL-2)
        digest = image_config_digest(LIBPOSTAL_IMAGE)
        assert digest.removeprefix("sha256:").startswith(LIBPOSTAL_IMAGE_ID), (
            f"{LIBPOSTAL_IMAGE}: config digest {digest or 'missing'} is not {LIBPOSTAL_IMAGE_ID}: "
            "image changed, ask owner (#104)"
        )
        port = _free_port()
        # never pulled: the image is local only (#104)
        local.up(
            {"LIBPOSTAL_PORT": str(port)},
            "--wait",
            "--wait-timeout",
            str(LIBPOSTAL_START_S),
            pull=False,
        )
        base = f"http://{LOOPBACK}:{port}"

    status, body = _http("GET", f"{base}/health")
    assert status == 200, f"GET /health returned {status}" + (
        f"; logs:\n{stack.logs()}" if stack else ""
    )
    health = json.loads(body)
    assert health.get("status") == "ok", health
    if url:
        assert health.get("model_sha256") == LIBPOSTAL_MODEL_SHA, (
            f"service model_sha256 {health.get('model_sha256')!r} is not the pinned "
            f"{LIBPOSTAL_MODEL_SHA} (#296)"
        )
    else:
        assert isinstance(health.get("model_sha256"), str) and health["model_sha256"], health

    status, body = _http("POST", f"{base}/parse", {"addresses": [PARSE_ADDRESS]})
    assert status == 200, f"POST /parse returned {status}"
    labels = set(_parse_labels(json.loads(body), [PARSE_ADDRESS]))
    assert labels >= PARSE_LABELS, f"/parse labels {sorted(labels)} miss {PARSE_LABELS - labels}"


# --------------------------------------------------------------------------- T07: Argilla


def _first_non_loopback_ip() -> str:
    r = subprocess.run(["hostname", "-I"], capture_output=True, text=True, timeout=10, check=False)
    addresses = [a for a in r.stdout.split() if not a.startswith("127.")]
    assert addresses, f"`hostname -I` lists no non-127 address (rc {r.returncode}: {r.stdout!r})"
    return addresses[0]


@pytest.mark.review
def test_P0_S02_T07_argilla_api_key_and_loopback_only(request: pytest.FixtureRequest) -> None:
    # The locked `argilla` fixture runs `docker compose up` on docker/argilla/compose.yml. It is
    # requested here, in the test body, so that a missing compose file fails this test (03 §2).
    argilla = request.getfixturevalue("argilla")
    me = f"{argilla.url}/api/v1/me"
    assert argilla.api_key, "docker/argilla/.env.example gives no API_KEY key"

    deadline = time.monotonic() + 300
    status = 0
    while time.monotonic() < deadline:
        status, _ = _http("GET", me, headers={"X-Argilla-Api-Key": argilla.api_key})
        if status == 200:
            break
        time.sleep(2)
    assert status == 200, f"GET /api/v1/me with the API key: {status} within 300 s"

    status, _ = _http("GET", me)
    assert status == 401, f"GET /api/v1/me without a key returned {status}"

    ip, port = _first_non_loopback_ip(), urlsplit(argilla.url).port or 6900
    with pytest.raises(ConnectionRefusedError):
        socket.create_connection((ip, port), timeout=5).close()


# --------------------------------------------------------------------------- T08: static settings

GIB = 1024**3  # compose reads `1g` / `3g` as binary units and emits bytes


def _compose_config(service: str, base: Path, *flags: str) -> tuple[Path, dict[str, Any]]:
    """`docker compose config --format json` of a copy of docker/<service>/ with its .env.example
    as .env (T01's setup); returns (copy folder, parsed JSON)."""
    folder = _copy_service(service, base)
    example = folder / ".env.example"
    assert example.is_file(), f"docker/{service}/.env.example missing (T08 copies it to .env)"
    shutil.copyfile(example, folder / ".env")
    (folder / ".env").chmod(0o600)
    project = f"std-test-config-{uuid.uuid4().hex[:8]}"
    r = _compose(folder, project, "config", "--format", "json", *flags, timeout=120)
    assert r.returncode == 0, (
        f"`docker compose config --format json {' '.join(flags)}` for docker/{service} failed:\n"
        f"{r.stderr[-2000:]}"
    )
    return folder, json.loads(r.stdout)


def _service(doc: dict[str, Any], name: str) -> dict[str, Any]:
    svc: dict[str, Any] = (doc.get("services") or {}).get(name) or {}
    return svc


def _image_base(svc: dict[str, Any]) -> str:
    """The last path component of a service's image repository (no registry, tag or digest)."""
    ref = str(svc.get("image") or "").split("@", 1)[0].rsplit("/", 1)[-1]
    return ref.split(":", 1)[0]


def test_P0_S02_T08_static_compose_settings(tmp_path: Path) -> None:
    missing: list[str] = []

    # refdb (10-phase-0.md P0-S02 Files): shm_size 1g, restart, environment, read-only init mount
    folder, doc = _compose_config("refdb", tmp_path / "interp")
    refdb = _service(doc, "refdb")
    if str(refdb.get("shm_size")) != str(GIB):
        missing.append(f"refdb: shm_size is {refdb.get('shm_size')!r}, expected 1 GiB ({GIB})")
    if refdb.get("restart") != "unless-stopped":
        missing.append(f"refdb: restart is {refdb.get('restart')!r}, expected 'unless-stopped'")
    init = (folder / "init").resolve()
    mounts = [
        v
        for v in refdb.get("volumes") or []
        if v.get("target") == "/docker-entrypoint-initdb.d"
        and Path(str(v.get("source"))).resolve() == init
    ]
    if not mounts:
        missing.append("refdb: volume ./init mounted at /docker-entrypoint-initdb.d is missing")
    elif not all(v.get("read_only") is True for v in mounts):
        missing.append(f"refdb: ./init at /docker-entrypoint-initdb.d is not read-only: {mounts}")
    # The interpolated output merges env_file (.env has both keys) into `environment`, so a removed
    # `environment:` block is only visible without interpolation, where env_file stays apart.
    _, raw = _compose_config("refdb", tmp_path / "raw", "--no-interpolate")
    raw_env = _service(raw, "refdb").get("environment") or {}
    for key in ("STD_APP_PASSWORD", "STDREF_READER_PASSWORD"):
        if not re.match(rf"\$\{{?{key}\b", str(raw_env.get(key) or "")):
            missing.append(
                f"refdb: environment: block does not pass {key} "
                f"(got {raw_env.get(key)!r}, expected a reference to ${{{key}}})"
            )

    # Argilla: HF offline variables on every service with an argilla image (#172); no memlock on ES
    _, doc = _compose_config("argilla", tmp_path / "interp")
    services: dict[str, Any] = doc.get("services") or {}
    argilla = {n: s for n, s in services.items() if "argilla/" in str(s.get("image") or "")}
    if not argilla:
        missing.append("argilla: no service with an argilla image")
    for name, svc in argilla.items():
        env = svc.get("environment") or {}
        for key in ("HF_HUB_DISABLE_TELEMETRY", "HF_HUB_OFFLINE"):
            if str(env.get(key)) != "1":
                missing.append(f"argilla/{name}: {key} is {env.get(key)!r}, expected 1")
    elastic = {n: s for n, s in services.items() if _image_base(s) == "elasticsearch"}
    if not elastic:
        missing.append("argilla: no Elasticsearch service")
    for name, svc in elastic.items():
        if "memlock" in (svc.get("ulimits") or {}):
            missing.append(f"argilla/{name}: ulimits.memlock is set (removed by #133)")

    # libpostal: mem_limit 3g, pull_policy never
    _, doc = _compose_config("libpostal", tmp_path / "interp")
    libpostal = _service(doc, "libpostal")
    if str(libpostal.get("mem_limit")) != str(3 * GIB):
        missing.append(
            f"libpostal: mem_limit is {libpostal.get('mem_limit')!r}, expected 3 GiB ({3 * GIB})"
        )
    if libpostal.get("pull_policy") != "never":
        missing.append(
            f"libpostal: pull_policy is {libpostal.get('pull_policy')!r}, expected never"
        )

    assert not missing, "compose settings of 10-phase-0.md P0-S02 (T08, #172):\n" + "\n".join(
        missing
    )
