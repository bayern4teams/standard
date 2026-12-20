"""The container entrypoint app (P3-S13): `uvicorn standard.api.server:app`.

The CLI path (`std console serve`) already ran `require_owner` — a human typed the command
in a terminal. The container has no terminal, so the owner's act is the operator .env: no
STD_WEB_TOKEN there, no app. The bind gate still applies: STD_WEB_BIND defaults to the
container's own eth0 address (RFC1918); 0.0.0.0 or a public address REFUSES to start.
"""

from __future__ import annotations

import os

from standard.api import gate
from standard.api.app import create_app


def _build() -> object:
    token = os.environ.get("STD_WEB_TOKEN", "")
    if not token:
        raise RuntimeError(
            "STD_WEB_TOKEN is unset, so the console would be open to the LAN. Fix: run "
            "`std console token` on the owner terminal and set STD_WEB_TOKEN in the stack .env"
        )
    gate.assert_bind(os.environ.get("STD_WEB_BIND") or "127.0.0.1")
    return create_app(token=token)


app = _build()
