"""Tier-0 matcher (20-phase-1.md P1-S05; D11, D25, D26, #8, #9, #11-#13, #115, #120, #121).

`decide` is a pure decision over lookups: it holds no state and writes nothing. It reads the trusted
current names of stdref (`ref`) and the rejections of stdwork (`work`) and applies the plan's rules
in order, each stopping at the first that decides: blank, candidates, type rule, pause, approval.
The saved decisions of P1-S06 are handled before `decide` is called.

Method of a result that is not `resolved` or `invalid`: `tier0.none`. The state and the reason say
what happened, and `candidates` holds what was found.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal

import psycopg

from standard.bindings.heuristics import suspect_invalid
from standard.norm import is_blank, registered_domain

State = Literal["resolved", "needs_review", "ambiguous", "invalid", "unresolved"]

ORG_KEYS = ("country", "domain", "lei", "ror")
LOC_KEYS = ("country", "admin1")
NONE = "tier0.none"

# The plan's candidate query (20-phase-1.md P1-S05, step 3) with the survivor's status and version:
# the names are resolved through the redirects (`public_api.resolve`, open to `std_app` by
# stdref/0008), and only an active survivor stays.
CANDIDATES_SQL = (
    "SELECT h.eid, h.name_id, h.name_type, s.version FROM ("
    "SELECT DISTINCT public_api.resolve(n.entity_id) AS eid, n.name_id, n.name_type "
    "FROM ref.entity_name n JOIN ref.entity e ON e.entity_id = n.entity_id "
    "WHERE n.entity_type = %s AND n.norm_name = %s AND n.valid_to IS NULL AND n.trusted "
    "AND (n.scope_binding_id IS NULL OR n.scope_binding_id = %s) "
    "AND e.status IN ('active', 'merged')) h "
    "JOIN ref.entity s ON s.entity_id = h.eid WHERE s.status = 'active'"
)
# #13: a rejection of this value (same type) that is global or of this binding, for any context or
# this one. It applies while the entity still has the version it had when it was rejected.
REJECTIONS_SQL = (
    "SELECT entity_id, entity_version FROM work.candidate_rejection "
    "WHERE entity_type = %s AND norm_value = %s "
    "AND (scope_binding_id IS NULL OR scope_binding_id = %s) "
    "AND (scope_context_hash IS NULL OR scope_context_hash = %s)"
)
ATTRIBUTES_SQL = (
    "SELECT entity_id, key, value FROM ref.entity_attribute "
    "WHERE entity_id = ANY(%s) AND key = ANY(%s) AND valid_to IS NULL"
)


@dataclass(frozen=True)
class Cand:
    entity_id: int
    name_id: int | None
    reason: str


@dataclass
class Tier0Result:
    state: State
    entity_id: int | None
    method: str
    candidates: list[Cand]
    reason: str | None


@dataclass(frozen=True)
class Match:
    """What the names of one candidate entity say: its first matching name, the types of its
    matching names, and its current version."""

    name_id: int
    name_types: frozenset[str]
    version: int


def context_hash(context: Mapping[str, Any]) -> str:
    """sha256 of the canonical JSON of a context (20-phase-1.md P1-S04)."""
    text = json.dumps(context, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode()).hexdigest()


def decide(
    ref: psycopg.Connection[Any],
    work: psycopg.Connection[Any],
    *,
    binding: Mapping[str, Any],
    norm_value: str,
    display_value: str,
    context: Mapping[str, Any],
    policy: Mapping[str, Any],
) -> Tier0Result:
    """The tier-0 decision for one value. `binding` holds `binding_id` and `entity_type`; `policy`
    is the type's row of `work.match_policy`; `context` is the value's context dict."""
    if is_blank(display_value):  # no query (#121)
        return Tier0Result("invalid", None, "tier0.blank", [], "blank")
    entity_type, binding_id = binding["entity_type"], binding["binding_id"]
    found = _candidates(ref, entity_type, norm_value, binding_id)
    if found:
        rejected = _rejected(work, entity_type, norm_value, binding_id, context_hash(context))
        found = {e: m for e, m in found.items() if (e, m.version) not in rejected}
    if not found:
        result = Tier0Result("unresolved", None, NONE, [], None)
    elif entity_type == "organization":
        result = _organization(ref, found, context)
    elif entity_type == "location":
        result = _location(ref, found, context)
    else:
        result = _only(found) if len(found) == 1 else _ambiguous(found)
    if result.state == "resolved" and policy["tier0_paused"]:  # #118, #127
        return Tier0Result("needs_review", None, NONE, result.candidates, "tier0_paused")
    if result.state in ("unresolved", "ambiguous") and suspect_invalid(display_value, entity_type):
        return Tier0Result("needs_review", None, NONE, result.candidates, "suspected_invalid")
    return result


def _candidates(
    ref: psycopg.Connection[Any], entity_type: str, norm_value: str, binding_id: int
) -> dict[int, Match]:
    names: dict[int, list[tuple[int, str, int]]] = {}
    for eid, name_id, name_type, version in ref.execute(
        CANDIDATES_SQL, [entity_type, norm_value, binding_id]
    ).fetchall():
        names.setdefault(eid, []).append((name_id, name_type, version))
    return {
        eid: Match(min(n[0] for n in rows), frozenset(n[1] for n in rows), rows[0][2])
        for eid, rows in names.items()
    }


def _rejected(
    work: psycopg.Connection[Any],
    entity_type: str,
    norm_value: str,
    binding_id: int,
    ctx_hash: str,
) -> set[tuple[int, int]]:
    rows = work.execute(REJECTIONS_SQL, [entity_type, norm_value, binding_id, ctx_hash]).fetchall()
    return {(eid, version) for eid, version in rows}


def _attributes(
    ref: psycopg.Connection[Any], entity_ids: list[int], keys: tuple[str, ...]
) -> dict[int, dict[str, set[str]]]:
    out: dict[int, dict[str, set[str]]] = {}
    for eid, key, value in ref.execute(ATTRIBUTES_SQL, [entity_ids, list(keys)]).fetchall():
        out.setdefault(eid, {}).setdefault(key, set()).add(value)
    return out


def _given(context: Mapping[str, Any], key: str) -> str | None:
    """The context value of a key when it is a non-blank text (NULLs stay JSON null, P1-S04)."""
    value = context.get(key)
    return value.strip() if isinstance(value, str) and not is_blank(value) else None


def _cands(found: Mapping[int, Match]) -> list[Cand]:
    return [Cand(e, found[e].name_id, "exact_name") for e in sorted(found)]


def _approve(found: Mapping[int, Match], entity_id: int, rule: str | None) -> Tier0Result:
    """Step 7: a matched name of type `code` gives `tier0.code`, else the rule that decided, else
    `tier0.alias`."""
    method = "tier0.code" if "code" in found[entity_id].name_types else rule or "tier0.alias"
    return Tier0Result("resolved", entity_id, method, _cands({entity_id: found[entity_id]}), None)


def _only(found: Mapping[int, Match]) -> Tier0Result:
    return _approve(found, next(iter(found)), None)


def _ambiguous(found: Mapping[int, Match]) -> Tier0Result:
    return Tier0Result("ambiguous", None, NONE, _cands(found), None)


def _organization(
    ref: psycopg.Connection[Any], found: Mapping[int, Match], context: Mapping[str, Any]
) -> Tier0Result:
    """D11, #10: an approval needs the context to agree with the entity's country, domain, LEI or
    ROR ID."""
    given = {k: v for k in ORG_KEYS if (v := _given(context, k)) is not None}
    if not given:
        return Tier0Result("needs_review", None, NONE, _cands(found), "org_context_missing")
    wanted: dict[str, str] = {}
    for key, value in given.items():
        if key == "domain":
            value = registered_domain(value)
        if value:  # a domain without a public suffix agrees with nothing
            wanted[key] = value.upper() if key == "country" else value
    attrs = _attributes(ref, list(found), tuple(wanted)) if wanted else {}
    agree = {e: m for e, m in found.items() if any(_has(attrs, e, k, v) for k, v in wanted.items())}
    if len(agree) == 1:
        return _approve(agree, next(iter(agree)), "tier0.org_rule")
    if not agree:
        return Tier0Result("needs_review", None, NONE, _cands(found), "org_context_disagrees")
    return _ambiguous(agree)


def _location(
    ref: psycopg.Connection[Any], found: Mapping[int, Match], context: Mapping[str, Any]
) -> Tier0Result:
    """D11, #9: one candidate is approved; several are narrowed by country and admin1. The
    population is never used."""
    if len(found) == 1:
        return _only(found)
    wanted = {k: v.upper() for k in LOC_KEYS if (v := _given(context, k)) is not None}
    attrs = _attributes(ref, list(found), tuple(wanted)) if wanted else {}
    narrowed = (
        {e: m for e, m in found.items() if all(_has(attrs, e, k, v) for k, v in wanted.items())}
        if wanted
        else found
    )
    if len(narrowed) == 1:
        return _approve(narrowed, next(iter(narrowed)), "tier0.loc_rule")
    return _ambiguous(narrowed or found)


def _has(attrs: Mapping[int, Mapping[str, set[str]]], entity_id: int, key: str, value: str) -> bool:
    """Whether the entity has the value; country and admin1 compare in upper case."""
    have = attrs.get(entity_id, {}).get(key, set())
    return value in ({v.upper() for v in have} if key in ("country", "admin1") else have)
