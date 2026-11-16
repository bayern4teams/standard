"""Retries and the GPU queue (30-phase-2.md P2-S02, D28).

`send` sends the observed values of a binding to a model endpoint as one batch. A batch that
cannot be sent is retried with exponential backoff (one `gpu.retry` event per retry, not per HTTP
call); when the retries run out, its values go to `work.work_queue` as `gpu_unavailable`, one
`gpu.queue` event is recorded, and the command still succeeds: the run goes on (D28).
"""

from __future__ import annotations

import random
from typing import Any

import psycopg
from tenacity import RetryCallState, Retrying, retry_if_exception_type, stop_after_attempt

from standard import events
from standard.bindings.confirm import require_confirmed
from standard.config import Settings
from standard.models import ModelError
from standard.models.client import GpuUnavailable, ModelClient

BASE_S = 1
CAP_S = 60
ACTOR = events.Actor("std", "system")
# The queue phase that needs each role's endpoint (work_queue.phase of 0011_ai.sql).
# ponytail: `send` serves the roles embed and llm; rerank and decision join with their phases.
PHASE = {"embed": "tier1", "rerank": "rerank", "decision": "tier2", "llm": "tier3"}
VALUES_SQL = (
    "SELECT value_id, norm_value FROM work.observed_value WHERE binding_id = %s ORDER BY value_id"
)
QUEUE_SQL = (
    "INSERT INTO work.work_queue (value_id, phase, reason, attempts, enqueued_event) "
    "SELECT unnest(%s::bigint[]), %s, 'gpu_unavailable', %s, %s "
    "ON CONFLICT (value_id, phase) DO UPDATE SET reason = 'gpu_unavailable', "
    "attempts = work.work_queue.attempts + EXCLUDED.attempts, next_try_at = now(), "
    "enqueued_event = EXCLUDED.enqueued_event"
)


def backoff(n: int, rng: random.Random) -> float:
    """The delay in seconds before retry n (1, 2, ...): `BASE_S * 2^(n-1)`, jittered by 0.5 to
    1.5, at most `CAP_S`."""
    return float(min(CAP_S, BASE_S * 2 ** (n - 1) * rng.uniform(0.5, 1.5)))


def retrying_for(
    settings: Settings, work: psycopg.Connection[Any], role: str, binding_id: int
) -> Retrying:
    """The retry policy of D28: exponential backoff, one `gpu.retry` event per retry, the last
    `GpuUnavailable` re-raised. The caller must not be inside a transaction (each retry commits)."""

    def record_retry(state: RetryCallState) -> None:
        exc = state.outcome.exception() if state.outcome else None
        events.record(
            work, ACTOR, "gpu.retry", "binding", str(binding_id),
            reason=str(exc), payload={"role": role, "retry": state.attempt_number},
        )  # fmt: skip
        work.commit()  # the retry is on record before the wait

    rng = random.Random()  # noqa: S311
    return Retrying(
        stop=stop_after_attempt(settings.std_gpu_max_retries + 1),
        wait=lambda state: backoff(state.attempt_number, rng),
        retry=retry_if_exception_type(GpuUnavailable),
        before_sleep=record_retry,
        reraise=True,
    )


def queue(
    settings: Settings,
    work: psycopg.Connection[Any],
    role: str,
    binding_id: int,
    ids: list[int],
    exc: GpuUnavailable,
) -> str:
    """Put the values on `work.work_queue` as `gpu_unavailable` (one `gpu.queue` event); returns the
    line to print."""
    event_id = events.record(
        work, ACTOR, "gpu.queue", "binding", str(binding_id),
        reason=str(exc), payload={"role": role, "values": len(ids)},
    )  # fmt: skip
    work.execute(QUEUE_SQL, [ids, PHASE[role], settings.std_gpu_max_retries, event_id])
    work.commit()
    return f"{len(ids)} values queued as gpu_unavailable: {exc}"


def send(settings: Settings, role: str, binding_id: int) -> str:
    """Send the values of a binding to the endpoint of `role` (embed or llm) in one batch.
    Returns the line to print."""
    client = ModelClient(settings)
    calls = {
        "embed": client.embed,
        "llm": lambda texts: client.chat([{"role": "user", "content": "\n".join(texts)}]),
    }
    if role not in calls:
        raise ModelError(f"std model send serves the roles {', '.join(calls)}, not {role!r}")
    require_confirmed(settings, binding_id)  # D8: nothing is read or sent for any other binding
    with psycopg.connect(settings.std_work_url.get_secret_value()) as work:
        rows = work.execute(VALUES_SQL, [binding_id]).fetchall()
        if not rows:
            raise ModelError(
                f"binding {binding_id} has no observed values. Fix: run `std run --binding "
                f"{binding_id}` first"
            )
        ids, texts = [r[0] for r in rows], [r[1] for r in rows]

        retrying = retrying_for(settings, work, role, binding_id)
        try:
            retrying(calls[role], texts)
        except GpuUnavailable as exc:
            return queue(settings, work, role, binding_id, ids, exc)
    return f"{len(ids)} values sent to the {role} endpoint"
