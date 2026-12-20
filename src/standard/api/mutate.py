"""Owner mutations over the web with the server-side challenge (P3-S13 (4), ruling (d)).

Every POST body carries the command's parameters and, when the owner has typed the phrase,
the `challenge` echo. The server RECOMPUTES the challenge text itself — it never trusts the
client's copy:

  - challenge absent -> 400 with `challenge` = the exact text to type (the UI draws its
    type-it box from it);
  - wrong echo       -> 400: the domain function itself stops at its own echo check, so
    the request never reaches a write;
  - exact echo       -> the SAME domain function the CLI calls runs (apply_confirmed,
    apply_rejected, the same record calls), the events carry `"via": "web"`.

The token gate (the task-(3) middleware) stands in for the TTY gate on this path only;
the CLI path's `require_owner` + `typed()` gate is untouched. Errors come back as ONE
line with a Fix, redacted like the CLI's own messages.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import tempfile
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.responses import JSONResponse

from standard import cli, vocab
from standard.bindings import actions, batch, confirm
from standard.config import Settings
from standard.match import policy
from standard.models import challenge_register
from standard.models import register as model_register


def _line(exc: Exception) -> str:
    """The first line of a domain error, redacted the way the CLI redacts it."""
    with contextlib.suppress(Exception):  # redaction needs the live settings; degrade clean
        settings = Settings()
        lines = cli.redact(str(exc), settings).strip().splitlines()
        return lines[0] if lines else type(exc).__name__
    return str(exc).strip().splitlines()[0] if str(exc).strip() else type(exc).__name__


def _required(body: dict[str, Any], key: str) -> Any:
    value = body.get(key)
    if value is None:
        raise ValueError(f"{key} is required. Fix: send it in the JSON body")
    return value


def _mutate(body: dict[str, Any], challenge: str, run: Callable[[str], str]) -> JSONResponse:
    """The shared shape: no echo -> 400 + the text; an echo -> run it through the domain
    function (which recomputes the phrase itself and refuses a mismatch before any write)."""
    given = body.get("challenge")
    if given is None:
        return JSONResponse(
            status_code=400,
            content={
                "error": "confirmation required. Fix: type the challenge text and send it "
                "as the `challenge` field",
                "challenge": challenge,
            },
        )
    try:
        out = run(str(given))
    except Exception as exc:  # the domain's own refusals: one line, with a Fix
        return JSONResponse(status_code=400, content={"error": _line(exc), "challenge": challenge})
    return JSONResponse(status_code=200, content={"out": out})


def _in_temp(name: str, content: str, fn: Callable[[Path], str]) -> str:
    """The uploaded text as a private temp file for the domain function, cleaned up after."""
    with tempfile.TemporaryDirectory(prefix="std-web-") as folder:
        path = Path(folder) / name
        path.write_text(content, encoding="utf-8")
        return fn(path)


def register_mutations(app: FastAPI) -> None:
    """The `/api/mutate/*` endpoints of the console."""

    @app.post(
        "/api/mutate/binding-confirm",
        summary="bindings confirm (challenge)",
        description="body: binding_id, entity_type, format, actor, challenge?",
    )
    def binding_confirm(body: dict[str, Any]) -> JSONResponse:
        try:
            bid, etype, fmt = (
                int(_required(body, "binding_id")),
                str(_required(body, "entity_type")),
                str(_required(body, "format")),
            )
        except (ValueError, TypeError) as exc:
            return JSONResponse(status_code=422, content={"error": _line(exc)})
        return _mutate(
            body,
            confirm.challenge_confirm(bid, etype, fmt),
            lambda web: confirm.confirm(
                Settings(), bid, etype, fmt, body.get("actor"), "human", web=web
            ),
        )

    @app.post(
        "/api/mutate/binding-reject",
        summary="bindings reject (challenge)",
        description="body: binding_id, reason, actor, challenge?",
    )
    def binding_reject(body: dict[str, Any]) -> JSONResponse:
        try:
            bid = int(_required(body, "binding_id"))
        except (ValueError, TypeError) as exc:
            return JSONResponse(status_code=422, content={"error": _line(exc)})
        return _mutate(
            body,
            confirm.challenge_reject(bid),
            lambda web: confirm.reject(
                Settings(), bid, body.get("reason"), body.get("actor"), "human", web=web
            ),
        )

    @app.post(
        "/api/mutate/binding-confirm-batch",
        summary="bindings confirm-batch (one challenge for the manifest)",
        description="body: manifest (the JSON array as text), actor, challenge?",
    )
    def binding_confirm_batch(body: dict[str, Any]) -> JSONResponse:
        try:
            raw = str(_required(body, "manifest"))
        except ValueError as exc:
            return JSONResponse(status_code=422, content={"error": _line(exc)})
        try:
            count = len(json.loads(raw))
        except ValueError as exc:
            return JSONResponse(
                status_code=422,
                content={
                    "error": f"the manifest is not valid JSON ({exc}). Fix: send the array "
                    "of {binding_id, entity_type, format} objects"
                },
            )
        return _mutate(
            body,
            batch.challenge_batch(raw.encode(), count),
            lambda web: _in_temp(
                "manifest.json",
                raw,
                lambda file: batch.confirm_batch(
                    Settings(), file, body.get("actor"), "human", web=web
                ),
            ),
        )

    @app.post(
        "/api/mutate/binding-set-context",
        summary="bindings set-context (challenge)",
        description="body: binding_id, context (the JSON text), actor, challenge?",
    )
    def binding_set_context(body: dict[str, Any]) -> JSONResponse:
        try:
            bid = int(_required(body, "binding_id"))
        except (ValueError, TypeError) as exc:
            return JSONResponse(status_code=422, content={"error": _line(exc)})
        try:
            raw = str(_required(body, "context"))
        except ValueError as exc:
            return JSONResponse(status_code=422, content={"error": _line(exc)})
        sha = hashlib.sha256(raw.encode()).hexdigest()
        return _mutate(
            body,
            confirm.challenge_set_context(bid, sha),
            lambda web: _in_temp(
                "context.json",
                raw,
                lambda file: confirm.set_context(
                    Settings(), bid, file, body.get("actor"), "human", web=web
                ),
            ),
        )

    @app.post(
        "/api/mutate/writemode-confirm",
        summary="writemode confirm (challenge)",
        description="body: name, mode (D|W|R), actor, challenge?",
    )
    def writemode_confirm(body: dict[str, Any]) -> JSONResponse:
        try:
            name, mode = str(_required(body, "name")), str(_required(body, "mode"))
        except ValueError as exc:
            return JSONResponse(status_code=422, content={"error": _line(exc)})
        return _mutate(
            body,
            actions.challenge_write_mode(name, mode),
            lambda web: actions.confirm_write_mode(
                Settings(), name, mode, body.get("actor"), "human", web=web
            ),
        )

    @app.post(
        "/api/mutate/vocab-approve",
        summary="vocab approve (challenge)",
        description="body: filename, content (the file's text), actor, challenge?",
    )
    def vocab_approve(body: dict[str, Any]) -> JSONResponse:
        try:
            name, content = str(_required(body, "filename")), str(_required(body, "content"))
        except ValueError as exc:
            return JSONResponse(status_code=422, content={"error": _line(exc)})
        sha = hashlib.sha256(content.encode()).hexdigest()
        return _mutate(
            body,
            vocab.challenge_approve(sha),
            lambda web: _in_temp(
                name,
                content,
                lambda file: vocab.approve(Settings(), file, body.get("actor"), "human", web=web),
            ),
        )

    @app.post(
        "/api/mutate/model-register",
        summary="model register (challenge)",
        description="body: key, role, family, served_name, dims?, licence, actor, challenge?",
    )
    def model_register_ep(body: dict[str, Any]) -> JSONResponse:
        try:
            key = str(_required(body, "key"))
        except ValueError as exc:
            return JSONResponse(status_code=422, content={"error": _line(exc)})
        dims = body.get("dims")

        def run(web: str) -> str:
            return model_register(
                Settings(),
                key,
                str(_required(body, "role")),
                str(_required(body, "family")),
                str(_required(body, "served_name")),
                None if dims is None else int(str(dims)),
                str(_required(body, "licence")),
                body.get("actor"),
                "human",
                web=web,
            )

        return _mutate(body, challenge_register(key), run)

    @app.post(
        "/api/mutate/policy-approve",
        summary="policy approve (challenge)",
        description="body: entity_type, files {metrics.json, recommendation.json, run.json}, "
        "error_target?, actor, challenge?",
    )
    def policy_approve(body: dict[str, Any]) -> JSONResponse:
        try:
            entity_type = str(_required(body, "entity_type"))
        except ValueError as exc:
            return JSONResponse(status_code=422, content={"error": _line(exc)})
        files = body.get("files")
        needed = {"metrics.json", "recommendation.json", "run.json"}
        if not isinstance(files, dict) or not needed <= set(files):
            return JSONResponse(
                status_code=422,
                content={
                    "error": "files must hold metrics.json, recommendation.json and run.json "
                    "as text. Fix: send the three files of `std bench report`"
                },
            )
        sha8 = hashlib.sha256(str(files["recommendation.json"]).encode()).hexdigest()[:8]
        target = body.get("error_target")

        def report(folder: Path, web: str) -> str:
            for name, text in files.items():
                (folder / str(name)).write_text(str(text), encoding="utf-8")
            return policy.approve(
                Settings(),
                folder,
                entity_type,
                None if target is None else Decimal(str(target)),
                body.get("actor"),
                "human",
                web=web,
            )

        return _mutate(
            body,
            policy.challenge_approve(entity_type, sha8),
            lambda web: _in_temp("run.json", "", lambda sentinel: report(sentinel.parent, web)),
        )
