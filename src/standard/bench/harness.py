"""`std bench run` (30-phase-2.md P2-S09; ground-truth-guide.md §8): the tiers on the labelled items
of the ground truth, with the metrics, the recommendation and the report folder.

The systems are tier 0 (`tier0.decide`), tier 1 (lexical `tier1.retrieve`, one configuration) and
tier 3 (`tier3._decide`, once in the shown order and once shuffled). They only suggest: nothing here
writes `work.value_mapping`. The suggestions of blind items are never read: the label file is read
by column and the suggestion columns are not among them (§8.3).

ponytail: tier 2, embedders and rerankers are not built (the owner skipped their models,
2026-11-15), so a config that lists them is refused; tier 1 is lexical. A run needs every listed
tier-3 model served when its turn comes (the endpoint serves the model by name); there is no
resume across invocations. The GPU snapshot and the model load time of the plan are not read.
"""

from __future__ import annotations

import hashlib
import json
import os
import random
import re
import resource
import time
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, NoReturn

import psycopg
import pyarrow.parquet as pq
import yaml
from psycopg.rows import dict_row

from standard import events
from standard.bench import metrics, report
from standard.config import Settings
from standard.match import phases, tier0, tier1, tier3
from standard.models import ModelError
from standard.models.client import GpuUnavailable, ModelClient
from standard.norm import norm_value
from standard.profile.profile import detect_languages

SYSTEM = events.Actor("std", "system")
SEED = 0  # the shuffle of the second pass
SPLITS = ("calibration", "test")
# F15 (RT-37/N7): the status enum of ground-truth-guide.md §5; a status outside it (a typo like
# `lablled`) would silently benchmark the row as `labeled` and relabel the gold semantics.
STATUSES = ("labeled", "ambiguous", "invalid", "skip_unreadable")
BINDING_ID = (
    0  # no binding: names scoped to one binding are not used (ponytail: one scope-free run)
)
# The label columns that are read. The suggestion columns (`suggested_by_model`,
# `suggested_answer`) are not among them: a blind item's suggestion is never seen (§8.3).
LABEL_COLUMNS = [
    "value_id", "value", "binding", "context", "part_index", "status", "authority",
    "authority_version", "authority_id", "match_type", "candidates",
]  # fmt: skip
ACTIVE_SQL = (
    "SELECT a.code, r.version FROM ref.authority a "
    "JOIN ref.authority_release r USING (authority_id) WHERE r.status = 'active'"
)
# The current exact entity of each (authority code, external id) pair (step 2), through the merges.
MAP_SQL = (
    "SELECT x.code, x.ext, public_api.resolve(m.entity_id) "
    "FROM unnest(%s::text[], %s::text[]) AS x(code, ext) "
    "JOIN ref.authority a ON a.code = x.code "
    "JOIN ref.external_concept c ON c.authority_id = a.authority_id AND c.external_id = x.ext "
    "JOIN ref.entity_external_map m ON m.concept_id = c.concept_id "
    "WHERE m.valid_to IS NULL AND m.match_type = 'exact'"
)
POLICY_SQL = "SELECT * FROM work.match_policy WHERE entity_type = %s"
MODEL_SQL = "SELECT model_key, role, served_name FROM work.model WHERE model_key = ANY(%s)"
# F8: the config keys of the plan's config block; anything else is refused, not ignored.
CONFIG_KEYS = ("name", "entity_types", "split", "tier1", "tier2", "tier3", "k_values")
TIER_KEYS = {
    "tier1": ("embedders", "rerankers", "pool"),
    "tier2": ("models",),
    "tier3": ("models", "max_tool_calls"),
}
K_MAX = 1000  # F11: the largest k a config may ask for (documented in the error). ponytail: the
# house bound on the truth files: no value has a candidate list near this; a larger k reaching an
# approvable policy is F1/F11, and `pool >= k` stays an owner item (O3, REDTEAM round 2).
NAME_MAX = 120  # F4: the config name must leave room for the folder stamp within the 255-byte name
FINAL_SQL = (
    "SELECT payload->>'report' FROM work.decision_event "
    "WHERE action = 'benchmark.final' AND payload->>'config_sha256' = %s LIMIT 1"
)
FINAL_LOCK_SQL = "SELECT pg_try_advisory_lock(hashtext('std.bench.final'))"


