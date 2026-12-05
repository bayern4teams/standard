"""Merge and relation suggestions (10-phase-0.md P0-S14; decisions #112, #129, D7).
`std refdata suggest`.

Reads the canonical entities in stdref, writes suggestions into stdwork (`work.merge_suggestion`,
`work.relation_suggestion`) and one `merge.suggest` event per run. Nothing merges and nothing links
here: a reviewer decides (P2-S07, P3-S05). A suggestion is keyed by its entities and its reason, so
a rerun adds only what is new; the event of a run holds the counts of the rows it added.

Rules, one function each:

- `identical_names`: two entities of one type (not location, not organization), seeded by different
  authorities, with the same trusted `norm_name`.
- `wikidata_links`: a Wikidata item whose identifiers name two entities of one type.
- `cip_name_similarity`: for each CIP 2020 code, the ISCED-F detailed field with the highest
  pg_trgm similarity (#129).
- `skill_technology`: a skill name without its trailing parenthetical equals the trusted name of
  exactly one technology (D7).

`gleif_merged` is the one rule that does not run here: `std refdata load` runs it for a GLEIF
release (decision 14 of 2026-11-18: a `MERGED` record with a successor suggests a merge, never
merges).

"Trusted name" means a current, global (no binding scope), trusted name that is not of type `code`:
a code ("62") names a class inside one scheme, so equal codes of two schemes are no evidence.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from typing import Any

import psycopg
from psycopg import sql

from standard import events
from standard.config import Settings
from standard.db.ident import pg_ident
from standard.norm import norm_value

ACTOR = events.Actor(name="std refdata suggest", type="system")
SUBJECT = ("run", "refdata-suggest")
BATCH = 5000  # suggestions written per statement

MERGE_REASONS = ("wikidata_shared_item", "identical_trusted_name")
RELATION_REASONS = ("statcan_cip_iscedf", "name_similarity", "skill_technology_name")
RELATION_KINDS = (("parent", "name_similarity"), ("skill_technology", "skill_technology_name"))
# Not suggested by identical name: same-name places and companies are normally different (plan).
NOT_BY_NAME = ("location", "organization")

# A Wikidata attribute (loaders/wikidata.py) -> the authority whose concept it names and the text
# put before the value to give that concept's external_id. ponytail: `esco_uri` (the ESCO
# external_id is a URI with a skill or occupation path), `website` and `ticker` (not identifiers of
# one concept) are not read; `naics` is matched to NAICS 2022 only.
WIKIDATA_LINKS = {
    "lei": ("gleif", ""),
    "ror": ("ror", "https://ror.org/"),
    "geonames_id": ("geonames", ""),
    "isco": ("isco08", ""),
    "isic4": ("isic4", ""),
    "nace2": ("nace2", ""),
    "naics": ("naics2022", ""),
    "cip": ("cip2020", ""),
}

PARENTHETICAL = re.compile(r"\s*\([^()]*\)\s*$")

# --------------------------------------------------------------------------- SQL (stdref)

# Trusted names of entities with a seed authority, one row per (entity, norm_name).
IDENTICAL_SQL = """
WITH t AS (
  SELECT DISTINCT n.entity_id, n.entity_type, n.norm_name, a.code
  FROM ref.entity_name n JOIN ref.entity e ON e.entity_id = n.entity_id
  JOIN ref.external_concept c ON c.concept_id = e.seed_concept_id
  JOIN ref.authority a ON a.authority_id = c.authority_id
  WHERE n.trusted AND n.valid_to IS NULL AND n.scope_binding_id IS NULL
    AND n.name_type <> 'code' AND n.entity_type <> ALL(%s))
SELECT x.entity_id, y.entity_id, array_agg(DISTINCT x.norm_name ORDER BY x.norm_name),
  x.code, y.code
FROM t x JOIN t y ON x.entity_type = y.entity_type AND x.norm_name = y.norm_name
  AND x.entity_id < y.entity_id AND x.code <> y.code
GROUP BY x.entity_id, y.entity_id, x.code, y.code
"""
# The identifiers of the items of the active Wikidata release that name a concept with an entity.
WIKIDATA_SQL = """
WITH links AS (
  SELECT i.qid, i.attr, i.val, m.entity_id, e.entity_type
  FROM (
    SELECT c.external_id AS qid, a.key AS attr, v.value AS val
    FROM ref.external_concept c
    JOIN ref.authority w ON w.authority_id = c.authority_id AND w.code = 'wikidata'
    JOIN ref.authority_release r ON r.authority_id = c.authority_id AND r.status = 'active'
    JOIN ref.external_concept_version cv ON cv.concept_id = c.concept_id
      AND cv.release_id = r.release_id
    CROSS JOIN LATERAL jsonb_each(cv.content->'attributes') AS a(key, value)
    CROSS JOIN LATERAL jsonb_array_elements_text(a.value) AS v(value)
    WHERE c.concept_type = 'wikidata_item'
  ) i
  JOIN unnest(%s::text[], %s::text[], %s::text[]) AS l(attr, authority, prefix) ON l.attr = i.attr
  JOIN ref.authority la ON la.code = l.authority
  JOIN ref.external_concept ec ON ec.authority_id = la.authority_id
    AND ec.external_id = l.prefix || i.val
  JOIN ref.entity_external_map m ON m.concept_id = ec.concept_id AND m.valid_to IS NULL
    AND m.match_type = 'exact'
  JOIN ref.entity e ON e.entity_id = m.entity_id)
