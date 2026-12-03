"""`std review push|pull` (30-phase-2.md P2-S07; D29, #8, #15, #70, #114, #120, #129).

Push: the values of a type that need a human (`needs_review`, `ambiguous`, `unresolved`, not yet
decided by a human, no open item) go to the Argilla dataset `std_review_<type>` with the tier-1
candidates, the tier-2 and tier-3 opinions, pre-filled suggestions and a priority. The suggestions
of `std refdata suggest` go to `std_relation_suggest` and `std_merge_suggest`.

Pull: each submitted response becomes exactly one `review.*` event with the reviewer as human
actor (D29), the mapping change and, where the plan says so, `alias.add`, `entity.propose`,
`entity.approve`, `relation.add` or `candidate.reject` events. The AI tiers only suggest: the only
code that writes `resolved` after tier 0 is `_apply` here, from a human response. Every `stdref`
change is an outbox event (`review/handlers.py`, applied by `std events apply`).
"""

from __future__ import annotations

import json
import re
import unicodedata
from collections import defaultdict
from typing import Any, NamedTuple

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from standard import events
from standard.audit.sample import _argilla  # one way to reach Argilla (F5)
from standard.config import Settings
from standard.db import lockwait
from standard.match import pipeline, tier1, tier3
from standard.writeback.propagate import propagate

MAX_CANDIDATES = 20  # the choices c1 ... c20 of the dataset
GLOBAL_BLOCKED = "global blocked: name not unique"  # #120
PUSHER = events.Actor("std review push", "system")
VOCABULARY = ("seniority", "job_function")  # #114
PENDING_STATES = ("needs_review", "ambiguous", "unresolved")
REJECT = re.compile(r"reject:(c\d+)")


class QueueError(Exception):
    """A review command that cannot go on. The message says how to fix it (J11)."""


