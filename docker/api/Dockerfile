# std-api — the owner console image (P3-S13). Build from the repo root:
#   docker build -f docker/api/Dockerfile -t std-api:0.1.0 .
# Base: the same Debian trixie family the refdb image (pgvector ... -trixie) ships, pinned
# by digest so a build is reproducible years later. Network exists at BUILD time only —
# the deploy host never pulls (the P3-S11 rule): build once on a build box, ship with
# `docker save`, load with `docker load` (see docs/implementation/local/LOCAL-START.md).
FROM python:3.13-slim-trixie@sha256:608ead88b4be5e5f73e861b3fc7cc07076c9565a907051140a252e4d7be36534

ENV PYTHONUNBUFFERED=1 \
    PYTHONUTF8=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# uv is pinned too: `uv sync --frozen` reads THE lockfile, never resolves at build time.
RUN pip install --no-cache-dir uv==0.14.0

WORKDIR /app
COPY pyproject.toml uv.lock README.md ./
COPY src ./src
RUN uv sync --frozen --no-default-groups \
    && useradd --create-home app \
    && chown -R app:app /app
USER app

# Container bind: STD_WEB_BIND defaults to the container's own eth0 address (RFC1918 —
# the same gate the CLI serve path enforces; setting STD_WEB_BIND=0.0.0.0 REFUSES to
# start, by design). Plain HTTP: the token gates the API, TLS is the network's job.
CMD ["sh", "-c", "export STD_WEB_BIND=${STD_WEB_BIND:-$(python -c 'import socket;print(socket.gethostbyname(socket.gethostname()))')}; exec /app/.venv/bin/uvicorn standard.api.server:app --host \"$STD_WEB_BIND\" --port \"${STD_WEB_PORT:-8000}\""]
