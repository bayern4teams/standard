"""`std policy approve` (30-phase-2.md P2-S10; design.md D30a, D5, #86): the owner approves the
recommendation of a benchmark report and it becomes the next policy version of the type.

This module and `audit/pause.py` are the only code paths that insert a policy version. The pause
changes only `tier0_paused`; this command writes the models, k, the tier 3 band and the calibration.
The report is the folder of `std bench report` (P2-S09): `metrics.json` and `recommendation.json`,
both keyed by entity type, and `run.json` with their SHA-256 under `sha256`.
"""

from __future__ import annotations

import hashlib
import json
from decimal import Decimal
from pathlib import Path
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

from standard import events
from standard.bindings import confirm
from standard.config import Settings
from standard.vocab import require_owner

REPORT_FILES = ("metrics.json", "recommendation.json")
COLUMNS = (
    "k", "enabled_tiers", "tier2_model", "tier3_model", "embedder_model", "reranker_model",
    "tier3_band_low", "tier3_band_high", "calibration",
)  # fmt: skip
MODEL_COLUMNS = ("tier2_model", "tier3_model", "embedder_model", "reranker_model")
# The next version: everything of the current one, but the columns the report decides (and the
# error target when the owner passes one). tier0_paused and audit_rate are carried over.
NEW_VERSION_SQL = (
    "INSERT INTO work.match_policy_version (entity_type, version, error_target, audit_rate, k, "
    "enabled_tiers, tier2_model, tier3_model, embedder_model, reranker_model, tier3_band_low, "
    "tier3_band_high, calibration, tier0_paused, trgm_threshold, event_id) "
    "SELECT entity_type, version + 1, COALESCE(%s::numeric, error_target), audit_rate, %s, "
    "%s::smallint[], %s, %s, %s, %s, %s, %s, %s, tier0_paused, trgm_threshold, %s "
    "FROM work.match_policy WHERE entity_type = %s RETURNING version"
)
MODELS_SQL = "SELECT model_key, family FROM work.model WHERE model_key = ANY(%s)"
TIERS = range(5)  # D25: tiers 0 to 4
FAMILY_RULE = "tier 3 must use a different model family than tier 2 (D26)"


def same_family(a: str, b: str) -> bool:
    """D26, #62: two models of one family; the case and the edges of the name do not count."""
    return a.strip().casefold() == b.strip().casefold()


class PolicyError(Exception):
    """A command that cannot go on. The message says how to fix it (J11)."""


RERUN = "Fix: run the benchmark again with `std bench run`"
Report = tuple[dict[str, Any], dict[str, Any], dict[str, str]]


def challenge_approve(entity_type: str, sha8: str) -> str:
    """The ONE phrase of a policy approval — `typed()` and the web endpoint share it."""
    return f"approve policy {entity_type} {sha8}"


def _report(folder: Path, entity_type: str) -> Report:
    """The recommendation and the metrics of the type, and the SHA-256 of both files, after the
    check against `run.json`. The hashes are those of the bytes that were parsed."""
    fix = "Fix: pass the folder `std bench report` wrote, unchanged since the run"
    try:
        raw = {name: (folder / name).read_bytes() for name in (*REPORT_FILES, "run.json")}
        recorded = json.loads(raw["run.json"])["sha256"]
    except OSError as exc:
        raise PolicyError(f"cannot read the report {folder} ({exc.strerror}). {fix}") from exc
    except (ValueError, KeyError, TypeError) as exc:
        raise PolicyError(f"{folder / 'run.json'} has no `sha256` object. {fix}") from exc
    shas = {name: hashlib.sha256(raw[name]).hexdigest() for name in REPORT_FILES}
    for name in REPORT_FILES:
        if not isinstance(recorded, dict) or recorded.get(name) != shas[name]:
            raise PolicyError(
                f"{name} does not match the SHA-256 in run.json: the file changed after the run. "
                f"{fix}"
            )
    try:
        recommendation = json.loads(raw["recommendation.json"])[entity_type]
        metrics = json.loads(raw["metrics.json"])[entity_type]
    except (ValueError, KeyError, TypeError) as exc:
        raise PolicyError(
            f"the report has no entry for {entity_type!r} in metrics.json and "
            f"recommendation.json. Fix: check --type, or run the benchmark for this type"
        ) from exc
    if missing := [c for c in COLUMNS if c not in recommendation]:
        raise PolicyError(
            f"the recommendation for {entity_type!r} lacks {', '.join(missing)}. {RERUN}"
        )
    k, tiers = recommendation["k"], recommendation["enabled_tiers"]
    if k is not None and type(k) is not int:
        raise PolicyError(f"`k` in the recommendation is {k!r}, not an integer. {RERUN}")
    if not isinstance(tiers, list) or any(type(t) is not int or t not in TIERS for t in tiers):
        raise PolicyError(
            f"`enabled_tiers` in the recommendation is {tiers!r}, not a list of tier numbers "
            f"0 to 4. {RERUN}"
        )
    return recommendation, metrics, shas