POLICY_SQL = "SELECT * FROM work.match_policy WHERE entity_type = %s"
# A value is pushed again only after a run decided it again (a human mapping has method `review`;
# a run replaces it when the reference data changed, so `none` is not asked twice).
PENDING_SQL = (
    "SELECT o.value_id, o.binding_id, o.norm_value, o.display_value, o.context, "
    "m.candidates AS tier0_candidates, m.ref_fingerprint FROM work.observed_value o "
    "JOIN work.source_binding b ON b.binding_id = o.binding_id "
    "JOIN work.value_mapping m ON m.value_id = o.value_id AND m.valid_to IS NULL "
    "WHERE b.entity_type = %s AND m.state = ANY(%s) AND m.method <> 'review' "
    "AND NOT EXISTS (SELECT 1 FROM work.review_item r WHERE r.value_id = o.value_id "
    "AND r.dataset = %s AND r.status = 'open') ORDER BY o.value_id"
)
SUGGESTIONS_SQL = (
    "SELECT value_id, tier, model_key, entity_id, match_type, probability, rank, ref_fingerprint "
    "FROM work.suggestion WHERE value_id = ANY(%s) ORDER BY suggestion_id"
)
VOCABULARY_SQL = (
    "SELECT DISTINCT ON (e.entity_id) n.name FROM ref.entity e "
    "JOIN ref.entity_name n ON n.entity_id = e.entity_id AND n.valid_to IS NULL "
    "WHERE e.entity_type = %s AND e.status = 'active' "
    "ORDER BY e.entity_id, n.trusted DESC, n.name_id"
)
VOCABULARY_ID_SQL = (
    "SELECT DISTINCT e.entity_id FROM ref.entity e JOIN ref.entity_name n "
    "ON n.entity_id = e.entity_id AND n.valid_to IS NULL "
    "WHERE e.entity_type = %s AND e.status = 'active' AND n.name = %s"
)
INSERT_ITEM_SQL = (
    "INSERT INTO work.review_item (value_id, dataset, record_id, pushed_event, candidates) "
    "VALUES (%s, %s, %s, %s, %s)"
)
OPEN_ITEMS_SQL = (
    "SELECT i.value_id, i.record_id, i.candidates, o.binding_id, o.norm_value, o.display_value, "
    "o.context_hash FROM work.review_item i JOIN work.observed_value o USING (value_id) "
    "WHERE i.dataset = %s AND i.status = 'open'"
)
DONE_ITEM_SQL = (
    "UPDATE work.review_item SET status = 'done', response_event = %s "
    "WHERE dataset = %s AND record_id = %s"
)
CLOSE_MAPPING_SQL = (
    "UPDATE work.value_mapping SET valid_to = now() WHERE value_id = %s AND valid_to IS NULL"
)
INSERT_MAPPING_SQL = (
    "INSERT INTO work.value_mapping (value_id, state, entity_id, match_type, method, candidates, "
    "reason, ref_fingerprint, event_id) VALUES (%s, %s, %s, %s, 'review', %s, %s, %s, %s)"
)
INSERT_REJECTION_SQL = (
    "INSERT INTO work.candidate_rejection (norm_value, entity_type, scope_binding_id, "
    "scope_context_hash, entity_id, entity_version, event_id) VALUES (%s, %s, %s, %s, %s, %s, %s)"
)
# The survivor of an entity (merged entities redirect) with its type, status and version.
LIVE_SQL = (
    "SELECT entity_id, entity_type, status, version FROM ref.entity "
    "WHERE entity_id = public_api.resolve(%s)"
)
# #120: another entity has this trusted name now (a merged entity counts as its survivor).
NAME_TAKEN_SQL = (
    "SELECT 1 FROM ref.entity_name WHERE entity_type = %s AND norm_name = %s AND valid_to IS NULL "
    "AND trusted AND public_api.resolve(entity_id) <> %s LIMIT 1"
)
# F3, F11: another entity has this name as a global alias (`alias.add`) or as the name of a new
# entity (`entity.propose`) in an event the outbox has not applied yet (`NAME_TAKEN_SQL` only sees
# `stdref`).
ALIAS_PENDING_SQL = (
    "SELECT 1 FROM work.decision_event e JOIN work.outbox_state o USING (event_id) "
    "WHERE (e.action = 'entity.propose' OR (e.action = 'alias.add' "
    "AND jsonb_typeof(e.payload->'scope_binding_id') = 'null')) "
    "AND o.applied_at IS NULL AND e.payload->>'entity_type' = %s "
    "AND e.payload->>'norm_name' = %s AND (e.payload->>'entity_id')::bigint <> %s LIMIT 1"
)
# F1: one pull per dataset at a time, a session lock held until the connection closes.
PULL_LOCK_SQL = "SELECT pg_advisory_lock(hashtext(%s))"
VERSION_SQL = "SELECT version FROM work.match_policy WHERE entity_type = %s"


class Suggestions(NamedTuple):
    """The SQL of one suggestion dataset. Both tables hold the status and the record of the push."""

    subject_kind: str  # of the review event
    unpushed: str  # suggestion_id, entity, entity, text of the reason
    open: str  # suggestion_id, record_id, entity, entity, reason, relation type
    mark_pushed: str
    mark_done: str


SUGGESTIONS = {
    "relation_suggest": Suggestions(
        "relation_suggestion",
        "SELECT suggestion_id, subject_id, object_id, relation_type || ': ' || reason "
        "FROM work.relation_suggestion WHERE status = 'open' AND record_id IS NULL ORDER BY 1",
        "SELECT suggestion_id, record_id, subject_id, object_id, reason, relation_type "
        "FROM work.relation_suggestion WHERE status = 'open' AND record_id IS NOT NULL",
        "UPDATE work.relation_suggestion SET record_id = %s, pushed_event = %s "
        "WHERE suggestion_id = %s",
        "UPDATE work.relation_suggestion SET status = %s WHERE suggestion_id = %s",
    ),
    "merge_suggest": Suggestions(
        "merge_suggestion",
        "SELECT suggestion_id, entity_a, entity_b, reason FROM work.merge_suggestion "
        "WHERE status = 'open' AND record_id IS NULL ORDER BY 1",
        "SELECT suggestion_id, record_id, entity_a, entity_b, reason, NULL::text "
        "FROM work.merge_suggestion WHERE status = 'open' AND record_id IS NOT NULL",
        "UPDATE work.merge_suggestion SET record_id = %s, pushed_event = %s "
        "WHERE suggestion_id = %s",
        "UPDATE work.merge_suggestion SET status = %s WHERE suggestion_id = %s",
    ),
}