SELECT x.qid, x.entity_id, y.entity_id, x.attr, x.val, y.attr, y.val
FROM links x JOIN links y ON x.qid = y.qid AND x.entity_type = y.entity_type
  AND x.entity_id < y.entity_id
"""
# Per CIP entity, its best ISCED-F detailed field (`F` + 4 digits) by trigram similarity of a
# trusted name; ties go to the lower entity_id. A score of 0 gives no row.
CIP_SQL = """
WITH names AS (
  SELECT n.entity_id, n.norm_name FROM ref.entity_name n
  WHERE n.trusted AND n.valid_to IS NULL AND n.scope_binding_id IS NULL AND n.name_type <> 'code'),
fields AS (
  SELECT e.entity_id FROM ref.entity e
  JOIN ref.external_concept c ON c.concept_id = e.seed_concept_id
  WHERE e.subtype = 'iscedf' AND c.external_id ~ '^F[0-9]{4}$'),
pairs AS (
  SELECT DISTINCT ON (e.entity_id, f.entity_id) e.entity_id AS cip, f.entity_id AS field,
    similarity(cn.norm_name, fn.norm_name) AS score, cn.norm_name AS cip_name,
    fn.norm_name AS field_name
  FROM ref.entity e JOIN names cn ON cn.entity_id = e.entity_id
  CROSS JOIN fields f JOIN names fn ON fn.entity_id = f.entity_id
  WHERE e.subtype = 'cip' AND similarity(cn.norm_name, fn.norm_name) > 0
  ORDER BY e.entity_id, f.entity_id, similarity(cn.norm_name, fn.norm_name) DESC)
