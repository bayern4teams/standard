"""`std release apply --source S --version V` (40-phase-3.md P3-S04; D23, #17, X3.1): apply the safe
part of a diffed and impact-checked release, push the touching items to Argilla and read their
decisions back.

The safe part is one `release.activate` event (payload: release ID, diff counts, the touching
external IDs to skip, the entity IDs allocated for new concepts). Its stdref handler `apply_rows`
is called by `refdata/stage.py::activate_release`: it seeds the new concepts (the seed rules,
`refdata/seed.py::seed_release`), adds and closes names, moves parent links, sets entity status,
and makes the release `active` and the previous one `superseded`. It never touches `work`, so no
mapping changes here (X3.1).

A touching item waits as a record of `std_release_impact_<type>` (question `decision`). Run again,
the command reads each decision: `accept_change` is a second `release.activate` event for that item
(`items` in the payload) and each affected value gets a `review.reject` event and a `needs_review`
mapping (method `release.impact`, so `std review push` sends it to review); `keep` gives each
affected value a `review.approve` event and, for a resolved value, a scoped `alias.add` of its text
for the entity it maps to. Every mapping row written has the event of its value.

ponytail: changed rows are applied one by one (a few statements each), fine to some ten thousand
changed concepts per release. Attribute changes are applied only for an accepted item (the automatic
part leaves them: owner item); `replaced_by`, `concept_type` and flags of a changed concept, and
relations other than `parent`, are not applied (the plan lists names, parents and relations,
status). A validated release older than a loaded validated or active one is refused (F1), and one
whose affected values grew since `impact` ran is refused (F2). The staging table of the applied
release stays until the next `load` sweeps it (`refdata/stage.py::start_release`).
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any

import psycopg
from psycopg import sql

from standard import events
from standard.config import Settings
from standard.norm import norm_value, translit_key
from standard.refdata import fetch, seed, stage
from standard.refdata.seed import SEED, trust_of
from standard.release import impact
from standard.review import queue
from standard.writeback.propagate import propagate

ACTOR = events.Actor("std release apply", "system")
ACCEPT, KEEP = "accept_change", "keep"
TYPES = list(SEED)
MAX_SHOWN = 50  # values listed in one record; the rest is a count
RULE = (  # the rows an event applies: not the skipped ones, and only `items` when it names them
    "d.release_id = %(release)s AND d.change <> 'same' AND d.external_id <> ALL(%(skip)s::text[]) "
    "AND (%(items)s::text[] IS NULL OR d.external_id = ANY(%(items)s::text[]))"
)
ROWS_SQL = (
    "SELECT d.external_id, d.change, d.detail, c.concept_id, a.code, m.entity_id "
    "FROM ref.release_diff d JOIN ref.authority_release r ON r.release_id = d.release_id "
    "JOIN ref.authority a ON a.authority_id = r.authority_id "
    "JOIN ref.external_concept c ON c.authority_id = r.authority_id "
    "AND c.external_id = d.external_id "
    "LEFT JOIN ref.entity_external_map m ON m.concept_id = c.concept_id AND m.valid_to IS NULL "
    "AND m.match_type = 'exact' WHERE {rule} ORDER BY d.external_id"
)
COUNTS_SQL = "SELECT d.change, count(*) FROM ref.release_diff d WHERE {rule} GROUP BY d.change"
ADDED_SQL = (  # the new concepts of the rows that no entity covers yet, of a type the seed knows
    "SELECT c.concept_id FROM ref.release_diff d JOIN ref.authority_release r "
    "ON r.release_id = d.release_id JOIN ref.external_concept c "
    "ON c.authority_id = r.authority_id AND c.external_id = d.external_id "
    "JOIN ref.external_concept_version v ON v.concept_id = c.concept_id "
    "AND v.release_id = d.release_id "
    "WHERE {rule} AND d.change = 'added' AND c.concept_type = ANY(%(types)s) "
    "AND NOT EXISTS (SELECT 1 FROM ref.entity_external_map m WHERE m.concept_id = c.concept_id "
    "AND m.valid_to IS NULL AND m.match_type = 'exact') ORDER BY c.concept_id"
)
TARGET_SQL = (
    "SELECT m.entity_id FROM ref.external_concept c JOIN ref.authority a "
    "ON a.authority_id = c.authority_id JOIN ref.entity_external_map m "
    "ON m.concept_id = c.concept_id AND m.valid_to IS NULL AND m.match_type = 'exact' "
    "WHERE a.code = %s AND c.external_id = %s"
)
NAME_SQL = (  # D22: a name is stored once per entity
    "INSERT INTO ref.entity_name (entity_id, entity_type, name, norm_name, lang, name_type, "
    "source_kind, trusted, source_concept_id, source_release_id, event_id, translit_name) "
    "SELECT e.entity_id, e.entity_type, %(name)s, %(norm)s, %(lang)s, %(name_type)s, %(kind)s, "
    "%(trusted)s, %(concept)s, %(release)s, %(event)s, %(translit)s FROM ref.entity e "
    "WHERE e.entity_id = %(entity)s AND NOT EXISTS (SELECT 1 FROM ref.entity_name n "
    "WHERE n.entity_id = e.entity_id AND n.norm_name = %(norm)s "
    "AND n.lang IS NOT DISTINCT FROM %(lang)s AND n.source_kind = %(kind)s AND n.valid_to IS NULL)"
)
CLOSE_NAME_SQL = (
    "UPDATE ref.entity_name SET valid_to = now() WHERE entity_id = %s AND norm_name = %s "
    "AND source_kind = %s AND lang IS NOT DISTINCT FROM %s AND valid_to IS NULL "
    "AND scope_binding_id IS NULL AND valid_from < now()"
)
CLOSE_PARENT_SQL = (
    "UPDATE ref.entity_relation SET valid_to = now() WHERE subject_id = %s "
    "AND relation_type = 'parent' AND object_id = %s AND valid_to IS NULL AND valid_from < now()"
)
PARENT_SQL = (
    "INSERT INTO ref.entity_relation (subject_id, relation_type, object_id, source_release_id, "
    "event_id) SELECT %(s)s, 'parent', %(o)s, %(release)s, %(event)s WHERE %(s)s <> %(o)s "
    "AND NOT EXISTS (SELECT 1 FROM ref.entity_relation r WHERE r.subject_id = %(s)s "
    "AND r.object_id = %(o)s AND r.relation_type = 'parent' AND r.valid_to IS NULL)"
)
STATUS_SQL = (
    "UPDATE ref.entity SET status = %s WHERE entity_id = %s AND status IN ('active', 'deprecated')"
)
STATUS_OF_SQL = "SELECT status::text, authority_id FROM ref.authority_release WHERE release_id = %s"
SUPERSEDE_SQL = (
    "UPDATE ref.authority_release SET status = 'superseded' WHERE authority_id = %s "
    "AND status = 'active' AND release_id <> %s"
)
IMPACT_RAN_SQL = (
    "SELECT 1 FROM work.decision_event WHERE action = 'release.impact' "
    "AND subject_kind = 'release' AND subject_id = %s LIMIT 1"
)
ITEMS_SQL = (
    "SELECT external_id, status, affected_value_ids FROM work.release_impact_item "
    "WHERE release_id = %s ORDER BY external_id"
)
TYPE_SQL = (
    "SELECT c.external_id, c.concept_type FROM ref.external_concept c "
    "JOIN ref.authority_release r ON r.authority_id = c.authority_id "
    "WHERE r.release_id = %s AND c.external_id = ANY(%s)"
)
CHANGE_SQL = (
    "SELECT d.external_id, d.change, d.detail, v.content -> 'names' FROM ref.release_diff d "
    "JOIN ref.authority_release r ON r.release_id = d.release_id "
    "JOIN ref.external_concept c ON c.authority_id = r.authority_id "
    "AND c.external_id = d.external_id LEFT JOIN ref.external_concept_version v "
    "ON v.concept_id = c.concept_id AND v.release_id = d.release_id "
    "WHERE d.release_id = %s AND d.external_id = ANY(%s)"
)
VALUES_SQL = (
    "SELECT o.value_id, o.binding_id, o.norm_value, o.display_value, b.entity_type, "
    "m.entity_id, m.method, m.ref_fingerprint FROM work.observed_value o "
    "JOIN work.source_binding b ON b.binding_id = o.binding_id LEFT JOIN work.value_mapping m "
    "ON m.value_id = o.value_id AND m.valid_to IS NULL WHERE o.value_id = ANY(%s) "
    "ORDER BY o.value_id"
)
SET_STATUS_SQL = (
    "UPDATE work.release_impact_item SET status = %s WHERE release_id = %s AND external_id = %s "
    "AND status = 'open'"
)
NEWER_SQL = (  # a release of the authority loaded later that is validated or active
    "SELECT version FROM ref.authority_release WHERE authority_id = %s AND release_id > %s "
    "AND status IN ('validated', 'active') ORDER BY release_id DESC LIMIT 1"
)
CLOSE_ATTRIBUTE_SQL = (
    "UPDATE ref.entity_attribute SET valid_to = now() WHERE entity_id = %s AND key = %s "
    "AND value = %s AND valid_to IS NULL AND valid_from < now()"
)
ATTRIBUTE_SQL = (
    "INSERT INTO ref.entity_attribute (entity_id, key, value, source_concept_id) "
    "SELECT %(e)s, %(key)s, %(value)s, %(concept)s WHERE NOT EXISTS (SELECT 1 FROM "
    "ref.entity_attribute a WHERE a.entity_id = %(e)s AND a.key = %(key)s "
    "AND a.value = %(value)s AND a.valid_to IS NULL)"
)
RESET_MAPPING_SQL = (
    "INSERT INTO work.value_mapping (value_id, state, entity_id, match_type, method, reason, "
    "ref_fingerprint, event_id) VALUES (%s, 'needs_review', NULL, 'none', 'release.impact', "
    "'release_impact', %s, %s)"
)


# --------------------------------------------------------------------------- the stdref handler


def q(query: str) -> sql.Composed:
    return sql.SQL(query).format(rule=sql.SQL(RULE))


def rule(release_id: int, payload: dict[str, Any]) -> dict[str, Any]:
    return {
        "release": release_id,
        "skip": payload.get("skip") or [],
        "items": payload.get("items"),
        "types": TYPES,
    }


def added_concepts(ref: psycopg.Connection[Any], params: dict[str, Any]) -> list[int]:
    return [int(r[0]) for r in ref.execute(q(ADDED_SQL), params).fetchall()]


def apply_rows(
    ref: psycopg.Connection[Any], event_id: int, release_id: int, payload: dict[str, Any]
) -> None:
    """The stdref handler of a later release's `release.activate` (called by
    `stage.activate_release`): new concepts first (their entities are the parents' targets), then
    the changed and removed ones, then the release status. Runs in the applier's transaction."""
    params = rule(release_id, payload)
    status, authority_id = ref.execute(STATUS_OF_SQL, [release_id]).fetchone()  # type: ignore[misc]
    if status not in ("validated", "active"):
        raise LookupError(
            f"release {release_id} is {status}, not validated or active. "
            "Fix: run `std refdata load` and `std release diff` for it again"
        )
    if concepts := added_concepts(ref, params):
        seed.seed_release(
            ref,
            event_id,
            {
                "release_id": release_id,
                "concept_types": TYPES,
                "id_ranges": payload["id_ranges"],
                "concept_ids": concepts,
            },
        )
    for _, change, detail, concept_id, authority, entity_id in ref.execute(
        q(ROWS_SQL), params
    ).fetchall():
        if entity_id is None:  # a concept the seed has no entity for
            continue
        if change == "removed":
            ref.execute(STATUS_SQL, ["deprecated", entity_id])
            continue
        if change == "changed":
            change_entity(
                ref, event_id, release_id, concept_id, authority, entity_id, detail,
                "items" in payload,
            )  # fmt: skip
    if status == "validated":
        ref.execute(SUPERSEDE_SQL, [authority_id, release_id])
        ref.execute(stage.ACTIVATE_SQL, [release_id])


def change_entity(
    ref: psycopg.Connection[Any],
    event_id: int,
    release_id: int,
    concept_id: int,
    authority: str,
    entity_id: int,
    detail: dict[str, Any],
    attributes: bool = False,
) -> None:
    """One changed concept: names removed then added, parent links, status. Attributes only when
    `attributes` (a decided `accept_change`, not the automatic part: an owner decision)."""
    names = detail.get("names", {})
    for n in names.get("removed", []):
        ref.execute(
            CLOSE_NAME_SQL, [entity_id, norm_value(n["text"]), n["kind"], n.get("lang") or None]
        )
    for n in names.get("added", []):
        trust = trust_of(n["kind"])
        if trust is None:
            raise ValueError(
                f"unknown name kind {n['kind']!r}: add it to the trust table after owner decision"
            )
        norm = norm_value(n["text"])
        ref.execute(
            NAME_SQL,
            {"name": n["text"], "norm": norm, "lang": n.get("lang") or None, "name_type": trust[0],
             "kind": n["kind"], "trusted": trust[1], "concept": concept_id, "release": release_id,
             "event": event_id, "translit": translit_key(n["text"]), "entity": entity_id},
        )  # fmt: skip
    for side in ("removed", "added"):
        targets = [(authority, p) for p in detail.get("parents", {}).get(side, [])]
        targets += [
            (r["target_authority"], r["target_external_id"])
            for r in detail.get("relations", {}).get(side, [])
            if r["type"] == "parent"
        ]
        for target in targets:
            found = ref.execute(TARGET_SQL, target).fetchone()
            if found is None:
                continue
            if side == "removed":
                ref.execute(CLOSE_PARENT_SQL, [entity_id, found[0]])
            else:
                ref.execute(
                    PARENT_SQL,
                    {"s": entity_id, "o": found[0], "release": release_id, "event": event_id},
                )
    for side in ("removed", "added") if attributes else ():
        for key, value in detail.get("attributes", {}).get(side, {}).items():
            for text in value if isinstance(value, list) else [value]:
                if key not in seed.ATTRIBUTE_KEYS or str(text) == "":
                    continue
                if side == "removed":
                    ref.execute(CLOSE_ATTRIBUTE_SQL, [entity_id, key, str(text)])
                else:
                    ref.execute(
                        ATTRIBUTE_SQL,
                        {"e": entity_id, "key": key, "value": str(text), "concept": concept_id},
                    )
    if "status" in detail:
        ref.execute(
            STATUS_SQL,
            ["active" if detail["status"]["to"] == "active" else "deprecated", entity_id],
        )


# --------------------------------------------------------------------------- the command


def record_event(
    ref: psycopg.Connection[Any],
    work: psycopg.Connection[Any],
    actor: events.Actor,
    release_id: int,
    skip: list[str],
    items: list[str] | None,
) -> int:
    """Plan and record one `release.activate` event: allocate the entity IDs of the new concepts
    (the payload names them, D20a), count the rows it applies, record it. The caller commits."""
    params = {**rule(release_id, {"skip": skip, "items": items})}
    concepts = added_concepts(ref, params)
    attached = seed.attachments(ref, release_id, TYPES).keys() & set(concepts)
    ranges = seed.allocate(ref, len(set(concepts) - attached))
    ref.commit()
    counts = dict(ref.execute(q(COUNTS_SQL), params).fetchall())
    ref.commit()
    payload: dict[str, Any] = {
        "release_id": release_id, "diff": counts, "skip": skip, "id_ranges": ranges,
    }  # fmt: skip
    if items is not None:
        payload["items"] = items
    return events.record(
        work, actor, "release.activate", "release", str(release_id),
        evidence={"diff": counts}, payload=payload,
    )  # fmt: skip


def describe(external_id: str, change: str, detail: dict[str, Any], names: list[Any] | None) -> str:
    """The change of one item as the reviewer reads it."""
    lines = [f"{external_id}: {change}"]
    if change == "added":
        lines += [f"new name: {n['text']}" for n in names or []]
    for side in ("removed", "added"):
        lines += [f"{side} name: {n['text']}" for n in detail.get("names", {}).get(side, [])]
    if "status" in detail:
        lines.append(f"status: {detail['status']['from']} to {detail['status']['to']}")
    lines += [f"{k} changed" for k in ("parents", "relations", "attributes") if k in detail]
    return "\n".join(lines)


def push_items(
    settings: Settings,
    ref: psycopg.Connection[Any],
    work: psycopg.Connection[Any],
    release_id: int,
    open_items: dict[str, list[int]],
) -> dict[str, list[tuple[Any, ...]]]:
    """Push the open items that have no record yet (a run again adds none twice) and read the
    answers. Returns the dataset's first submitted answer per item: {entity type: [(external_id,
    decision, reviewer)]}."""
    from standard.audit.sample import _argilla  # one way to reach Argilla (F5)

    kinds = dict(ref.execute(TYPE_SQL, [release_id, sorted(open_items)]).fetchall())
    by_type: dict[str, list[str]] = defaultdict(list)
    for external_id in open_items:
        by_type[SEED[kinds[external_id]][0]].append(external_id)
    changes = {
        e: describe(e, c, d, n)
        for e, c, d, n in ref.execute(CHANGE_SQL, [release_id, sorted(open_items)]).fetchall()
    }
    values = {
        v[0]: v
        for v in work.execute(
            VALUES_SQL, [sorted({v for ids in open_items.values() for v in ids})]
        ).fetchall()
    }
    entities = sorted({v[5] for v in values.values() if v[5] is not None})
    names = queue._best_names(ref, entities)
    argilla = _argilla(settings)
    found: dict[str, list[tuple[Any, ...]]] = {}
    for entity_type, externals in by_type.items():
        dataset = f"std_release_impact_{entity_type}"
        try:
            have = argilla.record_ids(dataset, release_id)
        except LookupError:
            have = {}
        records = []
        for external_id in externals:
            if external_id in have:
                continue
            shown = [values[v] for v in open_items[external_id] if v in values]
            more = f"\n(and {len(shown) - MAX_SHOWN} more)" if len(shown) > MAX_SHOWN else ""
            records.append(
                {
                    "value_id": external_id,
                    "batch": release_id,
                    "change": changes[external_id],
                    "values": "\n".join(f"{v[3]} (value {v[0]})" for v in shown[:MAX_SHOWN]) + more,
                    "mapping": "\n".join(
                        f"{v[3]}: "
                        + (queue._line(names, v[5]) if v[5] is not None else "no entity")
                        + f" ({v[6]})"
                        for v in shown[:MAX_SHOWN]
                    )
                    or "(no value)",
                }
            )
        if records:
            argilla.push_impact(entity_type, records)
        first = {
            a["record_id"]: a
            for a in sorted(argilla.pull(dataset), key=lambda a: a["inserted_at"], reverse=True)
        }  # the first submitted response of a record counts, as in `std review pull`
        found[entity_type] = [
            (a["value_id"], a["values"]["decision"], a["username"])
            for a in first.values()
            if a["batch"] == str(release_id)
            and a["value_id"] in open_items
            and a["values"].get("decision") in (ACCEPT, KEEP)
        ]
    return found


def decide(
    ref: psycopg.Connection[Any],
    work: psycopg.Connection[Any],
    release_id: int,
    external_id: str,
    value_ids: list[int],
    decision: str,
    reviewer: str,
) -> dict[int, int]:
    """One decided item in one transaction: its events, mappings and status (the caller has the
    applier lock; the stdref changes are outbox events). Returns the bindings whose mappings it
    changed, each with its latest event (for `propagate`)."""
    changed: dict[int, int] = {}
    actor = events.Actor(reviewer, "human")
    evidence = {"release_id": release_id, "external_id": external_id, "decision": decision}
    if decision == ACCEPT:
        record_event(ref, work, actor, release_id, [], [external_id])
    for v in work.execute(VALUES_SQL, [value_ids]).fetchall():
        value_id, binding_id, norm, display, entity_type, entity_id, _, fingerprint = v
        if decision == ACCEPT:  # the value goes back to review
            event = events.record(
                work, actor, "review.reject", "value", str(value_id), evidence=evidence
            )
            work.execute(queue.CLOSE_MAPPING_SQL, [value_id])
            work.execute(RESET_MAPPING_SQL, [value_id, fingerprint or "", event])
            changed[binding_id] = max(event, changed.get(binding_id, 0))
            continue
        events.record(work, actor, "review.approve", "value", str(value_id), evidence=evidence)
        if entity_id is not None:  # the old mapping stays: its text becomes a scoped alias
            events.record(
                work, actor, "alias.add", "entity", str(entity_id), evidence=evidence,
                payload={"entity_id": entity_id, "entity_type": entity_type,
                         "name": queue._one_line(display), "norm_name": norm,
                         "scope_binding_id": binding_id, "value_id": value_id},
            )  # fmt: skip
    work.execute(
        SET_STATUS_SQL, ["accepted" if decision == ACCEPT else "rejected", release_id, external_id]
    )
    work.commit()
    return changed


def apply_release(settings: Settings, source: str, version: str) -> str:
    """`std release apply`. Returns the one-line summary; raises `stage.LoadError` (exit 1) when
    the release cannot be applied; the message names the fix."""
    try:
        src = fetch.get_source(source)
    except fetch.RefdataError as exc:
        raise stage.LoadError(str(exc)) from exc
    label = f"{source} {version}"
    stage.register()
    with (
        psycopg.connect(settings.std_ref_url.get_secret_value()) as ref,
        psycopg.connect(settings.std_work_url.get_secret_value()) as work,
    ):
        events.take_applier_lock(work, settings)
        authority = ref.execute(stage.AUTHORITY_SQL, [src.authority_code]).fetchone()
        release = (
            ref.execute(stage.RELEASE_ROW_SQL, [authority[0], version]).fetchone()
            if authority
            else None
        )
        if release is None or release[1] not in ("validated", "active"):
            raise stage.LoadError(
                f"{label} is {release[1] if release else 'not loaded'}, not validated or active. "
                f"Fix: run `std refdata load --source {source} --version {version}`, then "
                "`std release diff` and `std release impact`"
            )
        release_id, status = int(release[0]), release[1]
        # ponytail: "newest" is the release loaded last; a stale diff base is not detected
        newer = (
            ref.execute(NEWER_SQL, [authority[0], release_id]).fetchone()  # type: ignore[index]
            if status == "validated"
            else None
        )
        if newer is not None:
            raise stage.LoadError(
                f"{label} is older than {source} {newer[0]}, which is validated or active, so "
                f"applying it would replace the newer release. Fix: run `std release apply "
                f"--source {source} --version {newer[0]}` instead"
            )
        if not ref.execute(impact.DIFFED_SQL, [release_id]).fetchone()[0]:  # type: ignore[index]
            raise stage.LoadError(
                f"{label} has no diff. Fix: run `std release diff --source {source} "
                f"--version {version}` and `std release impact` first"
            )
        if work.execute(IMPACT_RAN_SQL, [str(release_id)]).fetchone() is None:
            raise stage.LoadError(
                f"{label} has no impact analysis, so touching changes are not known. Fix: run "
                f"`std release impact --source {source} --version {version}` first"
            )
        ref.commit()
        stage.apply_until_done(ref, work, label)  # events a crash left behind
        items = work.execute(ITEMS_SQL, [release_id]).fetchall()
        if status == "validated":
            stored = {e: set(v) for e, _, v in items}
            for e, values in impact.classify(ref, work, impact.read_rows(ref, release_id)).items():
                if e not in stored or values - stored[e]:  # mapped or changed since `impact` ran
                    raise stage.LoadError(
                        f"{label}: values were mapped after `std release impact` ran (first: {e}). "
                        f"Fix: run `std release impact --source {source} --version {version}` "
                        "again, then apply"
                    )
            record_event(ref, work, ACTOR, release_id, [i[0] for i in items], None)
            work.commit()
            stage.apply_until_done(ref, work, label)
        open_items = {e: list(v) for e, s, v in items if s == "open"}
        decided = 0
        changed: dict[int, int] = {}
        if open_items:
            answers = push_items(settings, ref, work, release_id, open_items)
            for decisions in answers.values():
                for external_id, decision, reviewer in decisions:
                    changed |= decide(
                        ref,
                        work,
                        release_id,
                        external_id,
                        open_items[external_id],
                        decision,
                        reviewer,
                    )
                    decided += 1
            stage.apply_until_done(ref, work, label)
    line = (
        f"{label}: {'safe changes applied, ' if status == 'validated' else ''}"
        f"{len(open_items)} touching items open before this run, {decided} decided"
    )
    written, _ = propagate(settings, changed)  # a failed write keeps the decisions
    return f"{line}\n{written}" if written else line
