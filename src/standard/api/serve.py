"""The uvicorn start of std-api (P3-S13).

`std console serve` arrives here after `require_owner` (a human started it in a terminal) and
after `gate.assert_bind` has refused any public bind address (ruling (a)). Plain HTTP on the
isolated LAN is the owner's explicit choice; the installation token is what gates the API.
"""

from __future__ import annotations

import os


def run(bind: str, token: str, port: int | None = None) -> int:
    """Serve the API on bind:port until interrupted. port defaults to STD_WEB_PORT (0 = the
    OS picks a free one, handy for tests)."""
    import uvicorn

    from standard.api.app import create_app

    if port is None:
        port = int(os.environ.get("STD_WEB_PORT", "0"))
    print(
        f"std-api listening on http://{bind}:{port} — UI at /, docs at /docs, every /api/* "
        "call needs the installation token",
        flush=True,
    )
    uvicorn.run(create_app(token=token), host=bind, port=port, log_level="warning")
    return 0