def approve(
    settings: Settings,
    report: Path,
    entity_type: str,
    error_target: Decimal | None,
    actor: str | None,
    actor_type: str | None,
    web: str | None = None,
) -> str:
    """Owner-only: after the owner types `approve policy <type> <sha8>`, write the recommendation
    of the report as the next policy version of the type, with the events `benchmark.approve` and
    `policy.change`, in one transaction. `web` (P3-S13): the console echo, checked against the
    phrase THIS server recomputes from the report bytes."""
    if web is None:
        require_owner(actor_type)
    if not actor:
        raise PolicyError("std policy approve needs --actor NAME. Fix: pass your name")
    if error_target is not None and not Decimal(0) < error_target < Decimal(1):
        raise PolicyError(
            f"--error-target {error_target} is not between 0 and 1. Fix: pass a rate such as 0.01"
        )
    rec, metrics, shas = _report(report, entity_type)
    with psycopg.connect(settings.std_work_url.get_secret_value()) as work:
        named = sorted({rec[c] for c in MODEL_COLUMNS if rec[c] is not None})
        known = {r[0]: r[1] for r in work.execute(MODELS_SQL, [named])}
        # owner decision #294 (2026-12-03): registry gate disabled; keep as comment, do not
        # delete — models usable straight from .env
        # if unknown := [m for m in named if m not in known]:
        #     raise PolicyError(
        #         f"the recommendation names models that are not registered: {', '.join(unknown)}. "
        #         "Fix: register them first with `std model register`"
        #     )
        if (
            rec["tier2_model"]
            and rec["tier3_model"]
            and rec["tier2_model"] in known
            and rec["tier3_model"] in known
            and same_family(known[rec["tier2_model"]], known[rec["tier3_model"]])
        ):
            raise PolicyError(
                f"{FAMILY_RULE}. Fix: register a model of another family and run the benchmark "
                "again"
            )
        print(f"Recommendation for {entity_type}:\n{json.dumps(rec, indent=2)}")
        print(f"Metrics for {entity_type}:\n{json.dumps(metrics, indent=2)}", flush=True)
        sha8 = shas["recommendation.json"][:8]
        expected = challenge_approve(entity_type, sha8)
        if web is None:
            confirm.typed(expected)
        elif web != expected:
            raise PolicyError(
                f"not approved: the confirmation was not {expected!r}. Fix: run it again"
            )
        via = {"via": "web"} if web is not None else {}
        who = events.Actor(actor, "human")
        events.record(
            work, who, "benchmark.approve", "benchmark", entity_type,
            payload={"metrics_sha256": shas["metrics.json"],
                     "recommendation_sha256": shas["recommendation.json"], **via},
        )  # fmt: skip
        event = events.record(
            work, who, "policy.change", "policy", entity_type,
            reason="the owner approved the benchmark recommendation",
            payload={**{c: rec[c] for c in COLUMNS},
                     "error_target": None if error_target is None else str(error_target), **via},
        )  # fmt: skip
        try:
            row = work.execute(
                NEW_VERSION_SQL,
                [error_target, rec["k"], rec["enabled_tiers"], rec["tier2_model"],
                 rec["tier3_model"], rec["embedder_model"], rec["reranker_model"],
                 rec["tier3_band_low"], rec["tier3_band_high"], Jsonb(rec["calibration"]), event,
                 entity_type],
            ).fetchone()  # fmt: skip
        except psycopg.errors.UniqueViolation as exc:  # two approvals took the same next version
            raise PolicyError(
                f"another approval of {entity_type!r} was written first; nothing was changed. "
                "Fix: read the current version, then retry `std policy approve`"
            ) from exc
        if row is None:
            raise PolicyError(
                f"{entity_type!r} has no policy to change. Fix: check --type, and run "
                "`std db migrate`"
            )
    return f"policy of {entity_type} is now version {row[0]} (report {sha8})"
