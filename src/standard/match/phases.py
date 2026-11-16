"""`std run --phase P` (30-phase-2.md P2-S08; D28): one phase of the matching pipeline over one
binding, with its `phase.start` and `phase.end` events.

Phases: `tier0` (P1-S06), `tier1` (lexical retrieval, P2-S03) and `tier3` (P2-S06). The phases
`rerank` and `tier2` are not built (the owner skipped their models, 2026-11-15).

A phase the policy does not enable for the type is skipped and says so. A phase whose endpoint is
down raises `EndpointDown` before it changes anything. The AI phases only suggest (#59): they never
change `work.value_mapping`.
"""

from __future__ import annotations

from typing import Any

import psycopg
from psycopg.rows import dict_row

from standard import events
from standard.bindings import confirm
from standard.config import Settings
from standard.match import pipeline, tier1, tier3
from standard.models import ModelError
from standard.models.client import GpuUnavailable, ModelClient

PHASES = ("tier0", "tier1", "tier3")
SYSTEM = events.Actor("std", "system")
# Queued values first (D28), then by value_id. ponytail: a queue row stays after its value is done
# (std_app may not DELETE from work.work_queue, 0011_ai.sql); a done value is never selected again.
VALUES_SQL = (
    "SELECT o.value_id, o.norm_value, o.context FROM work.observed_value o "
    "JOIN work.value_mapping m ON m.value_id = o.value_id AND m.valid_to IS NULL "
    "WHERE o.binding_id = %(binding)s AND m.state = ANY(%(states)s) "
    "AND NOT EXISTS (SELECT 1 FROM work.candidate_set c WHERE c.value_id = o.value_id "
    "AND c.ref_fingerprint = %(fp)s AND c.stage = 'retrieved') "
    "ORDER BY EXISTS (SELECT 1 FROM work.work_queue q WHERE q.value_id = o.value_id "
    "AND q.phase = 'tier1') DESC, o.value_id"
)
DISTINCT_SQL = "SELECT count(*) FROM work.observed_value WHERE binding_id = %s"
VECTORS_SQL = "SELECT uses_vectors FROM ref.entity_type WHERE code = %s"
BINDINGS_SQL = (
    "SELECT b.binding_id FROM work.source_binding b JOIN work.source_db d USING (db_id) "
    "WHERE d.name = %s AND b.status = 'confirmed' ORDER BY b.binding_id"
)
POLICY_SQL = "SELECT * FROM work.match_policy WHERE entity_type = %s"


class EndpointDown(ModelError):
    """The endpoint a phase needs does not answer (exit 5)."""

    def __init__(self, model: str) -> None:
        super().__init__(f"start {model} on the GPU (90-owner-actions.md §5), then re-run")


def confirmed_bindings(settings: Settings, db_name: str) -> list[int]:
    """The confirmed bindings of a source database (D8: a suggested one is never run)."""
    with psycopg.connect(settings.std_work_url.get_secret_value()) as work:
        ids = [r[0] for r in work.execute(BINDINGS_SQL, [db_name]).fetchall()]
    if not ids:
        raise pipeline.RunError(
            f"no confirmed binding for database '{db_name}'. Fix: the owner confirms bindings "
            "with `std bindings confirm` (`std bindings list` shows them)"
        )
    return ids


def _need_endpoint(settings: Settings, role: str, model: str) -> None:
    try:
        ModelClient(settings).models(role)
    except GpuUnavailable as exc:
        raise EndpointDown(model) from exc


def _tier1(
    work: psycopg.Connection[Any],
    ref: psycopg.Connection[Any],
    binding: dict[str, Any],
    policy: dict[str, Any],
) -> int:
    """Lexical candidates for the open values without a set for the current fingerprint."""
    if work.execute(pipeline.LOCK_SQL, [binding["binding_id"]]).fetchone() != (True,):
        raise pipeline.RunError(
            f"run already active for binding {binding['binding_id']}. Fix: wait for it to "
            "finish, then run again"
        )
    fp = pipeline.fingerprint(ref, work, policy["version"])
    with work.cursor(row_factory=dict_row) as cur:
        rows = cur.execute(
            VALUES_SQL,
            {"binding": binding["binding_id"], "states": list(pipeline.NON_FINAL), "fp": fp},
        ).fetchall()
    for row in rows:
        found = tier1.retrieve(
            ref, work, binding=binding, norm_value=row["norm_value"],
            context=row["context"], policy=policy,
        )  # fmt: skip
        tier1.save_retrieved(work, row["value_id"], fp, found)
    return len(rows)


def run(settings: Settings, binding_id: int, phase: str) -> str:
    """Run `phase` on a confirmed binding; returns the summary line."""
    with (
        psycopg.connect(settings.std_work_url.get_secret_value(), autocommit=True) as work,
        psycopg.connect(settings.std_ref_url.get_secret_value(), autocommit=True) as ref,
    ):
        binding = confirm.get_binding(work, binding_id)
        entity_type = binding["entity_type"]
        with work.cursor(row_factory=dict_row) as cur:
            policy = cur.execute(POLICY_SQL, [entity_type]).fetchone()
        if policy is None:
            raise pipeline.RunError(
                f"no match policy for type '{entity_type}'. Fix: run `std db migrate`"
            )
        tier = int(phase[-1])
        if tier and tier not in policy["enabled_tiers"]:
            return (
                f"binding {binding_id}: {phase} skipped for entity type {entity_type}: tier "
                f"{tier} is not enabled in its policy"
            )
        if phase == "tier3":  # the model and family checks come first: they are not an outage
            _need_endpoint(settings, "llm", tier3.check_models(settings, work, policy))
        if phase == "tier1" and ref.execute(VECTORS_SQL, [entity_type]).fetchone() == (True,):
            # ponytail: no vector search exists (P2-S04 skipped), so the embedder is only checked
            # here; the vector candidates join when P2-S04 is built.
            _need_endpoint(settings, "embed", policy["embedder_model"] or settings.std_embed_model)
        key = str(binding_id)
        events.record(work, SYSTEM, "phase.start", "binding", key, payload={"phase": phase})
        try:
            if phase == "tier0":
                line = pipeline.run(settings, binding_id, [0])
                processed = work.execute(DISTINCT_SQL, [binding_id]).fetchone()[0]  # type: ignore[index]
            elif phase == "tier1":
                processed = _tier1(work, ref, binding, policy)
                line = f"binding {binding_id}: {processed} values with tier-1 candidates"
            else:
                processed, line = tier3.run(settings, binding_id)
        except BaseException as exc:  # the start never stays without its end
            events.record(
                work, SYSTEM, "phase.end", "binding", key,
                payload={"phase": phase, "processed": 0, "error": type(exc).__name__},
            )  # fmt: skip
            raise
        events.record(
            work, SYSTEM, "phase.end", "binding", key,
            payload={"phase": phase, "processed": processed},
        )  # fmt: skip
    return line
