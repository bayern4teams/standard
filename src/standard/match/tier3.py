"""Tier 3: the reasoning LLM with read-only tools over stdref (30-phase-2.md P2-S06; D25, D26, #59,
#60, #62).

`call_tool` answers one tool call of the model with our own code over `stdref`: no network, no write
(the connection of a run is read-only). `run` asks the LLM about each value that tier 1 left open
and stores one `work.suggestion(tier=3)` per value. It never changes `work.value_mapping`: an AI
tier only suggests (#59). Tier 3 never reads a tier-2 result (D26): its prompt holds the value, its
context and the tier-1 top k.

Logs go to stderr, one JSON object per line: `tool_call` for each tool call executed, and, with
`STD_LOG_PROMPTS=1`, `request` for each model request.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import sys
from collections.abc import Mapping
from typing import Any

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from standard import events
from standard.bindings import confirm
from standard.config import Settings
from standard.match import pipeline, tier1
from standard.match.policy import FAMILY_RULE, MODELS_SQL, same_family
from standard.models import ModelError
from standard.models.client import GpuUnavailable, ModelClient, shaped
from standard.models.gpuqueue import queue, retrying_for
from standard.norm import norm_value

SEARCH_CAP = 20  # search_reference: limit at most 20
SEARCH_DEFAULT = 10
CHILDREN_CAP = 50  # get_children: limit at most 50
NAMES_CAP = 50  # names of one entity in get_entity
MATCH_TYPES = ("exact", "value_narrower", "value_broader", "related", "none")  # D27
SYSTEM = events.Actor("std", "system")


class TierError(Exception):
    """A tier 3 run that cannot go on. The message says how to fix it (J11)."""


def _tool(name: str, description: str, properties: dict[str, Any], required: list[str]) -> Any:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {"type": "object", "properties": properties, "required": required},
        },
    }


_ID = {"type": "integer", "description": "an entity_id of the reference database"}
TOOLS = [
    _tool(
        "search_reference",
        "Search the reference database by name. Returns entities with their best name.",
        {
            "text": {"type": "string"},
            "entity_type": {"type": "string"},
            "limit": {"type": "integer", "description": f"at most {SEARCH_CAP}"},
        },
        ["text", "entity_type"],
    ),
    _tool(
        "get_entity",
        "The names (with a trusted flag), type, attributes and external IDs of one entity.",
        {"entity_id": _ID},
        ["entity_id"],
    ),
    _tool("get_parents", "The parents of one entity.", {"entity_id": _ID}, ["entity_id"]),
    _tool(
        "get_children",
        "The children of one entity.",
        {"entity_id": _ID, "limit": {"type": "integer", "description": f"at most {CHILDREN_CAP}"}},
        ["entity_id"],
    ),
]
ANSWER_SCHEMA = {
    "type": "object",
    "properties": {
        "entity_id": {"type": ["integer", "null"]},
        "match_type": {"enum": list(MATCH_TYPES)},
        "evidence": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"entity_id": {"type": "integer"}, "quote": {"type": "string"}},
                "required": ["entity_id", "quote"],
            },
        },
        "reason": {"type": "string"},
    },
    "required": ["entity_id", "match_type", "evidence", "reason"],
}
SYSTEM_PROMPT = (
    "You match one value of a database column to one entity of a reference database. Use the "
    "tools to read the reference database; you have no other source. Match types: exact (the same "
    "concept), value_narrower (the value is narrower than the entity), value_broader (the value "
    "is broader), related, none. Answer with the entity_id of the best entity, or null with "
    "match_type none when no entity fits. Quote the names or attributes that support the answer."
)
FINAL_PROMPT = "Give your final answer now."

# One best name per entity: trusted first, then the oldest.
NAMES_SQL = (
    "SELECT DISTINCT ON (entity_id) entity_id, name FROM ref.entity_name "
    "WHERE entity_id = ANY(%s) AND valid_to IS NULL ORDER BY entity_id, trusted DESC, name_id"
)
ENTITY_SQL = "SELECT entity_type, status FROM ref.entity WHERE entity_id = %s"
ALL_NAMES_SQL = (
    "SELECT name, name_type, trusted FROM ref.entity_name "
    "WHERE entity_id = %s AND valid_to IS NULL ORDER BY trusted DESC, name_id LIMIT %s"
)
ATTRIBUTES_SQL = (
    "SELECT key, value FROM ref.entity_attribute WHERE entity_id = %s AND valid_to IS NULL "
    "ORDER BY key, value"
)
EXTERNAL_SQL = (
    "SELECT a.code, c.external_id, m.match_type FROM ref.entity_external_map m "
    "JOIN ref.external_concept c USING (concept_id) JOIN ref.authority a USING (authority_id) "
    "WHERE m.entity_id = %s AND m.valid_to IS NULL ORDER BY a.code, c.external_id"
)
PARENTS_SQL = (
    "SELECT object_id FROM ref.entity_relation WHERE subject_id = %s AND relation_type = 'parent' "
    "AND valid_to IS NULL ORDER BY object_id"
)
CHILDREN_SQL = (
    "SELECT subject_id FROM ref.entity_relation WHERE object_id = %s AND relation_type = 'parent' "
    "AND valid_to IS NULL ORDER BY subject_id LIMIT %s"
)
STALE_SQL = (
    "UPDATE work.run SET status = 'failed', finished_at = now(), "
    "error = 'the run ended without a result' WHERE binding_id = %s AND status = 'running'"
)
POLICY_SQL = "SELECT * FROM work.match_policy WHERE entity_type = %s"
SERVED_SQL = "SELECT served_name FROM work.model WHERE model_key = %s"
# The values of a binding that tier 1 left open for the current fingerprint (the reranked
# candidates when they exist, else the retrieved ones) and that tier 3 has not answered yet.
VALUES_SQL = (
    "SELECT o.value_id, o.norm_value, o.display_value, o.context, c.candidates "
    "FROM work.observed_value o "
    "JOIN work.value_mapping m ON m.value_id = o.value_id AND m.valid_to IS NULL "
    "JOIN LATERAL (SELECT candidates FROM work.candidate_set s WHERE s.value_id = o.value_id "
    "AND s.ref_fingerprint = %(fp)s ORDER BY stage DESC LIMIT 1) c ON true "
    "WHERE o.binding_id = %(binding)s AND m.state = ANY(%(states)s) "
    "AND NOT EXISTS (SELECT 1 FROM work.suggestion s WHERE s.value_id = o.value_id "
    "AND s.tier = 3 AND s.ref_fingerprint = %(fp)s) "
    "ORDER BY EXISTS (SELECT 1 FROM work.work_queue q WHERE q.value_id = o.value_id "
    "AND q.phase = 'tier3') DESC, o.value_id"  # queued values first (D28, P2-S08)
)
INSERT_SQL = (
    "INSERT INTO work.suggestion (value_id, run_id, tier, model_key, prompt_sha256, entity_id, "
    "match_type, evidence, ref_fingerprint, event_id) "
    "VALUES (%s, %s, 3, %s, %s, %s, %s, %s, %s, %s)"
)


# --------------------------------------------------------------------------- the tools


def _best_names(ref: psycopg.Connection[Any], ids: list[int]) -> dict[int, str]:
    return dict(ref.execute(NAMES_SQL, [ids]).fetchall())


def _entities(ref: psycopg.Connection[Any], ids: list[int]) -> list[dict[str, Any]]:
    names = _best_names(ref, ids)
    return [{"entity_id": i, "name": names.get(i)} for i in ids]


def _limit(arguments: Mapping[str, Any], default: int, cap: int) -> int:
    """The `limit` argument, between 1 and `cap`; a value that is not an integer is a ValueError."""
    value = arguments.get("limit", default)
    if type(value) is not int:
        raise ValueError("limit must be an integer")
    return max(1, min(value, cap))


def _entity_id(arguments: Mapping[str, Any]) -> int:
    value = arguments.get("entity_id")
    if type(value) is not int:
        raise ValueError("entity_id must be an integer")
    return value


def _search(ref: psycopg.Connection[Any], arguments: Mapping[str, Any]) -> list[dict[str, Any]]:
    text, entity_type = arguments.get("text"), arguments.get("entity_type")
    if not isinstance(text, str) or not isinstance(entity_type, str):
        raise ValueError("text and entity_type must be strings")
    limit = _limit(arguments, SEARCH_DEFAULT, SEARCH_CAP)
    # ponytail: lexical search only, with pg_trgm's default threshold and no rejection filter.
    # The vector search for the vector types joins with P2-S04 (the owner skipped it).
    found = tier1.retrieve(
        ref,
        None,
        binding={"binding_id": None, "entity_type": entity_type},
        norm_value=norm_value(text),
        context={},
        policy={"trgm_threshold": None},
    )[:limit]
    names = _best_names(ref, [c["entity_id"] for c in found])
    return [
        {"entity_id": c["entity_id"], "name": names.get(c["entity_id"]), "lexical": c["lexical"]}
        for c in found
    ]


def _entity(ref: psycopg.Connection[Any], arguments: Mapping[str, Any]) -> dict[str, Any] | str:
    entity_id = _entity_id(arguments)
    row = ref.execute(ENTITY_SQL, [entity_id]).fetchone()
    if row is None:
        return f"no entity {entity_id}"
    return {
        "entity_id": entity_id,
        "entity_type": row[0],
        "status": row[1],
        "names": [
            {"name": n, "name_type": t, "trusted": trusted}
            for n, t, trusted in ref.execute(ALL_NAMES_SQL, [entity_id, NAMES_CAP]).fetchall()
        ],
        "attributes": [
            {"key": k, "value": v} for k, v in ref.execute(ATTRIBUTES_SQL, [entity_id]).fetchall()
        ],
        "external_ids": [
            {"authority": a, "external_id": e, "match_type": m}
            for a, e, m in ref.execute(EXTERNAL_SQL, [entity_id]).fetchall()
        ],
    }


def call_tool(
    ref: psycopg.Connection[Any], client: ModelClient, name: str, arguments: Any
) -> dict[str, Any]:
    """One tool call of the model: `{"result": ...}`, or `{"error": text}` for an unknown tool or
    bad arguments (the model reads the error; nothing is raised). `ref` reads stdref only.
    `client` is for the vector search of P2-S04, which does not exist yet."""
    if not isinstance(arguments, dict):
        return {"error": f"the arguments of {name} must be a JSON object"}
    try:
        if name == "search_reference":
            return {"result": _search(ref, arguments)}
        if name == "get_entity":
            found = _entity(ref, arguments)
            return {"error": found} if isinstance(found, str) else {"result": found}
        if name == "get_parents":
            ids = [r[0] for r in ref.execute(PARENTS_SQL, [_entity_id(arguments)]).fetchall()]
            return {"result": _entities(ref, ids)}
        if name == "get_children":
            limit = _limit(arguments, CHILDREN_CAP, CHILDREN_CAP)
            rows = ref.execute(CHILDREN_SQL, [_entity_id(arguments), limit]).fetchall()
            return {"result": _entities(ref, [r[0] for r in rows])}
    except ValueError as exc:
        return {"error": f"bad arguments for {name}: {exc}"}
    known = ", ".join(t["function"]["name"] for t in TOOLS)
    return {"error": f"unknown tool {name!r}. The tools are: {known}"}


def _result_ids(result: dict[str, Any]) -> list[int]:
    """The entity IDs a result holds (the transcript keeps IDs, not text)."""
    body = result.get("result")
    if isinstance(body, list):
        return [item["entity_id"] for item in body]
    return [body["entity_id"]] if isinstance(body, dict) else []


# --------------------------------------------------------------------------- one value


MAX_DEPTH = 64  # JSON nesting we accept from the model; the decoder and `_clean` recurse
UNSTORABLE = re.compile(
    "[\x00\ud800-\udfff]"
)  # NUL and lone surrogates: text and jsonb refuse them


def _depth_ok(text: str) -> None:
    """A `ValueError` when `text` nests brackets deeper than MAX_DEPTH (one pass, no recursion)."""
    depth, quoted, escaped = 0, False, False
    for ch in text:
        if quoted:
            quoted, escaped = not (ch == '"' and not escaped), ch == "\\" and not escaped
        elif ch == '"':
            quoted = True
        elif ch in "[{":
            depth += 1
            if depth > MAX_DEPTH:
                raise ValueError(f"nested deeper than {MAX_DEPTH}")
        elif ch in "]}":
            depth -= 1


def _finite(text: str) -> float:
    number = float(text)
    if not math.isfinite(number):
        raise ValueError(f"{text} is not a finite number")
    return number


def _loads(text: Any) -> Any:
    """The one strict reader of model JSON: no `NaN`, `Infinity` or float that overflows to inf
    (jsonb cannot store them), no nesting beyond MAX_DEPTH. Anything else is a `ValueError`."""

    def refuse(constant: str) -> Any:
        raise ValueError(f"{constant} is not JSON")

    if isinstance(text, str):
        _depth_ok(text)
    try:
        return json.loads(text, parse_constant=refuse, parse_float=_finite)
    except RecursionError as exc:  # a safety net; the depth check comes first
        raise ValueError("nested too deep") from exc


def _clean(value: Any) -> Any:
    """`value` with every NUL character and lone surrogate replaced: Postgres text and jsonb and
    the UTF-8 request body cannot hold them, and model output (a tool name, a search text, an
    argument, a reason) must fail at most its own value."""
    if isinstance(value, str):
        return UNSTORABLE.sub("\ufffd", value)
    if isinstance(value, dict):
        return {_clean(k): _clean(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_clean(v) for v in value]
    return value


def _tool_calls(reply: Mapping[str, Any]) -> list[tuple[str, str, str, list[Any]]]:
    """(id, tool, raw arguments, the call) of each tool call of a reply; a `ModelError` when a
    call lacks its id or function, or its arguments are not a string."""

    def parse() -> list[tuple[str, str, str, list[Any]]]:
        found = []
        for call in reply.get("tool_calls") or []:
            raw = call["function"].get("arguments") or "{}"
            if not isinstance(raw, str):
                raise TypeError("arguments must be a string")
            call = _clean(call)  # the call is echoed to the model and its name is stored
            found.append((str(call["id"]), str(call["function"]["name"]), _clean(raw), call))
        return found

    return shaped("llm", "/chat/completions", "tool_calls[].id and .function.name", parse)


def _log(**event: Any) -> None:
    print(json.dumps(event, ensure_ascii=False), file=sys.stderr, flush=True)


def _prompt(
    binding: Mapping[str, Any], row: Mapping[str, Any], names: Mapping[int, str | None]
) -> str:
    context = "; ".join(f"{k}: {v}" for k, v in row["context"].items() if v is not None)
    lines = [f"- {i}: {names.get(i)}" for i in names]
    return (
        f"Column: {binding['table_name']}.{binding['column_name']} "
        f"(entity type: {binding['entity_type']})\nValue: {row['display_value']}\n"
        f"Context: {context}\nCandidates from the first search (entity_id: name):\n"
        + "\n".join(lines)
    )


def _chat(
    settings: Settings,
    client: ModelClient,
    phase: str,
    value_id: int,
    messages: list[Any],
    **kw: Any,
) -> dict[str, Any]:
    if settings.std_log_prompts:
        texts = [str(m.get("content") or "") for m in messages]
        _log(event="request", phase=phase, value_id=value_id, prompt="\n".join(texts))
    return client.chat(messages, **kw)


def _answer(content: Any, known: set[int]) -> tuple[int | None, str, dict[str, Any]]:
    """(entity_id, match_type, evidence fields) of the final answer. An answer that does not fit
    the schema, or names an entity no tool returned and no candidate lists, counts as `none`."""
    try:
        body = _loads(content)
        entity_id, match_type = body["entity_id"], body["match_type"]
        if match_type not in MATCH_TYPES or not (entity_id is None or type(entity_id) is int):
            raise ValueError("outside the schema")
        fields = {"evidence": list(body["evidence"]), "reason": str(body["reason"])}
    except Exception:
        return None, "none", {"invalid_answer": True, "raw": str(content)[:2000]}
    if entity_id is not None and entity_id not in known:
        return None, "none", {**fields, "invalid_entity": True, "answered_entity_id": entity_id}
    return entity_id, "none" if entity_id is None else match_type, fields


def _decide(
    settings: Settings,
    ref: psycopg.Connection[Any],
    client: ModelClient,
    binding: Mapping[str, Any],
    row: Mapping[str, Any],
    names: Mapping[int, str | None],
) -> tuple[int | None, str, dict[str, Any], str]:
    """Ask the LLM about one value: tool calls up to the cap, then one answer in the schema
    (`tool_choice` none). Returns the entity, the match type, the evidence and the prompt hash."""
    value_id = row["value_id"]
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": _prompt(binding, row, names)},
    ]
    prompt_sha = hashlib.sha256(json.dumps(messages, sort_keys=True).encode()).hexdigest()
    known, transcript, executed = set(names), [], 0
    while executed < settings.std_tier3_max_tool_calls:
        reply = _chat(settings, client, "tier3", value_id, messages, tools=TOOLS)
        calls = _tool_calls(reply)
        if not calls:
            messages.append({"role": "assistant", "content": reply.get("content") or ""})
            break
        messages.append(
            {
                "role": "assistant",
                "content": reply.get("content") or "",
                "tool_calls": [c[3] for c in calls],
            }
        )
        for call_id, tool, raw, _ in calls:
            try:
                arguments = _clean(_loads(raw))
            except ValueError:
                arguments = raw  # call_tool answers that it is not a JSON object
            if executed >= settings.std_tier3_max_tool_calls:
                result = {"error": "tool call limit reached; answer with what you have"}
            else:
                executed += 1
                _log(event="tool_call", value_id=value_id, tool=tool, arguments=arguments)
                result = call_tool(ref, client, tool, arguments)
                known.update(_result_ids(result))
                transcript.append(
                    {"tool": tool, "arguments": arguments, "result": _transcript_result(result)}
                )
            messages.append(
                {"role": "tool", "tool_call_id": call_id, "content": json.dumps(result)}
            )
    messages.append({"role": "user", "content": FINAL_PROMPT})
    final = _chat(
        settings, client, "tier3", value_id, messages,
        schema=ANSWER_SCHEMA, tools=TOOLS, tool_choice="none",
    )  # fmt: skip
    entity_id, match_type, fields = _answer(final.get("content"), known)
    return entity_id, match_type, _clean({"transcript": transcript, **fields}), prompt_sha


def _transcript_result(result: dict[str, Any]) -> Any:
    """Calls and results as IDs: the entity IDs of a result, or its error text."""
    return result["error"] if "error" in result else _result_ids(result)


# --------------------------------------------------------------------------- the phase


def _invalid(exc: Exception) -> dict[str, Any]:
    """The evidence of a value whose decision failed: the same mark as a bad answer."""
    return {"invalid_answer": True, "error": _clean(f"{type(exc).__name__}: {exc}")[:500]}


def _store(
    work: psycopg.Connection[Any],
    run_id: int,
    model_key: str,
    fp: str,
    value_id: int,
    decision: tuple[int | None, str, dict[str, Any], str | None],
) -> None:
    entity_id, match_type, evidence, prompt_sha = decision
    with work.transaction():
        event = events.record(
            work, SYSTEM, "suggestion.record", "value", str(value_id),
            reason="tier 3", payload={"tier": 3, "model": model_key},
        )  # fmt: skip
        work.execute(
            INSERT_SQL,
            [
                value_id,
                run_id,
                model_key,
                prompt_sha,
                entity_id,
                match_type,
                Jsonb(evidence),
                fp,
                event,
            ],
        )


def check_models(
    settings: Settings, work: psycopg.Connection[Any], policy: Mapping[str, Any]
) -> str:
    """The tier-3 model key, after the family rule (D26) and the check that the LLM endpoint
    serves that model."""
    tier2, tier3 = policy["tier2_model"], policy["tier3_model"]
    if tier3 is None:
        raise TierError(
            f"the policy of '{policy['entity_type']}' names no tier-3 model. Fix: register an LLM "
            "with `std model register` and approve a benchmark with `std policy approve`"
        )
    keys = [m for m in (tier2, tier3) if m is not None]
    families = dict(work.execute(MODELS_SQL, [keys]).fetchall())
    # owner decision #294 (2026-12-03): registry gate disabled; keep as comment, do not
    # delete — models usable straight from .env
    # if missing := [m for m in keys if m not in families]:
    #     raise TierError(
    #         f"the policy names models that are not registered: {', '.join(missing)}. "
    #         "Fix: register them with `std model register`"
    #     )
    if (
        tier2 is not None
        and tier2 in families
        and tier3 in families
        and same_family(families[tier2], families[tier3])
    ):
        raise TierError(
            f"{FAMILY_RULE}. Fix: register a model of another family and approve it in the policy"
        )
    # owner decision #294 (2026-12-03): registry gate disabled; keep as comment, do not
    # delete — models usable straight from .env (the served name comes from settings/policy)
    # served = work.execute(SERVED_SQL, [tier3]).fetchone()
    # if served is None or served[0] != settings.std_llm_model:
    #     raise TierError(
    #         f"the policy names {tier3} but STD_LLM_MODEL is '{settings.std_llm_model}'. "
    #         "Fix: set STD_LLM_MODEL in .env to the served name of the tier-3 model"
    #     )
    return str(tier3)


def run(settings: Settings, binding_id: int) -> tuple[int, str]:
    """Tier 3 on a confirmed binding; returns the values answered and the summary line. Values whose
    tier 1 candidates are stored for the current fingerprint and that are not final get one
    suggestion; the mapping of a value is never changed."""
    with (
        psycopg.connect(settings.std_work_url.get_secret_value(), autocommit=True) as work,
        psycopg.connect(settings.std_ref_url.get_secret_value(), autocommit=True) as ref,
    ):
        binding = confirm.get_binding(work, binding_id)
        with work.cursor(row_factory=dict_row) as cur:
            policy = cur.execute(POLICY_SQL, [binding["entity_type"]]).fetchone()
        if policy is None:
            raise TierError(
                f"no match policy for type '{binding['entity_type']}'. Fix: run `std db migrate`"
            )
        model_key = check_models(settings, work, policy)
        if policy["k"] is None:
            raise TierError(
                f"the policy of '{policy['entity_type']}' has no k. Fix: approve a benchmark "
                "recommendation with `std policy approve`"
            )
        if 2 in policy["enabled_tiers"] and policy["calibration"] is not None:
            # ponytail: the tier-2 band needs tier 2's calibrated probability; tier 2 is not built.
            raise TierError(
                "the tier 3 band over a calibrated tier 2 is not built yet. Fix: approve a policy "
                "without calibration, or wait for tier 2"
            )
        if work.execute(pipeline.LOCK_SQL, [binding_id]).fetchone() != (True,):
            raise TierError(
                f"run already active for binding {binding_id}. Fix: wait for it to finish, "
                "then run again"
            )
        # The lock is ours, so a 'running' row of this binding belongs to a run that died.
        work.execute(STALE_SQL, [binding_id])
        ref.execute("SET default_transaction_read_only = on")  # the tools never write (#60)
        fp = pipeline.fingerprint(ref, work, policy["version"])
        with work.cursor(row_factory=dict_row) as cur:
            rows = cur.execute(
                VALUES_SQL, {"fp": fp, "binding": binding_id, "states": list(pipeline.NON_FINAL)}
            ).fetchall()
        ((run_id,),) = work.execute(pipeline.INSERT_RUN_SQL, [binding_id, [3], fp]).fetchall()
        client = ModelClient(settings)
        retrying = retrying_for(settings, work, "llm", binding_id)
        done, queued = 0, ""
        try:
            for n, row in enumerate(rows):
                top = [c["entity_id"] for c in row["candidates"][: policy["k"]]]
                best = _best_names(ref, top)
                names = {i: best.get(i) for i in top}
                try:
                    decision: tuple[int | None, str, dict[str, Any], str | None]
                    decision = retrying(_decide, settings, ref, client, binding, row, names)
                except GpuUnavailable as exc:  # D28: queue this value and the rest, still succeed
                    queued = queue(
                        settings, work, "llm", binding_id, [r["value_id"] for r in rows[n:]], exc
                    )
                    break
                except (ModelError, psycopg.OperationalError):
                    raise  # the model or a database is down: the run fails (X01)
                except Exception as exc:  # one value's failure is that value's
                    decision = (None, "none", _invalid(exc), None)
                try:
                    _store(work, run_id, model_key, fp, row["value_id"], decision)
                except psycopg.DataError as exc:  # the stored value, not the run, is the problem
                    _store(
                        work,
                        run_id,
                        model_key,
                        fp,
                        row["value_id"],
                        (*decision[:2], _invalid(exc), decision[3]),
                    )
                done += 1
        except BaseException as exc:  # the run row never stays 'running'
            work.execute(
                pipeline.FINISH_SQL,
                [
                    "failed",
                    Jsonb({}),
                    Jsonb({"tier3": done}),
                    f"{type(exc).__name__}: {exc}",
                    run_id,
                ],
            )
            raise
        work.execute(
            pipeline.FINISH_SQL,
            ["done", Jsonb({"suggestions": done}), Jsonb({"tier3": done}), None, run_id],
        )
    line = f"binding {binding_id}: {done} tier-3 suggestions" + (f"; {queued}" if queued else "")
    return done, line
