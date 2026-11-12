"""Recovery suggestions (20-phase-1.md P1-S07; D10, #28, #121).

After tier 0, a `location` or `country` binding whose context has `full_address` sends its
`unresolved` and `suspected_invalid` values to libpostal `POST /parse`, 500 addresses per call. The
`country` and `city` components become `work.recovery_suggestion` rows, each with tier 0 run on the
recovered value. That result is only shown to the reviewer: no mapping is changed (#121).

A libpostal that cannot be reached never fails the run: the failure is recorded in an event.
"""

from __future__ import annotations

import sys
from dataclasses import asdict
from typing import Any

import httpx
import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from standard import events
from standard.config import Settings
from standard.match import tier0
from standard.norm import norm_value

BATCH = 500  # addresses per `POST /parse`
TYPES = ("location", "country")
COMPONENTS = {"location": ("country", "city"), "country": ("country",)}  # choice: see progress.md
TIMEOUT = 120.0  # seconds per call; libpostal parses 500 addresses well inside this
SYSTEM = events.Actor("std", "system")

# Values to recover after `value_id > last`: unresolved, or flagged by P1-S05, with an address, and
# not recovered before (a run that failed half-way continues where it stopped).
ELIGIBLE_SQL = (
    "SELECT o.value_id, o.context->>'full_address' AS address FROM work.observed_value o "
    "JOIN work.value_mapping m ON m.value_id = o.value_id AND m.valid_to IS NULL "
    "WHERE o.binding_id = %s AND o.value_id > %s "
    "AND (m.state = 'unresolved' OR (m.state = 'needs_review' AND m.reason = 'suspected_invalid')) "
    "AND coalesce(o.context->>'full_address', '') <> '' "
    "AND NOT EXISTS (SELECT 1 FROM work.recovery_suggestion r WHERE r.value_id = o.value_id) "
    "ORDER BY o.value_id LIMIT %s"
)
INSERT_SQL = (
    "INSERT INTO work.recovery_suggestion (value_id, source, component, recovered_value, "
    "tier0_result, event_id) VALUES (%s, 'libpostal', %s, %s, %s, %s)"
)


def parse(client: httpx.Client, url: str, addresses: list[str]) -> list[dict[str, str]]:
    """One `POST /parse` call: the first value of each wanted label, per address, in order. One log
    line per call, written to the stderr of the moment (T03 counts these lines)."""
    print(f"POST {url}/parse ({len(addresses)} addresses)", file=sys.stderr, flush=True)
    response = client.post(f"{url}/parse", json={"addresses": addresses})
    response.raise_for_status()
    parsed = response.json()
    if len(parsed) != len(addresses):
        raise ValueError(f"libpostal returned {len(parsed)} results for {len(addresses)} addresses")
    found: list[dict[str, str]] = []
    for item in parsed:
        labels: dict[str, str] = {}
        for c in item["components"]:
            labels.setdefault(c["label"], c["value"])
        found.append(labels)
    return found


def _record_failure(work: psycopg.Connection[Any], run_id: int, exc: Exception) -> None:
    events.record(
        work,
        SYSTEM,
        "suggestion.record",
        "run",
        str(run_id),
        reason=f"recovery failed: {type(exc).__name__}: {exc}",
        payload={"recovery": "failed", "source": "libpostal"},
    )


def recover(
    settings: Settings,
    ref: psycopg.Connection[Any],
    work: psycopg.Connection[Any],
    binding: dict[str, Any],
    policy: dict[str, Any],
    run_id: int,
) -> int:
    """Recover the eligible values of the binding; returns the number of suggestions written."""
    if binding["entity_type"] not in TYPES or "full_address" not in (
        (binding["context"] or {}).get("columns") or {}
    ):
        return 0
    url = settings.std_libpostal_url.rstrip("/")
    components = COMPONENTS[binding["entity_type"]]
    written = last = 0
    try:
        with httpx.Client(timeout=TIMEOUT) as client:
            sha: str | None = None
            while True:
                with work.cursor(row_factory=dict_row) as cur:
                    rows = cur.execute(
                        ELIGIBLE_SQL, [binding["binding_id"], last, BATCH]
                    ).fetchall()
                if not rows:
                    return written
                if sha is None:  # asked only when there is something to recover
                    health = client.get(f"{url}/health")
                    health.raise_for_status()
                    sha = health.json()["model_sha256"]
                found = parse(client, url, [r["address"] for r in rows])
                with work.transaction():  # the events of the batch go with its suggestions
                    for row, labels in zip(rows, found, strict=True):
                        got = {c: labels[c] for c in components if labels.get(c)}
                        if not got:
                            continue
                        event = events.record(
                            work,
                            SYSTEM,
                            "suggestion.record",
                            "value",
                            str(row["value_id"]),
                            reason="recovery",
                            evidence={"source": "libpostal", "model_sha256": sha},
                            payload={"components": got},
                        )
                        for component, text in got.items():
                            result = tier0.decide(
                                ref,
                                work,
                                binding=binding,
                                norm_value=norm_value(text),
                                display_value=text,
                                context={},
                                policy=policy,
                            )
                            work.execute(
                                INSERT_SQL,
                                [row["value_id"], component, text, Jsonb(asdict(result)), event],
                            )
                            written += 1
                last = rows[-1]["value_id"]
    except (httpx.HTTPError, ValueError, KeyError) as exc:
        _record_failure(work, run_id, exc)
        return written