class BenchError(Exception):
    """A benchmark that cannot go on. The message says how to fix it (J11)."""


@dataclass
class Config:
    name: str
    entity_types: list[str]
    split: str
    pool: int
    tier3_models: list[str]
    max_tool_calls: int
    k_values: list[int]


def _is_count(value: object) -> bool:
    """An integer of 1 or more; `bool` is an int in Python and is not a count."""
    return isinstance(value, int) and not isinstance(value, bool) and value >= 1


def _unknown_keys(data: object, allowed: tuple[str, ...], where: str) -> None:
    """F8 (RT-33, N7): a key outside the plan's config block names nothing the harness reads: a
    typo would silently run a different benchmark, so an unknown key is refused by name."""
    if isinstance(data, dict) and (bad := sorted(str(k) for k in data if k not in allowed)):
        raise BenchError(
            f"the config has unknown {where} key(s) {', '.join(bad)}. Fix: the {where} keys "
            f"are {', '.join(allowed)}"
        )


def load_config(raw: str, final: bool) -> Config:
    """The YAML config (the plan, step 7 of P2-S09); `final` forces the test split."""
    try:
        data = yaml.safe_load(raw)
        _unknown_keys(data, CONFIG_KEYS, "config")
        tier1_cfg, tier2_cfg, tier3_cfg = data["tier1"], data["tier2"], data["tier3"]
        for name, cfg in (("tier1", tier1_cfg), ("tier2", tier2_cfg), ("tier3", tier3_cfg)):
            _unknown_keys(cfg, TIER_KEYS[name], name)
        config = Config(
            name=str(data["name"]),
            entity_types=[str(t) for t in data["entity_types"]],
            split="test" if final else str(data["split"]),
            pool=tier1_cfg["pool"],
            tier3_models=[str(m) for m in tier3_cfg["models"]],
            max_tool_calls=tier3_cfg["max_tool_calls"],
            k_values=data["k_values"],
        )
        listed = [*tier1_cfg["embedders"], *tier1_cfg["rerankers"], *tier2_cfg["models"]]
    except (yaml.YAMLError, KeyError, TypeError, ValueError) as exc:
        raise BenchError(
            f"the config is not valid ({type(exc).__name__}: {exc}). Fix: it needs name, "
            "entity_types, split, tier1 {embedders, rerankers, pool}, tier2 {models}, "
            "tier3 {models, max_tool_calls} and k_values"
        ) from exc
    if listed:
        raise BenchError(
            f"the config lists {', '.join(map(str, listed))}: embedders, rerankers and tier 2 are "
            "not built in this version. Fix: leave tier1 embedders and rerankers and tier2 models "
            "empty"
        )
    if not _is_count(config.pool):
        raise BenchError(
            f"tier1 pool is {config.pool!r}, not a whole number of 1 or more. "
            "Fix: set pool to an integer of 1 or more"
        )
    if (
        isinstance(config.max_tool_calls, bool)
        or not isinstance(config.max_tool_calls, int)
        or config.max_tool_calls < 0
    ):  # F8 (N7): 0 is legal, a negative or non-int is not
        raise BenchError(
            f"tier3 max_tool_calls is {config.max_tool_calls!r}, not a whole number of 0 or "
            "more. Fix: set max_tool_calls to an integer of 0 or more"
        )
    if not isinstance(config.k_values, list) or not all(
        _is_count(k) and k <= K_MAX for k in config.k_values
    ):  # F11 (N5): a k above the bound reaches an approvable policy the database cannot hold
        raise BenchError(
            f"k_values is {config.k_values!r}, not a list of whole numbers of 1 or more and at "
            f"most {K_MAX}. Fix: set k_values to integers from 1 to {K_MAX} (the largest "
            "candidate list the benchmark supports), for example [1, 5, 10]"
        )
    if config.split not in SPLITS or not config.entity_types or not config.k_values:
        raise BenchError(
            "the config needs split calibration or test, at least one entity type and k_values. "
            "Fix: edit the config"
        )
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", config.name):
        raise BenchError("the name of the config may hold letters, digits, _ . and - only")
    if len(config.name) > NAME_MAX:  # F4 (C.name_long): no folder name can hold it
        raise BenchError(
            f"the name of the config is {len(config.name)} characters. Fix: a name of at most "
            f"{NAME_MAX} characters (the report folder adds its 12-character stamp inside the "
            "255-byte file-name limit)"
        )
    return config