def _best_names(ref: psycopg.Connection[Any], ids: list[int]) -> dict[int, str]:
    return dict(ref.execute(tier3.NAMES_SQL, [ids]).fetchall())


def _line(names: dict[int, str], entity_id: int) -> str:
    return f"{_one_line(names.get(entity_id, '?'))} (id {entity_id})"  # F10: one line per label


# --------------------------------------------------------------------------- push


def _triage(
    rows: list[dict[str, Any]], shown: list[int]
) -> tuple[int, float, str | None, dict[str, str]]:
    """The priority, the sort probability, the model key and the pre-filled answers of one value
    (matching-architecture.md §4, risk 6). `rows` are its suggestions of the current fingerprint.
    Priority 1: tier 2 and tier 3 agree on entity and match type (sorted by the probability of
    tier 2, descending); 2: one opinion, or two that differ; 3: none. The pre-fill comes from
    tier 3, else tier 2 (its most probable row), else tier 1 rank 1."""
    t2 = max(
        (r for r in rows if r["tier"] == 2), key=lambda r: r["probability"] or -1, default=None
    )
    t3 = next((r for r in reversed(rows) if r["tier"] == 3), None)
    t1 = min((r for r in rows if r["tier"] == 1), key=lambda r: r["rank"] or 0, default=None)
    agree = t2 and t3 and (t2["entity_id"], t2["match_type"]) == (t3["entity_id"], t3["match_type"])
    priority = 1 if agree else 2 if t2 or t3 else 3
    best = t3 or t2 or t1
    if best is None:
        return priority, 0.0, None, {}
    answers: dict[str, str] = {}
    if best["entity_id"] is None:
        answers["choice"] = "none"
    elif best["entity_id"] in shown:
        answers["choice"] = f"c{shown.index(best['entity_id']) + 1}"
    else:
        answers["choice"] = "other_entity"
        answers["other_entity_id"] = str(best["entity_id"])
    if best["match_type"] is not None:
        answers["match_type"] = best["match_type"]
    probability = float(t2["probability"] or 0) if agree and t2 else 0.0
    return priority, probability, best["model_key"], answers


def _opinions(rows: list[dict[str, Any]], names: dict[int, str]) -> str:
    lines = [
        f"tier {r['tier']} {r['model_key']}: "
        f"{'none' if r['entity_id'] is None else _line(names, r['entity_id'])} "
        f"({r['match_type']}, p={r['probability']})"
        for r in sorted(rows, key=lambda r: (r["tier"], -(r["probability"] or 0)))
        if r["tier"] in (2, 3)
    ]
    return "\n".join(lines) or "none"


def _vocabulary(ref: psycopg.Connection[Any]) -> dict[str, list[str]]:
    out = {t: sorted(r[0] for r in ref.execute(VOCABULARY_SQL, [t]).fetchall()) for t in VOCABULARY}
    empty = [t for t, names in out.items() if not names]
    if empty:
        raise QueueError(
            f"no active {' or '.join(empty)} entities, which the job-title questions need. "
            "Fix: run `std vocab approve` and `std vocab load` for the approved vocabulary, then "
            "`std events apply`"
        )
    return out