SELECT DISTINCT ON (cip) cip, field, score::numeric, cip_name, field_name
FROM pairs ORDER BY cip, score DESC, field
"""
SKILL_NAMES_SQL = (
    "SELECT entity_id, name FROM ref.entity_name WHERE entity_type = 'skill' AND trusted "
    "AND lang = 'en' AND valid_to IS NULL AND scope_binding_id IS NULL ORDER BY name_id"
)
TECHNOLOGY_SQL = (
    "SELECT norm_name, min(entity_id) FROM ref.entity_name WHERE entity_type = 'technology' "
    "AND trusted AND valid_to IS NULL AND scope_binding_id IS NULL "
    "GROUP BY norm_name HAVING count(DISTINCT entity_id) = 1"
)

# --------------------------------------------------------------------------- SQL (stdwork)

EXISTING_MERGE_SQL = "SELECT entity_a, entity_b, reason FROM work.merge_suggestion"
EXISTING_RELATION_SQL = (
    "SELECT subject_id, object_id, relation_type, reason FROM work.relation_suggestion"
)
INSERT_MERGE_SQL = (
    "INSERT INTO work.merge_suggestion (entity_a, entity_b, reason, evidence, event_id) "
    "SELECT a, b, %s, ev::jsonb, %s FROM unnest(%s::bigint[], %s::bigint[], %s::text[]) "
    "AS t(a, b, ev) ON CONFLICT DO NOTHING"
)
INSERT_RELATION_SQL = (
    "INSERT INTO work.relation_suggestion (subject_id, object_id, relation_type, reason, score, "
    "evidence, event_id) SELECT s, o, %s, %s, sc, ev::jsonb, %s "
    "FROM unnest(%s::bigint[], %s::bigint[], %s::numeric[], %s::text[]) AS t(s, o, sc, ev) "
    "ON CONFLICT DO NOTHING"
)

Merge = dict[tuple[int, int, str], dict[str, Any]]  # (entity_a, entity_b, reason) -> evidence
Relation = dict[tuple[int, int, str, str], tuple[Any, dict[str, Any]]]  # key -> (score, evidence)


# --------------------------------------------------------------------------- the rules


def identical_names(ref: psycopg.Connection[Any]) -> Merge:
    # ponytail: an entity with no seed concept (a reviewer's new entity) has no authority, so it
    # is not compared; every name pair is joined in SQL, which is fine for the seeded types.
    found: Merge = {}
    for a, b, norms, auth_a, auth_b in ref.execute(IDENTICAL_SQL, [list(NOT_BY_NAME)]):
        found[a, b, "identical_trusted_name"] = {
            "norm_names": norms,
            "authorities": {str(a): auth_a, str(b): auth_b},
        }
    return found


def wikidata_links(ref: psycopg.Connection[Any]) -> Merge:
    attrs = list(WIKIDATA_LINKS)
    params = [attrs, [WIKIDATA_LINKS[k][0] for k in attrs], [WIKIDATA_LINKS[k][1] for k in attrs]]
    found: Merge = {}
    for qid, a, b, attr_a, val_a, attr_b, val_b in ref.execute(WIKIDATA_SQL, params):
        item = {"wikidata_item": qid, "links": {str(a): [attr_a, val_a], str(b): [attr_b, val_b]}}
        found.setdefault((a, b, "wikidata_shared_item"), {"items": []})["items"].append(item)
    return found


def cip_name_similarity(ref: psycopg.Connection[Any]) -> Relation:
    # ponytail: the StatCan branch of #129 (a proposal with evidence {statcan_row, partial} for the
    # CIP codes the concordance joins) is not built: the loaders of `cip2010_cip2020` and
    # `statcan_cip_iscedf` (decision #239) and a home for `partial` do not exist yet, so every CIP
    # 2020 code is a code "with no StatCan row" and takes the name proposal.
    return {
        (cip, field, "parent", "name_similarity"): (
            score,
            {"cip_name": cip_name, "iscedf_name": field_name},
        )
        for cip, field, score, cip_name, field_name in ref.execute(CIP_SQL)
    }


def skill_technology(ref: psycopg.Connection[Any]) -> Relation:
    technology = dict(ref.execute(TECHNOLOGY_SQL).fetchall())
    found: Relation = {}
    for skill, name in ref.execute(SKILL_NAMES_SQL):
        key = norm_value(PARENTHETICAL.sub("", name))
        if key in technology:
            found.setdefault(
                (skill, technology[key], "skill_technology", "skill_technology_name"),
                (None, {"skill_name": name, "technology_name": key}),
            )
    return found


# --------------------------------------------------------------------------- command


def counts_of(merge: Merge, relation: Relation) -> dict[str, int]:
    counts = Counter({r: 0 for r in (*MERGE_REASONS, *RELATION_REASONS)})
    counts.update(k[2] for k in merge)
    counts.update(k[3] for k in relation)
    return dict(counts)


def run(settings: Settings) -> str:
    """`std refdata suggest`: write the suggestions the rules give that stdwork does not have yet,
    and the run's event. Returns one line per reason with the rows added."""
    with (
        psycopg.connect(settings.std_ref_url.get_secret_value()) as ref,
        psycopg.connect(settings.std_work_url.get_secret_value()) as work,
    ):
        merge = {**identical_names(ref), **wikidata_links(ref)}
        relation = {**cip_name_similarity(ref), **skill_technology(ref)}
        ref.rollback()  # a read-only run: end its snapshot
        have_merge = set(work.execute(EXISTING_MERGE_SQL).fetchall())
        have_relation = set(work.execute(EXISTING_RELATION_SQL).fetchall())
        merge = {k: v for k, v in merge.items() if k not in have_merge}
        relation = {k: v for k, v in relation.items() if k not in have_relation}
        counts = counts_of(merge, relation)
        event_id = events.record(work, ACTOR, "merge.suggest", *SUBJECT, payload={"counts": counts})
        for reason in MERGE_REASONS:
            rows = [(a, b, json.dumps(ev)) for (a, b, r), ev in merge.items() if r == reason]
            for i in range(0, len(rows), BATCH):
                a, b, evidence = zip(*rows[i : i + BATCH], strict=True)
                work.execute(INSERT_MERGE_SQL, [reason, event_id, list(a), list(b), list(evidence)])
        for relation_type, reason in RELATION_KINDS:
            links = [
                (s, o, score, json.dumps(ev))
                for (s, o, t, r), (score, ev) in relation.items()
                if (t, r) == (relation_type, reason)
            ]
            for i in range(0, len(links), BATCH):
                s_, o_, score_, ev_ = zip(*links[i : i + BATCH], strict=True)
                work.execute(
                    INSERT_RELATION_SQL,
                    [relation_type, reason, event_id, list(s_), list(o_), list(score_), list(ev_)],
                )
        work.commit()
    return "\n".join(f"{reason}: {n} new" for reason, n in counts.items())


# --------------------------------------------------------------------------- GLEIF MERGED (P3-S05)