# --------------------------------------------------------------------------- the items


def _active_versions(ref: psycopg.Connection[Any]) -> dict[str, str]:
    return dict(ref.execute(ACTIVE_SQL).fetchall())


def _has_surrogate(text: str) -> bool:
    """True if text holds a lone surrogate. F13 (RT3 N5): `json.loads` decodes a `\\udXXX`
    escape into a character utf-8 cannot encode, and psycopg dies on it mid-run at the first
    SQL dump (a raw `UnicodeEncodeError`, no Fix) - so it is refused with the NUL check."""
    return any("\ud800" <= ch <= "\udfff" for ch in text)


def _json_has_surrogate(value: object) -> bool:
    """`_has_surrogate` over every string key and value of a parsed JSON document."""
    if isinstance(value, str):
        return _has_surrogate(value)
    if isinstance(value, dict):
        return any(_json_has_surrogate(k) or _json_has_surrogate(v) for k, v in value.items())
    if isinstance(value, list):
        return any(_json_has_surrogate(v) for v in value)
    return False


def _check_labels(entity_type: str, labels: list[dict[str, Any]]) -> None:
    """F3 (RT-37): every label row is refused at load, with the line it sits on, before anything
    runs. `value_id`, `value` and `status` are text, `status` one of STATUSES (F15), the other
    read columns text or null, `context` a JSON object and `candidates` a JSON list of
    {authority, id} objects - non-empty for `ambiguous` (F14); no read column holds a NUL or a
    lone surrogate escape (F13; an unmappable gold is refused in `_items`, where the mapping
    is known)."""
    path = f"labels/{entity_type}.parquet"

    def bad(n: int, r: dict[str, Any], field: str, why: str) -> NoReturn:
        raise BenchError(
            f"{path} line {n}: {field} of value {r['value_id']!r} {why}. Fix: repair the label "
            "file: value and status are text, context is a JSON object and candidates a JSON "
            "list of objects with authority and id, none holding a NUL character or a lone "
            "surrogate escape"
        )

    def no_candidates(n: int, r: dict[str, Any], shape: str) -> NoReturn:
        # F14 (RT3 N6): guide §5 - `candidates` for `ambiguous` is ">=2 {authority, id}"; an
        # ambiguous label with none is not a valid shape. Refused, not benchmarked as an item
        # that silently leaves the recall denominator (F5's class).
        raise BenchError(
            f"{path} line {n}: candidates of value {r['value_id']!r} is {shape}: an ambiguous "
            "label must name its candidates (ground-truth-guide.md §5: two or more objects "
            "with authority and id). Fix: list the plausible candidates, or label the value "
            "labeled, invalid or skip_unreadable"
        )

    def parse(n: int, r: dict[str, Any], field: str) -> Any:
        try:
            return json.loads(r[field])
        except ValueError:
            bad(n, r, field, "is not valid JSON")

    for n, r in enumerate(labels, start=1):
        for field in ("value_id", "value", "status"):
            if not isinstance(r[field], str):
                bad(n, r, field, f"is {r[field]!r}, not text")
        if r["status"] not in STATUSES:  # F15: a status typo must not silently mean `labeled`
            bad(n, r, "status", f"is {r['status']!r}, not one of {', '.join(STATUSES)}")
        for field in (
            "binding",
            "context",
            "authority",
            "authority_version",
            "authority_id",
            "match_type",
            "candidates",
        ):
            if r[field] is not None and not isinstance(r[field], str):
                bad(n, r, field, f"is {r[field]!r}, not text")  # fmt: skip
        for field in LABEL_COLUMNS:  # F3/F13: NUL and lone surrogates refuse here, not at SQL
            if isinstance(r[field], str) and "\x00" in r[field]:
                bad(n, r, field, "holds a NUL character")  # fmt: skip
            if isinstance(r[field], str) and _has_surrogate(r[field]):  # fmt: skip
                bad(n, r, field, "holds a lone surrogate escape")  # fmt: skip
        if r["context"]:
            if not isinstance(ctx := parse(n, r, "context"), dict):
                bad(n, r, "context", f"is {ctx!r}, not a JSON object")
            if _json_has_surrogate(ctx):  # F13: the escape is a real character only after parse
                bad(n, r, "context", "holds a lone surrogate escape")
        if r["status"] == "ambiguous" and not r["candidates"]:
            no_candidates(n, r, "empty")  # F14: NULL or '' on an ambiguous row
        if r["candidates"]:
            cands = parse(n, r, "candidates")
            if not isinstance(cands, list):
                bad(n, r, "candidates", f"is {cands!r}, not a JSON list")
            if r["status"] == "ambiguous" and not cands:
                no_candidates(n, r, "an empty JSON list")  # F14: `[]` on an ambiguous row
            for c in cands:
                if (
                    not isinstance(c, dict)
                    or not isinstance(c.get("authority"), str)
                    or "id" not in c
                ):
                    bad(
                        n,
                        r,
                        "candidates",  # fmt: skip
                        f"holds {c!r}, not an object with a text authority and an id",
                    )
            if _json_has_surrogate(cands):  # F13
                bad(n, r, "candidates", "holds a lone surrogate escape")