def push(settings: Settings, kind: str) -> str:
    """Push what needs a human of `kind`: an entity type, `relation_suggest` or `merge_suggest`."""
    with (
        psycopg.connect(settings.std_work_url.get_secret_value()) as work,
        psycopg.connect(settings.std_ref_url.get_secret_value(), autocommit=True) as ref,
    ):
        if kind in SUGGESTIONS:
            return _push_suggestions(settings, work, ref, kind)
        return _push_values(settings, work, ref, kind)


def _push_values(
    settings: Settings,
    work: psycopg.Connection[Any],
    ref: psycopg.Connection[Any],
    entity_type: str,
) -> str:
    dataset = f"std_review_{entity_type}"
    with work.cursor(row_factory=dict_row) as cur:
        policy = cur.execute(POLICY_SQL, [entity_type]).fetchone()
        if policy is None:
            raise QueueError(
                f"no match policy for type {entity_type!r}. Fix: check --type, run `std db migrate`"
            )
        # ponytail: every pending value goes in one push; add a --limit if a queue grows past a
        # few thousand values.
        rows = cur.execute(PENDING_SQL, [entity_type, list(PENDING_STATES), dataset]).fetchall()
        if not rows:
            return f"nothing to push for {entity_type}"
        by_value: dict[int, list[dict[str, Any]]] = defaultdict(list)
        for s in cur.execute(SUGGESTIONS_SQL, [[r["value_id"] for r in rows]]).fetchall():
            by_value[s["value_id"]].append(s)
    k = min(policy["k"] or MAX_CANDIDATES, MAX_CANDIDATES)
    job = entity_type == "job_title"
    plans = []
    for row in rows:
        sug = [
            s for s in by_value[row["value_id"]] if s["ref_fingerprint"] == row["ref_fingerprint"]
        ]
        tier1_ids = [
            s["entity_id"] for s in sorted(sug, key=lambda s: s["rank"] or 0) if s["tier"] == 1
        ]
        tier0_ids = [c["entity_id"] for c in row["tier0_candidates"] or []]
        shown = list(dict.fromkeys(tier1_ids or tier0_ids))[:k]
        occupations: list[int] = []
        if job:  # #114: the tier-1 search of the value as an occupation
            found = tier1.retrieve(
                ref,
                work,
                binding={"binding_id": row["binding_id"], "entity_type": "occupation"},
                norm_value=row["norm_value"],
                context=row["context"],
                policy={"trgm_threshold": policy["trgm_threshold"]},
            )
            occupations = [c["entity_id"] for c in found][:MAX_CANDIDATES]
        plans.append((row, sug, shown, occupations, _triage(sug, shown)))
    ids = {
        i
        for row, sug, shown, occ, _ in plans
        for i in (*shown, *occ, *(s["entity_id"] for s in sug if s["entity_id"] is not None))
    }
    names = _best_names(ref, sorted(ids))
    vocabulary = _vocabulary(ref) if job else None
    plans.sort(key=lambda p: (p[4][0], -p[4][1], p[0]["value_id"]))
    event = events.record(
        work,
        PUSHER,
        "queue.push",
        "review",
        dataset,
        payload={"values": len(plans)},
    )
    records = []
    labels: dict[int, dict[str, int]] = {}
    for row, sug, shown, occ, (priority, _, agent, answers) in plans:
        rec: dict[str, Any] = {
            "value_id": row["value_id"],
            "batch": event,
            "value": row["display_value"],
            "context": json.dumps(row["context"], sort_keys=True, ensure_ascii=False),
            "candidates": [_line(names, e) for e in shown],
            "ai_opinions": _opinions(sug, names),
            "priority": priority,
        }
        if agent:
            rec["suggestions"], rec["agent"] = answers, agent
        if job:
            rec["occupations"] = [_line(names, e) for e in occ]
        records.append(rec)
        labels[row["value_id"]] = {
            **{f"c{i}": e for i, e in enumerate(shown, 1)},
            **{f"o{i}": e for i, e in enumerate(occ, 1)},
        }
    # ponytail: pushed before the commit, so a failed push leaves no item; a failed commit after a
    # good push leaves records in Argilla that `pull` ignores. Upgrade: a push status column.
    argilla = _argilla(settings)
    argilla.push_review(entity_type, records, vocabulary=vocabulary)
    record_ids = argilla.record_ids(dataset, event)
    for value_id, label in labels.items():
        work.execute(
            INSERT_ITEM_SQL, [value_id, dataset, record_ids[str(value_id)], event, Jsonb(label)]
        )
    work.commit()
    return f"pushed {len(plans)} values of {entity_type} to {dataset}"


