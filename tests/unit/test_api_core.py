"""P3-S13 (2)+(3) — the std-api parity core: tree, offline Swagger, token gate, bind refusal.

Spec docs/implementation/local/OPS-UX-2026-12-19-spec.md P3-S13 rulings (a)+(e). The app wraps
the SAME dispatch the CLI runs (standard.cli) — zero second business logic; the starlette
TestClient is a real in-process ASGI seam (the P3-S13 task text allows it), no mocks. Auth is
the single installation token (STD_WEB_TOKEN); the server refuses any bind address outside
localhost/RFC1918.
"""

from __future__ import annotations

import argparse
import contextlib
import ipaddress
import json
import os
import pty
import select
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from hypothesis import given
from hypothesis import strategies as st

from standard import cli
from standard.api import gate
from standard.api.app import create_app

TOKEN = "unit-test-token-0000"  # noqa: S105 -- the fake installation token, not a secret


def app_client(token: str | None = TOKEN) -> TestClient:
    """The app under test as a client that presents the installation token (the 401-path tests
    pass token=None or send no header)."""
    app = create_app(token=token)
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    return TestClient(app, headers=headers)


def _walk(parser: argparse.ArgumentParser) -> Iterator[str]:
    """Every action path of the `std --help` tree as /api/<group>[/<command>]."""
    sub = next(a for a in parser._actions if isinstance(a, argparse._SubParsersAction))
    for group, group_parser in sub.choices.items():
        leaves = [a for a in group_parser._actions if isinstance(a, argparse._SubParsersAction)]
        if leaves:
            for command in leaves[0].choices:
                yield f"/api/{group}/{command.replace('_', '-')}"
        else:
            yield f"/api/{group}"


def _env_urls() -> dict[str, str]:
    return {
        "STD_ADMIN_URL": "postgresql://x:***@127.0.0.1:1/admin",
        "STD_REF_URL": "postgresql://x:***@127.0.0.1:1/ref",
        "STD_WORK_URL": "postgresql://x:***@127.0.0.1:1/work",
    }


@contextlib.contextmanager
def env_urls() -> Iterator[None]:
    """A real environment seam (the no-mocks guard's rule: env vars are the sanctioned seam,
    no monkeypatch): the three required STD urls exist for the test and are restored after."""
    saved = dict(os.environ)
    os.environ.update(_env_urls())
    try:
        yield
    finally:
        os.environ.clear()
        os.environ.update(saved)


# ------------------------------------------------------------------ parity (ruling e)


def test_every_cli_action_maps_to_an_endpoint() -> None:
    """The parity walk of ruling (e): every action of the argparse tree has a mapped route,
    and every POST route under /api/ mirrors a CLI action (nothing extra, nothing missing).

    The exempt families are the console's own routes, which by design mirror no CLI verb:
    /api/mutate/* (task 4: challenge-checked owner actions), /api/env (task 5: the .env
    editor) and /api/ui/* (task 6: the JSON reads behind the browser pages)."""
    paths = set(_walk(cli.build_parser()))
    app = create_app(token=TOKEN)
    routes = {r.path for r in app.routes if r.path.startswith("/api/")}
    actions = {
        p
        for p in routes
        if not p.startswith(
            ("/api/openapi", "/api/view", "/api/mutate", "/api/env", "/api/ui")
        )
    }
    assert paths <= routes, f"CLI actions with no endpoint: {sorted(paths - routes)}"
    assert actions <= paths, f"endpoints that mirror no CLI action: {sorted(actions - paths)}"


def test_unbuilt_command_mirrors_the_cli_exit_2_line() -> None:
    with env_urls():
        resp = app_client().post("/api/bench/report", json={})
    assert resp.status_code == 501
    assert "not implemented in this version" in resp.json()["out"]


def test_owner_command_mirror_keeps_the_terminal_gate() -> None:
    """Over HTTP there is no terminal: the mirror of an owner-only CLI command still answers
    the CLI's exit-3 line — the web path to those actions is the CHALLENGE endpoints only."""
    with env_urls():
        resp = app_client().post(
            "/api/bindings/confirm",
            json={"binding": 1, "type": "one", "format": "atomic"},
        )
    assert resp.status_code == 403
    assert "owner-only" in resp.json()["err"]


def test_parser_choices_flow_into_the_command() -> None:
    """`db migrate --target nope` is the same invalid-choice usage error the CLI prints:
    the mirror enforces the parser's own choices, not a hand-copied list."""
    with env_urls():
        resp = app_client().post("/api/db/migrate", json={"target": "nope"})
    assert resp.status_code == 422
    assert "invalid choice" in json.dumps(resp.json())


def test_unknown_body_field_is_a_usage_error() -> None:
    with env_urls():
        resp = app_client().post("/api/db/status", json={"nonsense": 1})
    assert resp.status_code == 422
    assert "nonsense" in json.dumps(resp.json())


# ------------------------------------------------------------------ Swagger offline


def test_openapi_is_served_at_the_ruling_path() -> None:
    resp = app_client().get("/api/openapi.json")  # schema holds no data: token-free by design
    assert resp.status_code == 200
    assert resp.json()["info"]["title"] == "std"