def _check_versions(labels: list[dict[str, Any]], active: dict[str, str]) -> None:
    """Step 1: every authority version of the labels is the active release."""
    for code, version in sorted(
        {(r["authority"], r["authority_version"]) for r in labels if r["authority"]}
    ):
        if active.get(code) != version:
            raise BenchError(
                f"ground truth was labelled against {version}; active is "
                f"{active.get(code, 'none')} (authority {code}). Fix: load the release the labels "
                "were made against, or label again"
            )


def _pairs(labels: list[dict[str, Any]]) -> set[tuple[str, str]]:
    """The (authority, external id) pairs of the label rows and of their ambiguous candidates."""
    found = {(r["authority"], r["authority_id"]) for r in labels if r["authority_id"]}
    for r in labels:
        if r["status"] == "ambiguous" and r["candidates"]:
            found |= {(c["authority"], str(c["id"])) for c in json.loads(r["candidates"])}
    return found


def _items(
    labels: list[dict[str, Any]], mapping: dict[tuple[str, str], list[int]], ids: set[str],
    entity_type: str, split: str,
) -> list[dict[str, Any]]:  # fmt: skip
    """One item per value (and part) of the split, with its gold entities and match types."""
    groups: dict[tuple[str, int], list[dict[str, Any]]] = defaultdict(list)
    for r in labels:
        if r["value_id"] in ids and r["status"] != "skip_unreadable":
            groups[(r["value_id"], r["part_index"] or 0)].append(r)
    items = []
    for (value_id, part), rows in groups.items():
        statuses = {r["status"] for r in rows}
        status = (
            "invalid"
            if "invalid" in statuses
            else "ambiguous"
            if "ambiguous" in statuses
            else "labeled"
        )
        gold: list[tuple[int | None, str | None]] = []
        for r in rows:
            if status == "ambiguous" and r["status"] == "ambiguous":
                for c in json.loads(r["candidates"] or "[]"):
                    key = (c["authority"], str(c["id"]))
                    # F5: a silent None gold is refused, not dropped
                    if not (found := mapping.get(key)):
                        raise BenchError(  # fmt: skip
                            f"the ambiguous label of {value_id} names candidate {key[0]}/"
                            f"{key[1]}, which maps to no current exact entity. Fix: load the "
                            "release the labels were made against, or correct the candidate"
                        )
                    gold += [(e, None) for e in found]
            elif status == "labeled":
                if not r["authority_id"]:  # F5 (RT-38): a labeled gold must name an authority id
                    raise BenchError(
                        f"the label of {value_id} is labelled 'labeled' with no authority_id: "
                        "its gold entity is unknown. Fix: label the value against an external "
                        "id, or mark it ambiguous or invalid"
                    )
                if not (found := mapping.get((r["authority"], r["authority_id"]))):
                    raise BenchError(
                        f"the label of {value_id} ({r['authority']}/{r['authority_id']}) maps "
                        "to no current exact entity. Fix: load the release the labels were made "
                        "against, or correct the authority id"
                    )
                gold += [(e, r["match_type"]) for e in found]
        first = rows[0]
        items.append(
            {
                "value_id": value_id if part == 0 else f"{value_id}#{part}",
                "value": first["value"], "entity_type": entity_type, "split": split,
                "db": str(first["binding"]).split(".")[0],
                "table": str(first["binding"]).split(".")[-2:][0],
                "column": str(first["binding"]).split(".")[-1],
                "context": json.loads(first["context"]) if first["context"] else {},
                "lang": next(iter(detect_languages([first["value"]])), "und"),
                "status": status,
                "gold_entities": [e for e, _ in gold], "gold_match_types": [m for _, m in gold],
            }
        )  # fmt: skip
    return items


