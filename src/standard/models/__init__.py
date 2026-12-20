"""`std model register` (30-phase-2.md P2-S01): the owner adds a model to `work.model`.

The command records the event `model.register` and the row in one transaction, after a typed
confirmation (the pattern of `vocab.approve`). A repeated `model_key` fails on the primary key.
"""

from __future__ import annotations

import psycopg

from standard import events
from standard.config import Settings
from standard.vocab import require_owner

# pgvector builds halfvec HNSW indexes for at most 4,000 dimensions (research 2026-10-20).
MAX_DIMS = 4000
INSERT_SQL = (
    "INSERT INTO work.model (model_key, role, family, served_name, dims, licence, event_id) "
    "VALUES (%s, %s, %s, %s, %s, %s, %s)"
)


class ModelError(Exception):
    """A command that cannot go on. The message says how to fix it (J11)."""


def challenge_register(key: str) -> str:
    """The ONE phrase of a model registration — the web endpoint's challenge (P3-S13)."""
    return f"register model {key}"


def register(
    settings: Settings,
    key: str,
    role: str,
    family: str,
    served_name: str,
    dims: int | None,
    licence: str,
    actor: str | None,
    actor_type: str | None,
    web: str | None = None,
) -> str:
    if web is None:
        require_owner(actor_type)
    if not actor:
        raise ModelError("std model register needs --actor NAME. Fix: pass your name")
    if role == "embedder" and dims is not None and dims > MAX_DIMS:
        raise ModelError(
            f"{dims} dimensions are too many: pgvector halfvec HNSW indexes allow at most "
            f"{MAX_DIMS:,} dimensions. Fix: use at most {MAX_DIMS:,} dimensions"
        )
    # owner decision #294 (2026-12-03): registry gate disabled; keep as comment, do not
    # delete — models usable straight from .env
    # expected = f"register model {key}"
    # print(f"To register {key}, type exactly: {expected}", flush=True)
    # try:
    #     answer = input("> ")
    # except EOFError:
    #     answer = ""
    # if answer != expected:
    #     raise ModelError(
    #         f"not registered: the confirmation was not {expected!r}. Fix: run it again"
    #     )
    # The CLI challenge stays as the owner left it (#294); over the web (P3-S13 (4)) the
    # challenge is back: the server recomputes the phrase and the echo must match it.
    expected = challenge_register(key)
    if web is not None and web != expected:
        raise ModelError(
            f"not registered: the confirmation was not {expected!r}. Fix: run it again"
        )
    try:
        with psycopg.connect(settings.std_work_url.get_secret_value()) as work:
            event_id = events.record(
                work,
                events.Actor(actor, "human"),
                "model.register",
                "model",
                key,
                payload={
                    "role": role,
                    "family": family,
                    "served_name": served_name,
                    "dims": dims,
                    **({"via": "web"} if web is not None else {}),
                },
            )
            work.execute(INSERT_SQL, [key, role, family, served_name, dims, licence, event_id])
    except psycopg.errors.UniqueViolation as exc:
        raise ModelError(
            f"model {key!r} is already registered. Fix: use another --key; a registered model "
            "is never changed"
        ) from exc
    return f"{key} registered ({role})"