def _push_suggestions(
    settings: Settings,
    work: psycopg.Connection[Any],
    ref: psycopg.Connection[Any],
    kind: str,
) -> str:
    sql_of = SUGGESTIONS[kind]
    rows = work.execute(sql_of.unpushed).fetchall()
    if not rows:
        return f"nothing to push for {kind}"
    names = _best_names(ref, sorted({e for r in rows for e in r[1:3]}))
    event = events.record(
        work, PUSHER, "queue.push", "review", f"std_{kind}", payload={"suggestions": len(rows)}
    )
    argilla = _argilla(settings)
    # ponytail: as in `_push_values`, the push comes before the commit.
    argilla.push_suggestions(
        kind,
        [
            {
                "value_id": sid,  # here the suggestion ID
                "batch": event,
                "first": _line(names, a),
                "second": _line(names, b),
                "reason": reason,
            }
            for sid, a, b, reason in rows
        ],
    )
    record_ids = argilla.record_ids(f"std_{kind}", event)
    for sid, *_ in rows:
        work.execute(sql_of.mark_pushed, [record_ids[str(sid)], event, sid])
    work.commit()
    return f"pushed {len(rows)} suggestions to std_{kind}"


# --------------------------------------------------------------------------- pull


def pull(settings: Settings, kind: str) -> str:
    """Turn the submitted responses of `kind` (an entity type, `relation_suggest` or
    `merge_suggest`) into events. A response that cannot be applied is reported and its item stays
    open; the others are committed."""
    suggestion = kind in SUGGESTIONS
    dataset = f"std_{kind}" if suggestion else f"std_review_{kind}"
    pull_key = f"std.review.pull:{dataset}"
    with (
        psycopg.connect(settings.std_work_url.get_secret_value()) as work,
        psycopg.connect(settings.std_ref_url.get_secret_value(), autocommit=True) as ref,
    ):
        # a second pull waits the shared wait (#285-9), then finds the items of the first one done
        lockwait.acquire(
            work,
            PULL_LOCK_SQL,
            [pull_key],
            name=pull_key,
            holder=lockwait.key_holder(pull_key),
            url=settings.std_work_url.get_secret_value(),
            wait_s=settings.std_lock_wait_s,
        )  # F1: one pull per dataset at a time, a session lock held until the connection closes
        items = _open_suggestions(work, kind) if suggestion else _open_items(work, dataset)
        if not items:
            return f"nothing open for {kind}"
        try:
            answers = _argilla(settings).pull(dataset)
        except LookupError as exc:
            raise QueueError(f"{exc}. Fix: run `std review push --type {kind}`") from exc
        fingerprint = ""
        if not suggestion:
            version = work.execute(VERSION_SQL, [kind]).fetchone()
            if version is None:
                raise QueueError(f"no match policy for type {kind!r}. Fix: check --type")
            fingerprint = pipeline.fingerprint(ref, work, version[0])
        done, notes, failed = 0, [], []
        changed: dict[int, int] = {}  # binding -> its latest review event, for `propagate`
        # ponytail: the first submitted response of a record counts; a later change or a second
        # reviewer is ignored. Upgrade: a `review.edit` per later response.
        # F11: a new entity holds its name globally, so its answers go first and a global alias
        # of the same name in this pull is then blocked; the first answer of a record decides.
        first = {a["record_id"]: a for a in sorted(answers, key=_inserted, reverse=True)}
        for a in sorted(
            first.values(), key=lambda a: (a["values"].get("choice") != "new_entity", _inserted(a))
        ):
            item = items.pop(a["record_id"], None)
            if item is None:
                continue
            what = (
                f"suggestion {item['suggestion_id']}" if suggestion else f"value {item['value_id']}"
            )
            try:
                if suggestion:
                    _apply_suggestion(work, ref, kind, item, a)
                else:
                    note, event = _apply(work, ref, kind, dataset, item, a, fingerprint)
                    changed[item["binding_id"]] = max(event, changed.get(item["binding_id"], 0))
                    if note:
                        notes.append(f"{what}: {note}")
                work.commit()
                done += 1
            except (QueueError, psycopg.Error) as exc:
                work.rollback()
                failed.append(f"{what}: {exc}")
    line = f"{kind}: {done} responses applied" + "".join(f"; {n}" for n in notes)
    if written := propagate(settings, changed)[0]:  # a failed write does not undo the answers
        line += f"\n{written}"
    if failed:  # the others are committed; the exit code is non-zero
        raise QueueError(line + "; not applied (the items stay open): " + "; ".join(failed))
    return line