def _row(item: dict[str, Any], system: str, run: int, **kw: Any) -> dict[str, Any]:
    row = {
        "value_id": item["value_id"], "entity_type": item["entity_type"], "db": item["db"],
        "lang": item["lang"], "split": item["split"], "system": system, "run": run,
        "candidates": [], "scores": [], "gold_entities": item["gold_entities"],
        "gold_match_types": item["gold_match_types"], "gold_status": item["status"],
        "answer_entity": None, "answer_match_type": None, "answer_candidates": [],
        "confidence": None, "latency_s": 0.0,
    }  # fmt: skip
    row.update(kw)
    row["correct"] = metrics.correct(row)
    return row


# --------------------------------------------------------------------------- the systems


def _tier0(
    ref: psycopg.Connection[Any], work: psycopg.Connection[Any], items: list[dict[str, Any]],
    policy: dict[str, Any],
) -> list[dict[str, Any]]:  # fmt: skip
    rows = []
    for item in items:
        start = time.perf_counter()
        result = tier0.decide(
            ref, work, binding={"binding_id": BINDING_ID, "entity_type": item["entity_type"]},
            norm_value=norm_value(item["value"]), display_value=item["value"],
            context=item["context"], policy={**policy, "tier0_paused": False},
        )  # fmt: skip
        decided = {"resolved": "exact", "invalid": "invalid"}.get(result.state)
        rows.append(
            _row(
                item,
                "tier0",
                0,
                latency_s=time.perf_counter() - start,
                answer_entity=result.entity_id,
                answer_match_type=decided,
                answer_candidates=[c.entity_id for c in result.candidates],
            )  # fmt: skip
        )
    return rows


