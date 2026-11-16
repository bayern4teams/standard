"""Tier-1 lexical retrieval (30-phase-2.md P2-S03; S1, D32, #13, #88, #115).

`retrieve` finds the candidate entities of one value by trigram similarity over the names of stdref.
It reads and writes nothing; `save_retrieved` stores its output in `work.candidate_set`
(`stage = 'retrieved'`). The query key is the normalized value; for an organization also `org_key`,
the same name without a legal form (ISO 20275 ELF, `ref.legal_form`). A key that is not ASCII is
searched in `ref.entity_name.translit_name` too (stdref/0009). The results are one union.

Untrusted names count: tier 1 is candidate search, not approval (#115).
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from typing import Any

import psycopg
from psycopg import sql
from psycopg.types.json import Jsonb

from standard.db.ident import pg_ident
from standard.match import tier0
from standard.norm import norm_value, translit_key

LIMIT = 50  # entities per search and in the output (the plan: up to 50)
BLOCKED_TYPES = ("organization", "location")  # search-architecture.md §0: a known country blocks
ELF_AUTHORITY = "gleif_elf"

# One search: the best name of each entity whose `{col}` is similar to the key, best entities first.
# `%%` is the pg_trgm operator, written for psycopg's placeholders. The country filter applies when
# a country is given (upper case; tier 0 compares countries in upper case too).
SEARCH_SQL = (
    "SELECT entity_id, name_id, s FROM ("
    "SELECT DISTINCT ON (n.entity_id) n.entity_id, n.name_id, similarity(n.{col}, %(q)s) AS s "
    "FROM ref.entity_name n "
    "WHERE n.entity_type = %(type)s AND n.valid_to IS NULL AND n.{col} %% %(q)s "
    "AND (n.scope_binding_id IS NULL OR n.scope_binding_id = %(binding)s) "
    "AND (%(country)s::text IS NULL OR EXISTS (SELECT 1 FROM ref.entity_attribute a "
    "WHERE a.entity_id = n.entity_id AND a.key = 'country' AND a.valid_to IS NULL "
    "AND upper(a.value) = %(country)s)) "
    "ORDER BY n.entity_id, s DESC, n.name_id) best ORDER BY s DESC, entity_id LIMIT %(limit)s"
)
THRESHOLD_SQL = "SELECT set_config('pg_trgm.similarity_threshold', %s, true)"
RESET_THRESHOLD_SQL = "RESET pg_trgm.similarity_threshold"
# The survivor of each found entity (merged entities redirect, `public_api.resolve`) with its
# version, when it is active.
RESOLVE_SQL = (
    "SELECT x.id, s.entity_id, s.version FROM unnest(%s::bigint[]) AS x(id) "
    "CROSS JOIN LATERAL (SELECT public_api.resolve(x.id) AS eid) r "
    "JOIN ref.entity s ON s.entity_id = r.eid WHERE s.status = 'active'"
)
# Every spelling of every legal form of the active ELF release: abbreviations, local and
# transliterated name. `status` is not read: a form that is no longer issued still ends names.
FORMS_SQL = (
    "SELECT u.form FROM ref.legal_form f "
    "JOIN ref.authority_release r ON r.release_id = f.release_id "
    "JOIN ref.authority a ON a.authority_id = r.authority_id "
    "CROSS JOIN LATERAL unnest(ARRAY[f.local_name, f.translit_name] || "
    "coalesce(f.abbreviations, ARRAY[]::text[])) AS u(form) "
    "WHERE a.code = %(authority)s AND r.status = 'active' "
    "AND (%(country)s::text IS NULL OR f.country = %(country)s)"
)
SAVE_SQL = (
    "INSERT INTO work.candidate_set (value_id, ref_fingerprint, stage, candidates) "
    "VALUES (%s, %s, 'retrieved', %s) "
    "ON CONFLICT (value_id, ref_fingerprint, stage) DO UPDATE SET candidates = EXCLUDED.candidates"
)


def _squash(text: str) -> tuple[str, ...]:
    """The tokens of the normalized text without punctuation, so that "Corp." and "S.A." match the
    forms "corp" and "sa"; a token of only punctuation is dropped."""
    return tuple(t for w in norm_value(text).split() if (t := re.sub(r"\W", "", w)))


def org_key(value: str, forms: Iterable[str]) -> str:
    """The normalized organization name without one legal form, as whole tokens at its end or its
    start; the longest form wins, and at equal length the one at the end. At most one form goes. A
    name with no form, or that is only a form, keeps all its tokens (the key is never empty)."""
    key = norm_value(value)
    known = {f for form in forms if (f := _squash(form))}
    tokens = key.split()
    # A punctuation-only token (the "&" of "GmbH & Co. KG") belongs to a form but never counts as
    # a word: match on the word tokens only and cut the rest at the nearest word.
    words = [(i, w) for i, t in enumerate(tokens) if (w := re.sub(r"\W", "", t))]
    squashed = [w for _, w in words]
    longest = min(max(map(len, known), default=0), len(words) - 1)  # keep one word at least
    for k in range(longest, 0, -1):  # suffix before prefix; at most one form is removed
        for rest, tail in (
            (tokens[: words[-k - 1][0] + 1], squashed[-k:]),
            (tokens[words[k][0] :], squashed[:k]),
        ):
            if tuple(tail) in known and (out := " ".join(rest).strip(" ,;")):
                return out
    return key


def legal_forms(ref: psycopg.Connection[Any], country: str | None) -> list[str]:
    """The normalized legal forms of the active ELF release for one country, or for all."""
    rows = ref.execute(
        FORMS_SQL, {"authority": ELF_AUTHORITY, "country": country.upper() if country else None}
    ).fetchall()
    return sorted({f for (form,) in rows if form and (f := norm_value(form))})


def retrieve(
    ref: psycopg.Connection[Any],
    work: psycopg.Connection[Any] | None,
    *,
    binding: Mapping[str, Any],
    norm_value: str,
    context: Mapping[str, Any],
    policy: Mapping[str, Any],
) -> list[dict[str, Any]]:
    """The lexical candidates of one value: up to 50 entities, one per surviving entity with its
    best name (`name_id`) and best similarity (`lexical`), best first. `binding` holds
    `binding_id` and `entity_type`; `policy` the key `trgm_threshold` (None: pg_trgm's 0.3). With
    `work` None no rejection is applied (the free search of the tier-3 tools)."""
    entity_type, binding_id = binding["entity_type"], binding["binding_id"]
    country = tier0._given(context, "country")
    country = country.upper() if country and entity_type in BLOCKED_TYPES else None
    keys = [norm_value]
    if entity_type == "organization":
        keys.append(org_key(norm_value, legal_forms(ref, country)))
    searches = [("norm_name", k) for k in keys] + [
        ("translit_name", t) for k in keys if (t := translit_key(k)) != k
    ]
    threshold = policy["trgm_threshold"]
    found: dict[int, tuple[float, int]] = {}  # entity -> (best similarity, its name)
    # The transaction (a savepoint inside an open one) scopes the threshold; it is reset at the end
    # because SET LOCAL lasts to the end of the outermost transaction.
    with ref.transaction():
        if threshold is not None:
            ref.execute(THRESHOLD_SQL, [str(threshold)])
        for column, key in dict.fromkeys(searches):
            query = sql.SQL(SEARCH_SQL).format(col=pg_ident(column))
            params = {
                "q": key,
                "type": entity_type,
                "binding": binding_id,
                "country": country,
                "limit": LIMIT,
            }
            for entity_id, name_id, score in ref.execute(query, params).fetchall():
                found[entity_id] = max(found.get(entity_id, (0.0, 0)), (score, name_id))
        if threshold is not None:
            ref.execute(RESET_THRESHOLD_SQL)
        survivors = ref.execute(RESOLVE_SQL, [list(found)]).fetchall()
    rejected = (
        set()
        if work is None
        else tier0._rejected(work, entity_type, norm_value, binding_id, tier0.context_hash(context))
    )
    best: dict[int, tuple[float, int]] = {}
    for found_id, survivor, version in survivors:
        if (survivor, version) not in rejected:
            best[survivor] = max(best.get(survivor, (0.0, 0)), found[found_id])
    top = sorted(best.items(), key=lambda kv: (-kv[1][0], kv[0]))[:LIMIT]
    return [{"entity_id": e, "name_id": name_id, "lexical": score} for e, (score, name_id) in top]


def save_retrieved(
    work: psycopg.Connection[Any],
    value_id: int,
    ref_fingerprint: str,
    candidates: list[dict[str, Any]],
) -> None:
    """Store the candidates of one value as `stage = 'retrieved'` (a second call replaces them).
    The caller commits."""
    work.execute(SAVE_SQL, [value_id, ref_fingerprint, Jsonb(candidates)])
