"""`std release impact --source S --version V` (40-phase-3.md P3-S03; D23, #17): classify every
diff row of a diffed release as safe or touching, write one `work.release_impact_item` per
touching row, a report file and the event `release.impact`.

It reads `ref.release_diff` (P3-S02), the current `work.value_mapping` rows, the bindings and the
in-place write history. It never changes a mapping, an entity or a name: P3-S04 applies.

The rules are the table of the plan. A row is touching when any of them names a value:
- a trusted name added (a new concept's names or a changed concept's added names) whose
  `norm_value` is that of a value a tier-0 mapping resolved, for the same entity type;
- a trusted name removed (or made untrusted) that a tier-0 alias or code mapping matched (its
  `name_id` is in `candidates`) or that an in-place correction wrote;
- a concept removed or deprecated whose entity a resolved mapping targets;
- attributes changed, with the entity the target of a tier-0 org or location rule mapping.
Parent and relation changes are never touching. The crosswalk row of the plan is not built:
P3-S02 writes no crosswalk-row diff (owner item, evidence/P3-S03/progress.md).
ponytail: one query per rule for the whole diff (array parameters), fine to about a million rows.
A run again updates the `open` items of the diff and leaves decided ones; an item that is no
longer touching stays (std_app cannot delete).
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import psycopg

from standard import events
from standard.config import Settings
from standard.norm import norm_value
from standard.refdata import fetch, stage
from standard.refdata.seed import SEED, trust_of

ACTOR = events.Actor("std release impact", "system")
REPORT_DIR = Path("release-reports")  # in the working directory, which holds the `.env` (02 §3.1)
RULE_METHODS = ("tier0.org_rule", "tier0.loc_rule")

DIFF_SQL = (
    "SELECT d.external_id, d.change, d.detail, c.concept_type, m.entity_id, v.content "
    "FROM ref.release_diff d JOIN ref.authority_release r ON r.release_id = d.release_id "
    "JOIN ref.external_concept c ON c.authority_id = r.authority_id "
    "AND c.external_id = d.external_id "
    "LEFT JOIN ref.entity_external_map m ON m.concept_id = c.concept_id AND m.valid_to IS NULL "
    "AND m.match_type = 'exact' "
    "LEFT JOIN ref.external_concept_version v ON v.concept_id = c.concept_id "
    "AND v.release_id = d.release_id "
    "WHERE d.release_id = %s AND d.change <> 'same' ORDER BY d.external_id"
)
NAME_IDS_SQL = (
    "SELECT entity_id, name, name_id FROM ref.entity_name WHERE entity_id = ANY(%s) "
    "AND name = ANY(%s)"
)

EQUAL_VALUE_SQL = (  # tier-0 mappings of a value with one of these norm_values, per entity type
    "SELECT m.value_id, b.entity_type, o.norm_value FROM work.value_mapping m "
    "JOIN work.observed_value o ON o.value_id = m.value_id "
    "JOIN work.source_binding b ON b.binding_id = o.binding_id "
    "WHERE m.valid_to IS NULL AND m.state = 'resolved' AND m.method LIKE 'tier0.%%' "
    "AND o.norm_value = ANY(%s)"
)
TARGET_SQL = (
    "SELECT m.value_id, m.entity_id, m.method FROM work.value_mapping m "
    "WHERE m.valid_to IS NULL AND m.state = 'resolved' AND m.entity_id = ANY(%s)"
)
MATCHED_SQL = (
    "SELECT m.value_id, (c ->> 'name_id')::bigint FROM work.value_mapping m, "
    "jsonb_array_elements(m.candidates) c WHERE m.valid_to IS NULL AND m.state = 'resolved' "
    "AND m.method IN ('tier0.alias', 'tier0.code') AND (c ->> 'name_id')::bigint = ANY(%s)"
)
CORRECTION_SQL = (  # the value is NULL when the corrected binding has no such value
    "SELECT h.new_value, o.value_id, o.norm_value FROM work.write_history h "
    "JOIN work.write_batch w ON w.batch_id = h.batch_id AND w.kind = 'in_place' "
    "LEFT JOIN work.observed_value o ON o.binding_id = w.binding_id AND o.norm_value = ANY(%s) "
    "WHERE h.new_value = ANY(%s)"
)
DIFFED_SQL = "SELECT counts ? 'diff' FROM ref.authority_release WHERE release_id = %s"
ROWS_SQL = (
    "SELECT o.value_id, o.binding_id, COALESCE(sum(r.occurrences), 0) FROM work.observed_value o "
    "LEFT JOIN work.raw_variant r ON r.value_id = o.value_id WHERE o.value_id = ANY(%s) "
    "GROUP BY o.value_id, o.binding_id"
)
ITEM_SQL = (
    "INSERT INTO work.release_impact_item (release_id, external_id, change, entity_id, "
    "affected_value_ids, event_id) VALUES (%s, %s, %s, %s, %s, %s) "
    "ON CONFLICT (release_id, external_id) DO UPDATE SET change = excluded.change, "
    "entity_id = excluded.entity_id, affected_value_ids = excluded.affected_value_ids, "
    "event_id = excluded.event_id WHERE work.release_impact_item.status = 'open'"
)


@dataclass
class Row:
    """One diff row with what the rules need from it."""

    external_id: str
    change: str
    entity_id: int | None
    entity_type: str | None
    added: list[str] = field(default_factory=list)  # trusted names that are new
    gone: list[str] = field(default_factory=list)  # trusted names that went away
    leaves: bool = False  # removed or deprecated
    attributes: bool = False


def trusted_texts(names: list[dict[str, Any]]) -> list[str]:
    return [n["text"] for n in names if (trust_of(n["kind"]) or ("", False))[1]]


def read_rows(ref: psycopg.Connection[Any], release_id: int) -> list[Row]:
    rows = []
    for external_id, change, detail, concept_type, entity_id, content in ref.execute(
        DIFF_SQL, [release_id]
    ).fetchall():
        seed = SEED.get(concept_type)
        names = detail.get("names", {})
        added = trusted_texts(content["names"] if change == "added" else names.get("added", []))
        rows.append(
            Row(
                external_id,
                change,
                entity_id,
                seed[0] if seed else None,
                added,
                [t for t in trusted_texts(names.get("removed", [])) if t not in added],
                change == "removed"
                or detail.get("status", {}).get("to") in ("deprecated", "removed"),
                "attributes" in detail,
            )
        )
    return rows


def classify(
    ref: psycopg.Connection[Any], work: psycopg.Connection[Any], rows: list[Row]
) -> dict[str, set[int]]:
    """external_id -> the affected value IDs, for every touching row (the set may be empty: an
    in-place correction that wrote the removed name touches even when no value has it now)."""
    touching: dict[str, set[int]] = {}

    def touch(row: Row, values: set[int]) -> None:
        touching.setdefault(row.external_id, set()).update(values)

    norms = sorted({norm_value(t) for r in rows for t in r.added})
    by_norm: dict[tuple[str, str], set[int]] = defaultdict(set)
    if norms:
        for value_id, entity_type, norm in work.execute(EQUAL_VALUE_SQL, [norms]).fetchall():
            by_norm[entity_type, norm].add(value_id)
    for r in rows:
        found = {v for t in r.added for v in by_norm.get((r.entity_type or "", norm_value(t)), ())}
        if found:
            touch(r, found)

    entities = sorted({r.entity_id for r in rows if r.entity_id is not None and r.gone})
    texts = sorted({t for r in rows for t in r.gone})
    name_ids: dict[tuple[int, str], set[int]] = defaultdict(set)  # one text can be several rows
    if texts:
        for e, n, i in ref.execute(NAME_IDS_SQL, [entities, texts]).fetchall():
            name_ids[e, n].add(i)
    by_name: dict[int, set[int]] = defaultdict(set)
    if name_ids:
        every = sorted({i for ids in name_ids.values() for i in ids})
        for value_id, name_id in work.execute(MATCHED_SQL, [every]).fetchall():
            by_name[name_id].add(value_id)
    corrected: dict[str, set[int]] = defaultdict(set)
    if texts:
        for text, value_id, norm in work.execute(
            CORRECTION_SQL, [[norm_value(t) for t in texts], texts]
        ).fetchall():
            corrected.setdefault(text, set())  # the correction alone touches
            if value_id is not None and norm == norm_value(text):
                corrected[text].add(value_id)
    for r in rows:
        for text in r.gone:
            matched = {v for i in name_ids.get((r.entity_id or 0, text), ()) for v in by_name[i]}
            if matched or text in corrected:
                touch(r, matched | corrected.get(text, set()))

    targets = sorted(
        {r.entity_id for r in rows if r.entity_id is not None and (r.leaves or r.attributes)}
    )
    mapped: dict[int, list[tuple[int, str]]] = defaultdict(list)
    if targets:
        for value_id, entity_id, method in work.execute(TARGET_SQL, [targets]).fetchall():
            mapped[entity_id].append((value_id, method))
    for r in rows:
        hits = mapped.get(r.entity_id or 0, [])
        if r.leaves and hits:
            touch(r, {v for v, _ in hits})
        if r.attributes and any(m in RULE_METHODS for _, m in hits):
            touch(r, {v for v, m in hits if m in RULE_METHODS})
    return touching


def report(
    version: str,
    rows: list[Row],
    touching: dict[str, set[int]],
    sizes: dict[str, tuple[int, int, int]],
) -> str:
    """The impact report: counts per change type, then the touching items with their value count,
    binding count and affected source rows (the sum of `raw_variant.occurrences`)."""
    per_change = Counter(r.change for r in rows)
    lines = [f"# Impact of {version}", "", f"Diff rows: {len(rows)}, touching: {len(touching)}", ""]
    lines += [f"- {change}: {n}" for change, n in sorted(per_change.items())]
    lines += ["", "## Touching items", ""]
    for r in rows:
        if r.external_id in touching:
            values, bindings, source_rows = sizes[r.external_id]
            lines.append(
                f"- `{r.external_id}` ({r.change}): {values} values, {bindings} bindings, "
                f"{source_rows} source rows"
            )
    return "\n".join(lines) + "\n"


def impact_release(settings: Settings, source: str, version: str) -> str:
    """`std release impact`. Returns the one-line summary; raises `stage.LoadError` (exit 1) when
    the release is not loaded; the message names the fix."""
    try:
        src = fetch.get_source(source)
    except fetch.RefdataError as exc:
        raise stage.LoadError(str(exc)) from exc
    label = f"{source} {version}"
    with (
        psycopg.connect(settings.std_ref_url.get_secret_value()) as ref,
        psycopg.connect(settings.std_work_url.get_secret_value()) as work,
    ):
        authority = ref.execute(stage.AUTHORITY_SQL, [src.authority_code]).fetchone()
        release = (
            ref.execute(stage.RELEASE_ROW_SQL, [authority[0], version]).fetchone()
            if authority
            else None
        )
        if release is None:
            raise stage.LoadError(
                f"{label} is not loaded. Fix: run `std refdata load --source {source} --version "
                f"{version}`, then `std release diff --source {source} --version {version}`"
            )
        release_id = int(release[0])
        if not ref.execute(DIFFED_SQL, [release_id]).fetchone()[0]:  # type: ignore[index]
            # no diff row is also what a diff with no change leaves, so `diff` writes a marker
            raise stage.LoadError(
                f"{label} has no diff, so no impact can be told. Fix: run `std release diff "
                f"--source {source} --version {version}` first"
            )
        rows = read_rows(ref, release_id)
        touching = classify(ref, work, rows)
        everything = sorted({v for values in touching.values() for v in values})
        by_value = {v: (b, int(n)) for v, b, n in work.execute(ROWS_SQL, [everything]).fetchall()}
        sizes = {
            e: (
                len(values),
                len({by_value[v][0] for v in values if v in by_value}),
                sum(by_value[v][1] for v in values if v in by_value),
            )
            for e, values in touching.items()
        }
        text = report(version, rows, touching, sizes)
        event_id = events.record(
            work, ACTOR, "release.impact", "release", str(release_id),
            evidence={"touching": sorted(touching)},
            payload={"diff_rows": len(rows), "touching": len(touching)},
        )  # fmt: skip
        for r in rows:
            if r.external_id in touching:
                work.execute(
                    ITEM_SQL,
                    [
                        release_id,
                        r.external_id,
                        r.change,
                        r.entity_id,
                        sorted(touching[r.external_id]),
                        event_id,
                    ],
                )
        work.commit()
    REPORT_DIR.mkdir(exist_ok=True)
    path = REPORT_DIR / f"{source}-{version}.md"
    path.write_text(text, encoding="utf-8")
    return f"{label}: {len(touching)} of {len(rows)} diff rows touching, report {path}"
