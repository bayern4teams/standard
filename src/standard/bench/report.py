"""The report folder of a benchmark run (30-phase-2.md P2-S09 steps 5 and 6; guide §8.4).

`metrics.json` and `recommendation.json` are keyed by entity type; `run.json` holds their SHA-256
under `sha256`, and `std policy approve` (`match/policy.py`) reads exactly that.
"""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from standard.bench import metrics

SCHEMA = pa.schema(
    [
        ("value_id", pa.string()), ("entity_type", pa.string()), ("db", pa.string()),
        ("lang", pa.string()), ("split", pa.string()), ("system", pa.string()),
        ("run", pa.int64()), ("candidates", pa.list_(pa.int64())),
        ("scores", pa.list_(pa.float64())), ("gold_entities", pa.list_(pa.int64())),
        ("gold_match_types", pa.list_(pa.string())), ("gold_status", pa.string()),
        ("answer_entity", pa.int64()), ("answer_match_type", pa.string()),
        ("answer_candidates", pa.list_(pa.int64())), ("confidence", pa.float64()),
        ("correct", pa.bool_()), ("latency_s", pa.float64()),
    ]
)  # fmt: skip


def _systems_by(rows: list[dict[str, Any]], key: str, k_values: list[int]) -> dict[str, Any]:
    """The metrics of each language group or database (`key` is `lang` or `db`). F10 (RT-48): step
    4 asks the tier-0 precision and coverage per type, language group and database, so each group
    carries them next to the tier-0 accuracy that was already there."""
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        groups[row[key]].append(row)
    out: dict[str, Any] = {}
    for g, found in sorted(groups.items()):
        systems = metrics.compute(found, k_values)["systems"]
        systems["tier0"] = {**systems.get("tier0", {}), **metrics.tier0(found)}
        out[g] = systems
    return out


def _speed(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Values per second of each system: the items of run 0 over the time of all its calls."""
    total: dict[str, float] = defaultdict(float)
    items: dict[str, int] = defaultdict(int)
    for row in rows:
        total[row["system"]] += row["latency_s"]
        items[row["system"]] += row["run"] == 0
    return {s: {"values_per_s": items[s] / total[s] if total[s] else None} for s in sorted(total)}


def type_metrics(rows: list[dict[str, Any]], k_values: list[int]) -> dict[str, Any]:
    """Everything of one entity type (the rows are its rows)."""
    out = metrics.compute(rows, k_values)
    out["tier0"] = metrics.tier0(rows)
    out["items"] = len({r["value_id"] for r in rows})
    out["by_lang"] = _systems_by(rows, "lang", k_values)
    out["by_db"] = _systems_by(rows, "db", k_values)
    out["speed"] = _speed(rows)
    return out


def recommend(measured: dict[str, Any]) -> dict[str, Any]:
    """The policy columns of one type: k (the smallest k that reaches 99%, else the cap), the tier-3
    model with the best accuracy (ties: the first by name), tier 2 off.

    ponytail: no tier 2, so no band and no calibration; the embedder and reranker are none (tier 1
    is lexical). They come with tier 2 and P2-S04.
    """
    lexical = measured["systems"].get("tier1:lexical", {})
    judges = {n: s["accuracy"] for n, s in measured["systems"].items() if n.startswith("tier3:")}
    best = max(sorted(judges), key=lambda n: judges[n], default=None)
    return {
        "k": lexical.get("smallest_k") or (lexical.get("cap") or {}).get("k"),
        "enabled_tiers": [0, 1] + ([3] if best else []),
        "tier2_model": None,
        "tier3_model": best.split(":", 1)[1] if best else None,
        "embedder_model": None,
        "reranker_model": None,
        "tier3_band_low": None,
        "tier3_band_high": None,
        "calibration": {},
    }


def _markdown(name: str, split: str, measured: dict[str, Any], rec: dict[str, Any]) -> str:
    lines = [f"# Benchmark {name} ({split} split)", ""]
    for entity_type, m in measured.items():
        t0 = m["tier0"]
        lines += [
            f"## {entity_type} ({m['items']} items)", "",
            f"- Tier 0: precision {t0['precision']}, coverage {t0['coverage']}.",
            f"- Recommended k: {rec[entity_type]['k']} (a k that reaches 99% recall; if none "
            "does, the k with the highest recall).",
            f"- Recommended tier-3 model: {rec[entity_type]['tier3_model']}.", "",
            "| system | recall@k / accuracy | smallest k | ECE | flip rate |",
            "|---|---|---|---|---|",
        ]  # fmt: skip
        for system, s in m["systems"].items():
            value = s.get("recall_at_k", s.get("accuracy"))
            cells = (system, value, s.get("smallest_k"), s.get("ece"), s.get("flip_rate"))
            lines.append("| " + " | ".join(map(str, cells)) + " |")
        lines += ["", "| pair | error correlation | kappa |", "|---|---|---|"]
        lines += [
            f"| {p} | {v['error_correlation']} | {v['kappa']} |" for p, v in m["pairs"].items()
        ]
        lines.append("")
    return "\n".join(lines)


def write(folder: Path, rows: list[dict[str, Any]], config: Any, info: dict[str, Any]) -> None:
    """Write the five files of the report folder. `run.json` is written last, with the SHA-256 of
    the two files that the approval reads."""
    folder.mkdir(parents=True, exist_ok=True)  # the harness validated and picked it before the run
    measured = {
        t: type_metrics([r for r in rows if r["entity_type"] == t], config.k_values)
        for t in config.entity_types
    }
    rec = {t: recommend(m) for t, m in measured.items()}
    texts = {
        "metrics.json": json.dumps(measured, indent=2, sort_keys=True),
        "recommendation.json": json.dumps(rec, indent=2, sort_keys=True),
        "report.md": _markdown(config.name, config.split, measured, rec),
    }
    for name, text in texts.items():
        (folder / name).write_text(text + "\n", encoding="utf-8")
    pq.write_table(pa.Table.from_pylist(rows, schema=SCHEMA), folder / "predictions.parquet")
    sha = {
        name: hashlib.sha256((folder / name).read_bytes()).hexdigest()
        for name in ("metrics.json", "recommendation.json")
    }
    run = {
        "name": config.name,
        "split": config.split,
        "k_values": config.k_values,
        **info,
        "sha256": sha,
    }
    (folder / "run.json").write_text(
        json.dumps(run, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
