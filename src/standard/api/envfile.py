"""The .env editor over the web (P3-S13 (5)).

GET shows every key of `.env.example` — set-or-not, the file's mode, and the value MASKED:
URL values follow startup.py's no-password rule (`display_url`: host:port/db, never the
credential part), everything set shows as a fixed mask, nothing else. POST edits ONE key:
the rewrite preserves line order and every comment (inline comments included), the mode
stays 600, and the edit records the decision event `env.set` whose payload holds ONLY the
key and the SHA-256 of the new value. A secret string therefore appears nowhere in any
response, event or log — only its fingerprint does.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.responses import JSONResponse

from standard import events
from standard.config import Settings
from standard.ops.startup import display_url

ENV_FILE = Path(".env")
REPO_ROOT = Path(__file__).resolve().parents[3]
EXAMPLE_FILE = REPO_ROOT / ".env.example"
MASK = "••••"
_KEY_LINE = re.compile(r"^([A-Z][A-Z0-9_]*)=(.*)$")


def _split_line(line: str) -> tuple[str, str, str] | None:
    """`KEY=value   # comment` -> (key, value, comment-including-spaces) or None."""
    match = _KEY_LINE.match(line)
    if match is None:
        return None
    key, rest = match.group(1), match.group(2)
    value, _, comment = rest.partition(" #")
    return key, value.rstrip(), (" #" + comment) if comment else ""


def _read_lines(path: Path) -> list[str]:
    return path.read_text(encoding="utf-8").splitlines() if path.exists() else []


def _keys_of(path: Path) -> dict[str, str]:
    found: dict[str, str] = {}
    for line in _read_lines(path):
        parsed = _split_line(line)
        if parsed:
            found[parsed[0]] = parsed[1]
    return found


def _shown(key: str, value: str) -> str:
    if not value:
        return ""
    if key.endswith("_URL"):
        return display_url(value)  # the startup rule: host:port/db, never the password
    return MASK


def register_env(app: FastAPI) -> None:
    """The `/api/env` endpoints of the console (token-gated by the app middleware)."""

    @app.get(
        "/api/env",
        summary="the .env keys with masked values",
        description="every key of .env.example + set-or-not + the file mode; no value ships",
    )
    def env_get() -> JSONResponse:
        values = _keys_of(ENV_FILE)
        order = list(dict.fromkeys([*_keys_of(EXAMPLE_FILE), *values]))
        rows = [
            {"key": key, "set": bool(values.get(key)), "shown": _shown(key, values.get(key, ""))}
            for key in order
        ]
        mode = format(ENV_FILE.stat().st_mode & 0o777, "o") if ENV_FILE.exists() else ""
        return JSONResponse({"mode": mode, "rows": rows})

    @app.post(
        "/api/env",
        summary="set one .env key (order and comments preserved, mode 600)",
        description="body: key, value, actor? — the value is never echoed back",
    )
    def env_post(body: dict[str, Any]) -> JSONResponse:
        key, value = str(body.get("key") or ""), str(body.get("value") or "")
        actor = str(body.get("actor") or "owner-web")
        known = set(_keys_of(EXAMPLE_FILE)) | set(_keys_of(ENV_FILE))
        if key not in known:
            return JSONResponse(
                status_code=400,
                content={
                    "error": f"{key!r} is not a key of .env or .env.example. Fix: pick one "
                    "of the listed keys (or add the line to .env.example first)"
                },
            )
        if "\n" in value or "\r" in value:
            return JSONResponse(
                status_code=400,
                content={"error": "the value must be one line. Fix: remove the newline"},
            )
        # the fingerprint and the event use the CURRENT settings (the ones the server runs on);
        # building them BEFORE the rewrite is what keeps a STD_WORK_URL edit honest
        try:
            settings: Settings | None = Settings()
        except Exception:  # a broken .env is exactly when the editor is needed
            settings = None
        lines = _read_lines(ENV_FILE)
        out = list(lines)
        replaced = False
        for i, line in enumerate(out):
            parsed = _split_line(line)
            if parsed and parsed[0] == key:
                out[i] = f"{key}={value}{parsed[2]}"
                replaced = True
        if not replaced:
            out.append(f"{key}={value}")
        ENV_FILE.parent.mkdir(parents=True, exist_ok=True)
        ENV_FILE.write_text("\n".join(out) + "\n", encoding="utf-8")
        ENV_FILE.chmod(0o600)
        recorded = False
        fingerprint = hashlib.sha256(value.encode()).hexdigest()
        if settings is not None:
            try:
                import psycopg

                with psycopg.connect(settings.std_work_url.get_secret_value()) as work:
                    events.record(
                        work,
                        events.Actor(actor, "human"),
                        "env.set",
                        "env",
                        key,
                        payload={"key": key, "value_sha256": fingerprint},
                    )
                recorded = True
            except Exception:  # unreachable stdwork must not block the editor (it fixes it)
                recorded = False
        return JSONResponse({"out": f"{key} updated", "recorded": recorded})