def _tier1(
    ref: psycopg.Connection[Any], work: psycopg.Connection[Any], items: list[dict[str, Any]],
    policy: dict[str, Any], pool: int,
) -> list[dict[str, Any]]:  # fmt: skip
    rows = []
    for item in items:
        start = time.perf_counter()
        found = tier1.retrieve(
            ref, work, binding={"binding_id": BINDING_ID, "entity_type": item["entity_type"]},
            norm_value=norm_value(item["value"]), context=item["context"], policy=policy,
        )[:pool]  # fmt: skip
        rows.append(
            _row(
                item,
                "tier1:lexical",
                0,
                latency_s=time.perf_counter() - start,
                candidates=[c["entity_id"] for c in found],
                scores=[c["lexical"] for c in found],
            )  # fmt: skip
        )
    return rows


def _tier3(
    settings: Settings, ref: psycopg.Connection[Any], items: list[dict[str, Any]],
    lists: dict[str, list[int]], model: str, served: str,
) -> list[dict[str, Any]]:  # fmt: skip
    """The tier-3 model on the same candidate lists as tier 1: once in the order of tier 1, once
    shuffled (models.md §8 rule 3). A value whose answer fails is a wrong answer of its own."""
    client = ModelClient(settings)
    try:
        client.models("llm")
    except ModelError as exc:
        raise phases.EndpointDown(model) from exc
    # C5: reason=a reproducible shuffle of the candidate order, not security (as audit/sample.py);
    # approval: pending owner review; review date 2026-12-01
    rng = random.Random(SEED)  # noqa: S311
    rows = []
    for n, item in enumerate(items):
        top = lists[item["value_id"]]
        binding = {
            "table_name": item["table"], "column_name": item["column"],
            "entity_type": item["entity_type"],
        }  # fmt: skip
        row = {"value_id": n, "display_value": item["value"], "context": item["context"]}
        for run in (0, 1):
            order = top if run == 0 else rng.sample(top, len(top))
            best = tier3._best_names(ref, order)
            start = time.perf_counter()
            try:
                entity, kind, _, _ = tier3._decide(
                    settings, ref, client, binding, row, {i: best.get(i) for i in order}
                )
            except GpuUnavailable as exc:
                raise phases.EndpointDown(model) from exc
            except ModelError:
                raise
            except Exception:  # one value's failure is that value's, as in tier3.run
                entity, kind = None, "none"
            rows.append(
                _row(
                    item,
                    f"tier3:{model}",
                    run,
                    latency_s=time.perf_counter() - start,
                    candidates=order,
                    answer_entity=entity,
                    answer_match_type=kind,
                )  # fmt: skip
            )
    return rows


# --------------------------------------------------------------------------- the run


def _git_commit(root: Path) -> str | None:
    """The commit of HEAD of the repository the app runs from, read from `.git` (no subprocess).
    ponytail: None when the app is not run from a git checkout."""
    git = root / ".git"
    if git.is_file():  # a linked worktree: the file names its git directory
        git = Path(git.read_text(encoding="utf-8").split("gitdir:")[1].strip())
    if not (git / "HEAD").is_file():
        return None
    head = (git / "HEAD").read_text(encoding="utf-8").strip()
    if not head.startswith("ref: "):
        return head
    name = head[5:]
    common = (
        git / (git / "commondir").read_text(encoding="utf-8").strip()
        if (git / "commondir").is_file()
        else git
    )
    if (common / name).is_file():
        return (common / name).read_text(encoding="utf-8").strip()
    packed = common / "packed-refs"
    lines = packed.read_text(encoding="utf-8").splitlines() if packed.is_file() else []
    return next((ln.split()[0] for ln in lines if ln.endswith(f" {name}")), None)


def _check_output(base: Path) -> None:
    """F4 (RT-30): the output folder is validated before the run, so an unwritable path fails in
    seconds, not after the hours a tier-3 run can take (and no results are lost to it)."""
    if base.is_symlink() and not base.is_dir():
        # F12 (RT3 N9): a dangling symlink is not a writability problem - mkdir over it is the
        # wrong remedy, so the Fix names the link, the only thing to remove here.
        raise BenchError(
            f"the report folder path {base} is a symlink to {os.readlink(base)!r}, which leads "
            "to no directory. Fix: remove the symlink; the run creates the benchmark folder "
            "itself"
        )
    if base.exists() and not base.is_dir():
        raise BenchError(
            f"{base} exists and is not a directory. Fix: remove it so the report folders can "
            "be written under the ground truth"
        )
    if not base.is_dir():
        try:
            base.mkdir(parents=True)
        except OSError as exc:
            raise BenchError(
                f"cannot create the report folder {base} ({exc.strerror}). Fix: make the "
                "ground-truth folder writable"
            ) from exc
    if not os.access(base, os.W_OK | os.X_OK):
        raise BenchError(
            f"the report folder {base} is not writable. Fix: make it writable before the run"
        )