def _inserted(answer: dict[str, Any]) -> Any:
    return answer["inserted_at"]


def _open_items(work: psycopg.Connection[Any], dataset: str) -> dict[str, dict[str, Any]]:
    with work.cursor(row_factory=dict_row) as cur:
        return {r["record_id"]: r for r in cur.execute(OPEN_ITEMS_SQL, [dataset]).fetchall()}


def _open_suggestions(work: psycopg.Connection[Any], kind: str) -> dict[str, dict[str, Any]]:
    keys = ("suggestion_id", "record_id", "a", "b", "reason", "relation_type")
    rows = (dict(zip(keys, r, strict=True)) for r in work.execute(SUGGESTIONS[kind].open))
    return {r["record_id"]: r for r in rows}


def _live(ref: psycopg.Connection[Any], entity_id: int, entity_type: str | None) -> tuple[int, int]:
    """The surviving entity and its version; it must be active (and of `entity_type`)."""
    row = ref.execute(LIVE_SQL, [entity_id]).fetchone()
    if row is None:
        raise QueueError(
            f"entity {entity_id} does not exist. Fix: answer with the ID of an entity in stdref"
        )
    survivor, found_type, status, version = row
    if status != "active" or entity_type not in (None, found_type):
        raise QueueError(
            f"entity {survivor} is {status} and of type {found_type}, but an active "
            f"{entity_type or 'entity'} is needed. Fix: answer with another entity"
        )
    return survivor, version


def _shown(label: dict[str, int], key: str) -> int:
    if key not in label:
        raise QueueError(
            f"{key} is not among the candidates the record showed. Fix: answer with one of "
            f"{', '.join(label) or 'none'}, or with other_entity and an ID"
        )
    return label[key]


def _vocabulary_entity(ref: psycopg.Connection[Any], entity_type: str, name: str) -> int:
    found = [r[0] for r in ref.execute(VOCABULARY_ID_SQL, [entity_type, name]).fetchall()]
    if len(found) != 1:
        raise QueueError(
            f"{len(found)} active {entity_type} entities are named {name!r}, expected 1. "
            "Fix: answer `none` and add the relation by hand, or correct the vocabulary"
        )
    return int(found[0])


