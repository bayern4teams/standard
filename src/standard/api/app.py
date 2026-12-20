"""std-api (P3-S13, rulings (a)+(e)) — the CLI command tree over HTTP, no second logic.

Ruling (e) says the API *wraps the SAME functions the CLI calls*. It is built literally:
every action of `std --help` gets one POST route `/api/<group>[/<command>]`; the handler turns
the JSON body back into the argv the CLI would have received and runs `standard.cli.main`
itself, capturing the printed output. There is no second implementation to drift — parity is
mechanical, and the parity test walks the live argparse tree to prove it (ruling (e)).

The exit codes map to HTTP honestly: 0→200, "not implemented"→501, owner-only exit 3→403
(the TTY gate stays — over HTTP the mirror of an owner-only command refuses exactly like a
pipe would; the browser path for those actions is the challenge endpoints of task (4)),
usage errors→422, everything else→400.

Auth (ruling (a)): the single installation token in `Authorization: Bearer`; the OpenAPI
schema itself is token-free (it holds the shape of the tool, no data); `/docs` serves the
vendored Swagger UI — no CDN, so it renders on the isolated server (ruling (e)).
"""

from __future__ import annotations

import argparse
import contextlib
import io
import threading
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from standard import cli
from standard.api import gate
from standard.api.envfile import register_env
from standard.api.mutate import register_mutations
from standard.api.ui import register_ui

STATIC_DIR = Path(__file__).parent / "static"

# cli.main prints to the process stdout; serialising the mirrors keeps the captured output of
# one request exactly its own. The console is a single-owner LAN tool — the queue is free.
_CMD_LOCK = threading.Lock()

_STATUS_BY_CODE = {
    0: 200,
    cli.EXIT_NOT_IMPLEMENTED: 501,
    3: 403,  # vocab.EXIT_OWNER_ONLY
    cli.EXIT_WAITING_VACUUM: 409,
    cli.EXIT_ENDPOINT_DOWN: 503,
}


def _actions_of(leaf: argparse.ArgumentParser) -> dict[str, argparse.Action]:
    """dest -> option-strings of one leaf parser, so the JSON body maps to real CLI options."""
    by_flag: dict[str, argparse.Action] = {}
    for action in leaf._actions:
        for flag in action.option_strings:
            by_flag[flag] = action
    return by_flag


def _tree() -> dict[tuple[str, str | None], argparse.ArgumentParser]:
    """(group, command|None) -> the leaf parser the CLI would parse with."""
    parser = cli.build_parser()
    sub = next(a for a in parser._actions if isinstance(a, argparse._SubParsersAction))
    tree: dict[tuple[str, str | None], argparse.ArgumentParser] = {}
    for group, group_parser in sub.choices.items():
        leaves = [a for a in group_parser._actions if isinstance(a, argparse._SubParsersAction)]
        if leaves:
            for command, leaf_parser in leaves[0].choices.items():
                tree[(group, command)] = leaf_parser
        else:
            tree[(group, None)] = group_parser
    return tree


def _to_argv(group: str, command: str | None, payload: dict[str, Any]) -> list[str]:
    """JSON body -> argv, validated against the leaf parser's own options (an unknown field
    is the CLI's usage error, not a silent ignore)."""
    leaf = _TREE[(group, command)]
    by_flag = _actions_of(leaf)
    argv = [group] + ([command] if command else [])
    for key, value in payload.items():
        flag = next(
            (
                candidate
                for candidate in (
                    f"--{key}",
                    f"--{key.replace('_', '-')}",
                    f"--{key}_",
                )
                if candidate in by_flag
            ),
            None,
        )
        if flag is None:
            raise KeyError(f"unrecognized arguments: --{key.replace('_', '-')}")
        action = by_flag[flag]
        if isinstance(value, bool) and action.const is not None:
            if value:
                argv.append(flag)
            continue
        argv.extend([flag, str(value)])
    return argv


def _run(argv: list[str]) -> tuple[int, str, str, bool]:
    """Run the real CLI in-process, capturing what it prints. Returns
    (exit code, stdout, stderr, was-a-usage-error)."""
    out, err = io.StringIO(), io.StringIO()
    usage = False
    with _CMD_LOCK, contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = cli.main(argv)
        except SystemExit as exc:  # argparse parser.error() -> SystemExit(2)
            code = exc.code if isinstance(exc.code, int) else 2
            usage = True
        except Exception as exc:  # last-resort: the CLI's own handlers cover the known ones
            code = 1
            err.write(f"error: {type(exc).__name__}: {exc}\n")
    return code, out.getvalue(), err.getvalue(), usage


_TREE = _tree()


def create_app(token: str | None = None) -> FastAPI:
    """The std-api app. `token` is the installation token (STD_WEB_TOKEN); without one every
    /api/* request is refused — there is no default and no off-switch."""
    app = FastAPI(
        title="std",
        description="The std command tree over HTTP (P3-S13); same functions as the CLI.",
        docs_url=None,  # served below, against the VENDORED Swagger UI (no CDN)
        redoc_url=None,
        openapi_url="/api/openapi.json",
    )
    app.add_middleware(
        CORSMiddleware, allow_origins=["*"], allow_headers=["*"], allow_methods=["*"]
    )

    @app.middleware("http")
    async def token_gate(request: Request, call_next: Any) -> Any:
        """Every /api/* request needs `Authorization: Bearer <STD_WEB_TOKEN>` — except the
        OpenAPI schema, which holds no data and must load for /docs."""
        path = request.url.path
        needs_token = path.startswith("/api/") and path != "/api/openapi.json"
        if needs_token and not gate.authorized(token, request.headers.get("authorization")):
            return JSONResponse(
                status_code=401,
                content={
                    "error": "the installation token is required. Fix: type it in the "
                    "token box (the owner prints it with `std console token`)"
                },
            )
        return await call_next(request)

    @app.get("/docs", include_in_schema=False)
    def docs() -> Any:
        return get_swagger_ui_html(
            openapi_url="/api/openapi.json",
            title="std — Swagger UI",
            swagger_js_url="/static/swagger-ui-bundle.js",
            swagger_css_url="/static/swagger-ui.css",
            swagger_favicon_url="/static/favicon.ico",
            swagger_ui_parameters={"dom_id": "#swagger-ui", "validatorUrl": None},
        )

    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    for (group, command), _leaf in _TREE.items():
        path = f"/api/{group}" + (f"/{command}" if command else "")

        def make_handler(group: str, command: str | None) -> Any:
            def mirror(payload: dict[str, Any]) -> JSONResponse:
                try:
                    argv = _to_argv(group, command, payload)
                except KeyError as exc:
                    return JSONResponse(
                        status_code=422,
                        content={
                            "code": 2,
                            "out": "",
                            "err": f"error: std {group} {command or ''}".rstrip()
                            + f": {exc.args[0]}",
                        },
                    )
                code, out, err, usage = _run(argv)
                status = 422 if usage else _STATUS_BY_CODE.get(code, 400)
                return JSONResponse(
                    status_code=status, content={"code": code, "out": out, "err": err}
                )

            mirror.__name__ = f"api_{group}_{command or 'run'}".replace("-", "_")
            return mirror

        action = f"std {group} {command or ''}".strip()
        app.post(
            path,
            name=action,
            summary=action,
            description=f"Mirrors `{action}` — runs the same functions the CLI dispatches to.",
        )(make_handler(group, command))

    register_mutations(app)  # the owner actions with the server-side challenge (task 4)
    register_env(app)  # the masked .env editor with the fingerprint-only event (task 5)
    register_ui(app)  # the browser console pages + token-gated reads (task 6)
    return app