def _folder(base: Path, name: str) -> Path:
    """`<YYYYMMDD-HHMM>-<name>`; a folder or a symlink (F4: also a dangling one) of the same
    name and minute pushes the stamp on; the chosen folder is fixed before the run starts."""
    stamp = datetime.now(UTC)
    for _ in range(24 * 60):
        folder = base / f"{stamp:%Y%m%d-%H%M}-{name}"
        if not folder.exists() and not folder.is_symlink():
            return folder
        stamp += timedelta(minutes=1)
    raise BenchError(
        f"every minute stamp of the next 24 hours is taken under {base}. Fix: remove old "
        "report folders"
    )


def run(settings: Settings, config_file: Path, final: bool) -> str:
    """Run the benchmark of a config; returns the summary line."""
    started = time.perf_counter()
    try:
        raw = config_file.read_bytes()
    except OSError as exc:
        raise BenchError(
            f"cannot read the config {config_file} ({exc.strerror}). Fix: pass --config FILE"
        ) from exc
    config = load_config(raw.decode("utf-8", "replace"), final)
    config_sha = hashlib.sha256(raw).hexdigest()
    if settings.std_ground_truth_dir is None:
        raise BenchError(
            "STD_GROUND_TRUTH_DIR is not set. Fix: set it in .env to the ground-truth folder"
        )
    gt = settings.std_ground_truth_dir
    _check_output(gt / "benchmark")  # F4: the output folder is validated and the report folder
    folder = _folder(gt / "benchmark", config.name)  # chosen here, before the tiers ever run
    with (
        psycopg.connect(settings.std_work_url.get_secret_value(), autocommit=True) as work,
        psycopg.connect(settings.std_ref_url.get_secret_value(), autocommit=True) as ref,
    ):
        if final:
            # ponytail: the lock lasts for this connection, so two finals of one config cannot
            # both pass the check below.
            if work.execute(FINAL_LOCK_SQL).fetchone() != (True,):
                raise BenchError("another --final run is active. Fix: wait for it to finish")
            if used := work.execute(FINAL_SQL, [config_sha]).fetchone():
                raise BenchError(
                    f"--final was already used for this configuration (report {used[0]}): the "
                    "test split is used once. Fix: change the configuration, or run without --final"
                )
        served = {
            key: name
            for key, role, name in work.execute(MODEL_SQL, [config.tier3_models]).fetchall()
            if role == "llm"
        }  # fmt: skip
        if missing := [m for m in config.tier3_models if m not in served]:
            raise BenchError(
                "the config names tier-3 models that are not registered as llm: "
                f"{', '.join(missing)}. Fix: register them with `std model register`"
            )
        ref.execute("SET default_transaction_read_only = on")  # the tools never write (#60)
        active = _active_versions(ref)
        rows: list[dict[str, Any]] = []
        for entity_type in config.entity_types:
            rows += _run_type(settings, config, gt, ref, work, active, served, entity_type)
        report.write(
            folder, rows, config, {
                "config_sha256": config_sha, "final": final,
                "git_commit": _git_commit(Path(__file__).resolve().parents[3]),
                "models": served, "reference_data": active, "seed": SEED,
                "engines": _engines(settings, served), "prompts": _prompts(config),
                "wall_clock_s": time.perf_counter() - started,
                "client_rss_mb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024,
            },
        )  # fmt: skip
        payload = {"report": folder.name, "split": config.split, "config_sha256": config_sha}
        events.record(work, SYSTEM, "benchmark.run", "benchmark", folder.name, payload=payload)
        if final:
            events.record(
                work, SYSTEM, "benchmark.final", "benchmark", folder.name, payload=payload
            )
    return f"report written to {folder}"