def _apply(
    work: psycopg.Connection[Any],
    ref: psycopg.Connection[Any],
    entity_type: str,
    dataset: str,
    item: dict[str, Any],
    answer: dict[str, Any],
    fingerprint: str,
) -> tuple[str | None, int]:
    """One response of a value: its events, its mapping and its item. Returns a note for the
    pull output (the blocked global alias) or None, and the `review.approve` event."""
    v, label, value_id = answer["values"], item["candidates"], item["value_id"]
    actor = events.Actor(answer["username"], "human")
    answered = v.get("match_type")

    def record(action: str, kind: str, subject: str, **kw: Any) -> int:
        return events.record(work, actor, action, kind, subject, **kw)

    for key in dict.fromkeys(REJECT.findall(v.get("note") or "")):  # #13
        wrong, version = _live(ref, _shown(label, key), entity_type)
        rejected = record(
            "candidate.reject", "value", str(value_id), evidence={"candidate": key},
            payload={"entity_id": wrong},
        )  # fmt: skip
        work.execute(
            INSERT_REJECTION_SQL,
            [item["norm_value"], entity_type, item["binding_id"], item["context_hash"], wrong,
             version, rejected],
        )  # fmt: skip

    choice = v.get("choice")
    state, match, reason, note = "resolved", answered, None, None
    entity: int | None = None
    candidates: list[dict[str, Any]] | None = None
    if choice == "invalid":
        state, match, reason = "invalid", "none", "reviewer_invalid"
    elif choice == "none":
        state, match, reason = "needs_review", "none", "no_entity"
    elif choice == "ambiguous":
        # ponytail: the plan does not say how a reviewer selects candidates; all shown ones count.
        state, match, reason = "ambiguous", "none", "reviewer_ambiguous"
        candidates = [
            {"entity_id": e, "name_id": None, "reason": "shown_to_reviewer"}
            for k, e in label.items()
            if k.startswith("c")
        ]
    elif choice == "new_entity":
        match = "exact"  # the value is the name of the new entity
        entity = _new_entity(ref, record, entity_type, item, v, label)
    else:  # c<n> or other_entity
        if answered in (None, "none"):
            raise QueueError(
                f"the answer {choice} has the match type {answered!r}. Fix: answer with a match "
                "type other than none, or with the choice none"
            )
        if choice == "other_entity":
            text = (v.get("other_entity_id") or "").strip()
            if not (text.isascii() and text.isdigit()):  # "²" is a digit for isdigit
                raise QueueError(
                    f"other_entity needs an entity ID in other_entity_id, got {text!r}. "
                    "Fix: write the ID as the digits 0 to 9"
                )
            wanted = int(text)
        else:
            wanted = _shown(label, choice)
        entity, _ = _live(ref, wanted, entity_type)  # T06: a merged entity gives its survivor
        if match == "exact":
            note = _alias(work, ref, record, entity_type, item, v, entity)
    evidence = {
        "choice": choice,
        "match_type": match,
        "alias_scope": v.get("alias_scope"),
        "entity_id": entity,
        "record_id": answer["record_id"],
        "argilla": {"inserted_at": answer["inserted_at"], "updated_at": answer["updated_at"]},
    }
    if note:
        evidence["result"] = note
    event = record("review.approve", "value", str(value_id), evidence=evidence)
    work.execute(CLOSE_MAPPING_SQL, [value_id])
    work.execute(
        INSERT_MAPPING_SQL,
        [value_id, state, entity, match, Jsonb(candidates) if candidates else None, reason,
         fingerprint, event],
    )  # fmt: skip
    work.execute(DONE_ITEM_SQL, [event, dataset, item["record_id"]])
    return note, event


def _one_line(display: str) -> str:
    """A display value as a name on one line (F2): control characters that are white space become
    one space, the other control characters go; the argilla `candidates` field has one per line."""
    kept = (c for c in display if c.isspace() or unicodedata.category(c) != "Cc")
    return " ".join("".join(kept).split())


def _alias(
    work: psycopg.Connection[Any],
    ref: psycopg.Connection[Any],
    record: Any,
    entity_type: str,
    item: dict[str, Any],
    v: dict[str, Any],
    entity: int,
) -> str | None:
    """`alias.add` of the value as a trusted alias, scoped to the binding, or global when the
    reviewer chose `global` and no other entity has the name (#120). Returns the note when blocked.
    Global aliases of unapplied events count as taken (two answers of one pull, F3)."""
    scope: int | None = item["binding_id"]
    note = None
    if v.get("alias_scope") == "global":
        taken = [entity_type, item["norm_value"], entity]
        if (
            ref.execute(NAME_TAKEN_SQL, taken).fetchone()
            or work.execute(ALIAS_PENDING_SQL, taken).fetchone()
        ):
            note = GLOBAL_BLOCKED
        else:
            scope = None
    record(
        "alias.add", "entity", str(entity), reason=note,
        payload={"entity_id": entity, "entity_type": entity_type,
                 "name": _one_line(item["display_value"]), "norm_name": item["norm_value"],
                 "scope_binding_id": scope, "value_id": item["value_id"]},
    )  # fmt: skip
    return note