def test_swagger_ui_renders_without_a_cdn() -> None:
    """Ruling (e): /docs must work on the isolated server — the served HTML references only
    this server's paths, and the vendored bundle is really there."""
    c = app_client()
    resp = c.get("/docs")
    assert resp.status_code == 200
    html = resp.text
    assert "cdn." not in html and "unpkg." not in html and "jsdelivr" not in html
    for asset in ("swagger-ui-bundle.js", "swagger-ui.css"):
        asset_resp = c.get(f"/static/{asset}")
        assert asset_resp.status_code == 200 and len(asset_resp.content) > 10_000


# ------------------------------------------------------------------ token gate (ruling a)


def test_api_without_a_token_is_401() -> None:
    anon = TestClient(create_app(token=TOKEN))  # no Authorization header at all
    assert anon.post("/api/db/status", json={}).status_code == 401


def test_wrong_token_is_401_and_the_right_token_passes_the_gate() -> None:
    c = app_client()
    bad = c.post("/api/db/status", json={}, headers={"Authorization": "***"})
    assert bad.status_code == 401
    with env_urls():
        ok = c.post("/api/db/status", json={}, headers={"Authorization": f"Bearer {TOKEN}"})
    assert ok.status_code != 401  # reaches the command (it may fail for env reasons, not auth)


def test_an_unconfigured_server_serves_no_api() -> None:
    """No STD_WEB_TOKEN configured: every /api/* request is refused — there is no default."""
    assert app_client(token=None).post("/api/db/status", json={}).status_code == 401


# ------------------------------------------------------------------ bind refusal (ruling a)


def test_bind_refuses_the_public_world_and_accepts_the_isolated_one() -> None:
    for bad in ("0.0.0.0", "8.8.8.8", "::", "1.1.1.1"):  # noqa: S104 -- asserted REFUSED, never bound
        with pytest.raises(gate.BindRefused):
            gate.assert_bind(bad)
    for good in ("127.0.0.1", "localhost", "10.0.0.5", "192.168.1.9", "172.16.0.1"):
        gate.assert_bind(good)


_IPV4 = st.integers(0, 2**32 - 1).map(ipaddress.IPv4Address)


@given(_IPV4)
def test_bind_gate_covers_every_ipv4_address(ip: ipaddress.IPv4Address) -> None:
    """Property over all 2**32 IPv4 addresses: accepted binds are exactly loopback or the
    three RFC1918 ranges; nothing else is ever accepted."""
    private = (
        ipaddress.ip_network("10.0.0.0/8"),
        ipaddress.ip_network("172.16.0.0/12"),
        ipaddress.ip_network("192.168.0.0/16"),
    )
    allowed = ip.is_loopback or any(ip in net for net in private)
    if allowed:
        gate.assert_bind(str(ip))
    else:
        with pytest.raises(gate.BindRefused):
            gate.assert_bind(str(ip))


@given(st.integers(0, 2**128 - 1).map(ipaddress.IPv6Address).filter(lambda ip: not ip.is_loopback))
def test_bind_gate_refuses_every_non_loopback_ipv6(
    ip: ipaddress.IPv6Address,
) -> None:
    """Ruling (a) names RFC1918 — no IPv6 range is on the allowlist: only ::1 (loopback) may
    bind, every other IPv6 literal is refused."""
    with pytest.raises(gate.BindRefused):
        gate.assert_bind(str(ip))


# ------------------------------------------------------------------ std console token


def test_console_token_is_owner_only_over_the_web_too() -> None:
    """/api/console/token runs the CLI command: no terminal -> the same exit-3 refusal. The
    token is issued in a terminal by the owner, never over the web."""
    with env_urls():
        resp = app_client().post("/api/console/token", json={})
    assert resp.status_code == 403
    assert "owner-only" in resp.json()["err"]


def test_console_token_command_runs_under_a_real_pty(tmp_path: Path) -> None:
    """The real CLI: `std console token` in a pty prints a high-entropy token; twice prints
    DIFFERENT ones (rotate = re-run + restart, ruling a)."""
    env_dir = tmp_path / "env"
    env_dir.mkdir()
    first = _std_token(env_dir)
    second = _std_token(env_dir)
    assert len(first) >= 32 and len(second) >= 32
    assert first != second


def _std_token(cwd: Path) -> str:
    """`std console token` under a REAL pty (require_owner needs real TTYs); returns the token
    line the command printed."""
    master, slave = pty.openpty()
    proc = subprocess.Popen(
        [
            sys.executable,
            "-c",
            "import sys; from standard.cli import main; sys.exit(main(sys.argv[1:]))",
            "console",
            "token",
        ],
        cwd=cwd,
        stdin=slave,
        stdout=slave,
        stderr=slave,
        env=os.environ.copy(),
    )
    os.close(slave)
    buf = b""
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        ready, _, _ = select.select([master], [], [], 0.5)
        if ready:
            try:
                chunk = os.read(master, 65536)
            except OSError:
                break
            if not chunk:
                break
            buf += chunk
        elif proc.poll() is not None:
            break
    os.close(master)
    assert proc.wait(timeout=10) == 0, buf.decode("utf-8", "replace")[-2000:]
    lines = [ln.strip() for ln in buf.decode("utf-8", "replace").splitlines() if ln.strip()]
    token = lines[-1]
    assert token and " " not in token, lines
    return token