def _run_type(
    settings: Settings, config: Config, gt: Path, ref: psycopg.Connection[Any],
    work: psycopg.Connection[Any], active: dict[str, str], served: dict[str, str], entity_type: str,
) -> list[dict[str, Any]]:  # fmt: skip
    try:
        labels = pq.read_table(
            gt / "labels" / f"{entity_type}.parquet", columns=LABEL_COLUMNS
        ).to_pylist()
        ids = set(
            json.loads((gt / "splits" / f"{entity_type}.json").read_text(encoding="utf-8"))[
                config.split
            ]
        )
    except (OSError, KeyError, ValueError) as exc:
        raise BenchError(
            f"cannot read the labels or the split of {entity_type} in {gt} ({type(exc).__name__}). "
            "Fix: labels/<type>.parquet and splits/<type>.json (ground-truth-guide §4.3, §5)"
        ) from exc
    _check_labels(entity_type, labels)  # F3: a bad row is refused here, with its line, not later
    _check_versions(labels, active)
    pairs = sorted(_pairs(labels))
    found = ref.execute(MAP_SQL, [[p[0] for p in pairs], [p[1] for p in pairs]]).fetchall()
    mapping: dict[tuple[str, str], list[int]] = defaultdict(list)
    for code, ext, entity in found:
        mapping[(code, ext)].append(entity)
    items = _items(labels, mapping, ids, entity_type, config.split)
    if not items:
        raise BenchError(
            f"no labelled item of {entity_type} in the {config.split} split. Fix: check the split"
        )
    with work.cursor(row_factory=dict_row) as cur:
        policy = cur.execute(POLICY_SQL, [entity_type]).fetchone()
    if policy is None:
        raise BenchError(f"no match policy for type '{entity_type}'. Fix: run `std db migrate`")
    rows = _tier0(ref, work, items, policy) + _tier1(ref, work, items, policy, config.pool)
    if config.tier3_models:
        # Tier 3 sees the top k of tier 1: the smallest k that reaches 99%, else the cap (the k
        # with the highest recall), else the first k of the config.
        recall = metrics.recall(
            [r for r in rows if r["system"].startswith("tier1")], config.k_values
        )
        k = recall["smallest_k"] or (recall["cap"] or {}).get("k") or sorted(config.k_values)[0]
        lists = {
            r["value_id"]: r["candidates"][:k] for r in rows if r["system"].startswith("tier1")
        }
        for model in config.tier3_models:
            as_model = settings.model_copy(
                update={
                    "std_llm_model": served[model],
                    "std_tier3_max_tool_calls": config.max_tool_calls,
                }
            )
            rows += _tier3(as_model, ref, items, lists, model, served[model])
    return rows


def _engines(settings: Settings, served: dict[str, str]) -> dict[str, str | None]:
    """The serving engine of each tier-3 model (from `/v1/models`)."""
    out: dict[str, str | None] = {}
    for model, name in served.items():
        client = ModelClient(settings.model_copy(update={"std_llm_model": name}))
        try:
            out[model] = client.engine("llm")
        except ModelError:
            out[model] = None
    return out


def _prompts(config: Config) -> dict[str, dict[str, str]]:
    """The fixed prompts of tier 3 with their SHA-256 (the user prompt is built per value)."""
    if not config.tier3_models:
        return {}
    texts = {"tier3.system": tier3.SYSTEM_PROMPT, "tier3.final": tier3.FINAL_PROMPT}
    return {
        k: {"sha256": hashlib.sha256(t.encode("utf-8")).hexdigest(), "text": t}
        for k, t in texts.items()
    }