def _new_entity(
    ref: psycopg.Connection[Any],
    record: Any,
    entity_type: str,
    item: dict[str, Any],
    v: dict[str, Any],
    label: dict[str, int],
) -> int:
    """`entity.propose` and `entity.approve` by the same reviewer (single approver, #15). A job
    title also gets its relations to the chosen occupation, seniority and function (#114)."""
    relations: list[tuple[str, int, str | None]] = []
    if entity_type == "job_title":
        if (occupation := v.get("occupation", "none")) != "none":
            found, _ = _live(ref, _shown(label, occupation), "occupation")
            relations.append(
                (
                    "title_occupation",
                    found,
                    "exact" if v.get("match_type") == "exact" else "value_narrower",
                )
            )
        for question, relation in (
            ("seniority", "title_seniority"),
            ("job_function", "title_function"),
        ):
            if (name := v.get(question, "none")) != "none":
                relations.append((relation, _vocabulary_entity(ref, question, name), None))
    (new,) = events.allocate_entity_ids(ref, 1)
    record("entity.propose", "entity", str(new), payload={
        "entity_id": new, "entity_type": entity_type, "name": _one_line(item["display_value"]),
        "norm_name": item["norm_value"]})  # fmt: skip
    record("entity.approve", "entity", str(new), payload={"entity_id": new})
    for relation, object_id, match in relations:
        record("relation.add", "entity", str(new), payload={
            "subject_id": new, "relation_type": relation, "object_id": object_id,
            "match_type": match, "source_code": "review"})  # fmt: skip
    return new


def _apply_suggestion(
    work: psycopg.Connection[Any],
    ref: psycopg.Connection[Any],
    kind: str,
    item: dict[str, Any],
    answer: dict[str, Any],
) -> None:
    """One answer of a relation or merge suggestion. An accepted relation becomes `relation.add`;
    an accepted merge is only stored here (P3-S05 executes it, #112)."""
    decision = answer["values"].get("decision")
    if decision not in ("accept", "reject"):
        raise QueueError(f"the decision is {decision!r}. Fix: answer accept or reject")
    actor = events.Actor(answer["username"], "human")
    sql_of = SUGGESTIONS[kind]
    if decision == "accept" and kind == "relation_suggest":
        subject, _ = _live(ref, item["a"], None)
        obj, _ = _live(ref, item["b"], None)
        if subject == obj:  # `entity_relation` has CHECK subject_id <> object_id (F4)
            raise QueueError(
                f"entity {item['a']} and entity {item['b']} are both entity {subject} now, a "
                "relation needs two entities. Fix: answer reject, or merge or undo the merge "
                "and push the suggestion again"
            )
        events.record(
            work, actor, "relation.add", "entity", str(subject),
            payload={"subject_id": subject, "relation_type": item["relation_type"],
                     "object_id": obj, "match_type": None, "source_code": item["reason"]},
        )  # fmt: skip
    events.record(
        work, actor, "review.approve" if decision == "accept" else "review.reject",
        sql_of.subject_kind, str(item["suggestion_id"]),
        evidence={"decision": decision, "record_id": answer["record_id"],
                  "argilla": {"inserted_at": answer["inserted_at"],
                              "updated_at": answer["updated_at"]}},
    )  # fmt: skip
    work.execute(
        sql_of.mark_done,
        ["accepted" if decision == "accept" else "rejected", item["suggestion_id"]],
    )