# The reason of a suggestion made by a GLEIF `MERGED` record (its CHECK value: stdwork 0020).
GLEIF_REASON = "gleif_merged_successor"

GLEIF_RELEASE_SQL = (
    "SELECT r.release_id, r.status::text FROM ref.authority_release r "
    "JOIN ref.authority a ON a.authority_id = r.authority_id "
    "WHERE a.code = 'gleif' AND r.version = %s"
)
# The MERGED records with a successor of the loaded release: from its staging table (the rows of
# a not-yet-active release live there; `external_concept_version` holds them only after
# activation, when the staging table is dropped).
GLEIF_STAGED_SQL = (
    "SELECT external_id, record->'attributes'->>'successor_lei' FROM {stage} "
    "WHERE authority = 'gleif' AND record->'attributes'->>'registration_status' = 'MERGED' "
    "AND coalesce(record->'attributes'->>'successor_lei', '') <> ''"
)
GLEIF_VERSION_SQL = (
    "SELECT c.external_id, cv.content->'attributes'->>'successor_lei' "
    "FROM ref.external_concept_version cv "
    "JOIN ref.external_concept c ON c.concept_id = cv.concept_id "
    "JOIN ref.authority a ON a.authority_id = c.authority_id AND a.code = 'gleif' "
    "WHERE cv.release_id = %s "
    "AND cv.content->'attributes'->>'registration_status' = 'MERGED' "
    "AND coalesce(cv.content->'attributes'->>'successor_lei', '') <> ''"
)
# The seeded entities of the merged LEI and of its successor: the pair the suggestion names.
# ponytail: a concept with no entity yet (a first load, seeded later) gives no suggestion;
# upgrade path: run this again after `std refdata seed`.
GLEIF_PAIR_SQL = (
    "SELECT m.lei, m.successor, ea.entity_id, eb.entity_id "
    "FROM unnest(%s::text[], %s::text[]) AS m(lei, successor) "
    "JOIN ref.authority g ON g.code = 'gleif' "
    "JOIN ref.external_concept ca ON ca.authority_id = g.authority_id AND ca.external_id = m.lei "
    "JOIN ref.external_concept cb ON cb.authority_id = g.authority_id "
    "AND cb.external_id = m.successor "
    "JOIN ref.entity ea ON ea.seed_concept_id = ca.concept_id "
    "JOIN ref.entity eb ON eb.seed_concept_id = cb.concept_id "
    "WHERE ea.entity_id <> eb.entity_id"
)


def gleif_merged(settings: Settings, version: str) -> str:
    """The GLEIF part of `std refdata load` (decision 14 of 2026-11-18): every `MERGED` record
    with a successor creates one open `work.merge_suggestion` for the two seeded entities and
    one `merge.suggest` event, and nothing else: no redirect, no `merged`, no `entity.merge`
    event — the merge path stays `entities/merge.py`, reached only when a reviewer accepts
    (decision 12) and `std entity merge --accepted` executes (decision 13). Returns "" (and
    says nothing) when the release names no such merge; a rerun adds nothing (the UNIQUE key)."""
    with (
        psycopg.connect(settings.std_ref_url.get_secret_value()) as ref,
        psycopg.connect(settings.std_work_url.get_secret_value()) as work,
    ):
        found = ref.execute(GLEIF_RELEASE_SQL, [version]).fetchone()
        if found is None:
            return ""
        release_id, status = found
        stage = pg_ident("ref", f"stage_{release_id}")
        staged = ref.execute("SELECT to_regclass(%s)", [f"ref.stage_{release_id}"]).fetchone()
        if staged is not None and staged[0] is not None:
            merged = ref.execute(sql.SQL(GLEIF_STAGED_SQL).format(stage=stage)).fetchall()
        elif status == "active":
            merged = ref.execute(GLEIF_VERSION_SQL, [release_id]).fetchall()
        else:
            return ""
        if not merged:
            return ""
        rows = [
            (
                min(ea, eb),
                max(ea, eb),
                json.dumps(
                    {
                        "merged_lei": lei,
                        "successor_lei": successor,
                        "registration_status": "MERGED",
                    }
                ),
            )
            for lei, successor, ea, eb in ref.execute(
                GLEIF_PAIR_SQL, [[r[0] for r in merged], [r[1] for r in merged]]
            ).fetchall()
        ]
        if not rows:
            return ""
        a, b, evidence = zip(*rows, strict=True)
        event = events.record(
            work, ACTOR, "merge.suggest", "release", str(release_id),
            payload={"counts": {GLEIF_REASON: len(rows)}},
        )  # fmt: skip
        work.execute(INSERT_MERGE_SQL, [GLEIF_REASON, event, list(a), list(b), list(evidence)])
        work.commit()
    return f"{GLEIF_REASON}: {len(rows)} new"
