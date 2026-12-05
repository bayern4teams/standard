"""Seeding: canonical entities, attach, links, trust (10-phase-0.md P0-S13; decisions #112-#115,
#124, #125). `std refdata seed [--type T]`.

One seed authority per entity type creates the entities; a concept of another authority attaches to
an existing entity only through a chain of official 1:1 crosswalks (`refdata/crosswalk.py`),
otherwise it gets its own entity and a typed `crosswalk` link. Each run records one `entity.seed`
event per (authority, release) that has something to seed. The entity IDs are allocated before the
event (P0-S05) and listed in its payload as `id_ranges`, inclusive `[first, last]` pairs; the
handler gives them, in order, to the concepts still without an entity, so the change is
idempotent and applied once (D20a).

The trust table (#115, #125) is the one place that maps a name kind to its `name_type` and
`trusted` flag; `refdata/stage.py` checks the kinds of a release against it too (#195).

Ordering: authorities are seeded in `ORDER`, a seed authority before the concepts that attach to or
link to it, and ISCO before ESCO (its parent). A link whose other end has no entity yet is not
created and is not repaired by a later run that has nothing new to seed.
"""

from __future__ import annotations

from typing import Any

import psycopg

from standard import events
from standard.config import Settings
from standard.db import migrate
from standard.norm import norm_value, translit_key
from standard.refdata import crosswalk

ACTOR = events.Actor(name="std refdata seed", type="system")
ID_CHUNK = 1_000_000  # entity IDs allocated per call, so that 13M GeoNames features fit in memory
BATCH = 2000  # concepts whose names are written per COPY
TRANSLIT_BATCH = 50_000  # names given their translit key per transaction by the backfill
# Concepts per INSERT statement. PostgreSQL queues one foreign-key check per inserted row and
# foreign key until the end of the statement, in the backend's memory: one INSERT for the 3.5M
# GLEIF concepts took 3.9 GB and the 4 GB refdb container was killed (P0-S17). The event stays one
# transaction; its statements run in slices of this size.
STATEMENT_ROWS = 250_000

# --------------------------------------------------------------------------- trust table

# 10-phase-0.md P0-S13, Trust table: source kind -> (name_type, trusted). A kind not in it fails
# seeding and the staging validation of a release.
TRUST: dict[str, tuple[str, bool]] = {
    "esco_preferred": ("common", True),
    "esco_alt": ("alias", True),
    "esco_hidden": ("alias", False),
    "isco_title": ("common", True),
    # owner approved 2026-12-03 (decision-log #290): SKOS loader kinds for the NACE RDF releases.
    "nace_title": ("common", True),
    "nace_code": ("code", True),
    **dict.fromkeys(
        (
            "isco_code",
            "isic_code",
            "cip_code",
            "naics_code",
            "iscedf_code",
            "isced_code",
            "iso639_code",
        ),
        ("code", True),
    ),
    **dict.fromkeys(
        ("isic_title", "cip_title", "naics_title", "iscedf_name", "isced_name", "onet_title"),
        ("common", True),
    ),
    "onet_alt_title": ("alias", True),
    "onet_short_title": ("short", True),
    "onet_reported_title": ("alias", False),
    "naics_index": ("alias", False),
    "onet_software_name": ("common", True),
    "gleif_legal": ("legal", True),
    "gleif_ALTERNATIVE_LANGUAGE_LEGAL_NAME": ("legal", True),
    "gleif_PREVIOUS_LEGAL_NAME": ("former", False),
    "gleif_TRADING_OR_OPERATING_NAME": ("alias", False),
    "ror_display": ("common", True),
    "ror_label": ("common", True),
    "ror_alias": ("alias", True),
    "ror_acronym": ("abbreviation", False),
    **dict.fromkeys(
        ("geonames_name", "geonames_ascii", "geonames_alt", "geonames_alt_preferred"),
        ("common", True),
    ),
    "geonames_alt_short": ("short", True),
    **dict.fromkeys(
        (
            "geonames_code_iata",
            "geonames_code_icao",
            "geonames_code_unlc",
            "geonames_code_abbr",
            "iso3166_code",
        ),
        ("code", True),
    ),
    "geonames_colloquial": ("alias", False),
    "geonames_historic": ("former", False),
    "cpe_derived_title": ("alias", False),
    "cpe_derived_key": ("alias", False),
    "linguist_name": ("common", True),
    "linguist_alias": ("alias", True),
    "iso639_ref_name": ("common", True),
    # Wikidata names stay on the concept for tier 1; no entity takes them in v1 (no wikidata_item
    # is a seed type below).
    "wikidata_label": ("alias", False),
    "wikidata_alias": ("alias", False),
    "vocab_label": ("common", True),
    "vocab_alias": ("alias", True),
}
KIND_PREFIXES = ("gleif_translit_",)  # "any gleif_translit_* of a legal name"
TRANSLIT = ("legal", True)


def trust_of(kind: str) -> tuple[str, bool] | None:
    """(name_type, trusted) of a source kind, or None when the table does not know it."""
    if kind.startswith(KIND_PREFIXES):
        return TRANSLIT
    return TRUST.get(kind)


# --------------------------------------------------------------------------- seed table

# 10-phase-0.md P0-S13, Seed table (#113): concept_type -> (entity type, subtype, attribute that
# gives the subtype when the subtype is None). "Per authority" is the authority code.
SEED: dict[str, tuple[str, str | None, str | None]] = {
    "esco_skill": ("skill", "esco_skill", None),
    "esco_occupation": ("occupation", "esco_occupation", None),
    "isco_group": ("occupation", "isco_group", None),
    "onet_occupation": ("occupation", "onet_occupation", None),
    "cip_code": ("field_of_study", "cip", None),
    "iscedf_field": ("field_of_study", "iscedf", None),
    "isic5_code": ("industry", "isic5", None),
    "isic4_code": ("industry", "isic4", None),
    "nace2_code": ("industry", "nace2", None),
    "nace21_code": ("industry", "nace21", None),
    "naics2022_code": ("industry", "naics2022", None),
    "naics2017_code": ("industry", "naics2017", None),
    "gleif_lei": ("organization", "legal_entity", None),
    "ror_org": ("organization", "institution", None),
    "linguist_language": ("technology", "linguist", None),
    "cpe_product": ("technology", "cpe", None),
    "onet_software": ("technology", "onet", None),
    "geonames_feature": ("location", None, "feature_code"),
    "geonames_country": ("country", None, None),
    "iso639_3_language": ("language", None, None),
    "seniority": ("seniority", None, None),
    "job_function": ("job_function", None, None),
    "employment_type": ("employment_type", None, None),  # #291 owner 2026-12-03 Q3 (stdref/0011)
}
ENTITY_TYPES = sorted({row[0] for row in SEED.values()})

# The release authorities in seeding order (see the module docstring).
ORDER = (
    "isco08",
    "esco",
    "isic5",
    "cip2020",
    "iscedf2013",
    "geonames",
    "gleif",
    "ror",
    "linguist",
    "cpe",
    "iso639_3",
    "std_vocab",
    "onet",
    "isic4",
    "nace2",
    "nace21",
    "naics2022",
)

# Attach chains (Attach algorithm step 3): the start concept type -> (concept types along the
# chain, crosswalk source_code of each hop in the direction of the chain).
# ponytail: `nace21 -> isic5` is not built: handoff 02 has not delivered an official NACE 2.1 to
# ISIC Rev.5 table. Upgrade path: add the entry here when it has.
CHAINS: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "onet_occupation": (("onet_occupation", "esco_occupation"), ("esco_onet",)),
    "isic4_code": (("isic4_code", "isic5_code"), ("isic4_isic5",)),
    "nace2_code": (("nace2_code", "isic4_code", "isic5_code"), ("nace2_isic4", "isic4_isic5")),
    "naics2022_code": (
        ("naics2022_code", "naics2017_code", "isic4_code", "isic5_code"),
        ("naics2022_naics2017", "naics2017_isic4", "isic4_isic5"),
    ),
}
# Concepts that get their own entity when they do not attach, and a `crosswalk` link to the entity
# of each crosswalk partner (Attach algorithm step 5). Seed concepts are linked only through their
# parents.
LINKED = sorted({*CHAINS, "naics2017_code", "nace21_code"})
# `entity_attribute.key` values (0001_core.sql). Other concept attributes (ESCO code, CPE vendor,
# ISIC notes, ...) stay on the concept.
ATTRIBUTE_KEYS = [
    "country",
    "domain",
    "lei",
    "ror",
    "geonames_id",
    "admin1",
    "feature_code",
    "iso_alpha2",
    "iso_alpha3",
    "iso639_3",
]

# --------------------------------------------------------------------------- SQL

RELEASES_SQL = (
    "SELECT a.code, r.release_id FROM ref.authority_release r "
    "JOIN ref.authority a ON a.authority_id = r.authority_id "
    "WHERE r.status = 'active' AND a.code = ANY(%s)"
)
# The concepts of a release, of the given types, that no entity covers yet.
CANDIDATES_SQL = (
    "SELECT c.concept_id FROM ref.external_concept c "
    "JOIN ref.external_concept_version v ON v.concept_id = c.concept_id AND v.release_id = %s "
    "WHERE c.concept_type = ANY(%s) AND NOT EXISTS (SELECT 1 FROM ref.entity_external_map m "
    "WHERE m.concept_id = c.concept_id AND m.valid_to IS NULL AND m.match_type = 'exact')"
)
COUNT_CANDIDATES_SQL = (
    "SELECT count(*) FROM ref.external_concept c "
    "JOIN ref.external_concept_version v ON v.concept_id = c.concept_id AND v.release_id = %s "
    "WHERE c.concept_type = ANY(%s) AND NOT EXISTS (SELECT 1 FROM ref.entity_external_map m "
    "WHERE m.concept_id = c.concept_id AND m.valid_to IS NULL AND m.match_type = 'exact')"
)
CROSSWALK_PAIRS_SQL = (
    "SELECT x.from_concept, x.to_concept, f.concept_type, t.concept_type "
    "FROM ref.concept_crosswalk x JOIN ref.external_concept f ON f.concept_id = x.from_concept "
    "JOIN ref.external_concept t ON t.concept_id = x.to_concept WHERE x.source_code = %s"
)
WITH_ENTITY_SQL = (
    "SELECT concept_id FROM ref.entity_external_map "
    "WHERE concept_id = ANY(%s::bigint[]) AND valid_to IS NULL AND match_type = 'exact'"
)

# Handler SQL. The temp tables live until the applier commits.
TODO_SQL = (
    "CREATE TEMP TABLE seed_todo ON COMMIT DROP AS "
    "SELECT row_number() OVER (ORDER BY c.concept_id) AS rn, c.concept_id "
    "FROM ref.external_concept c "
    "JOIN ref.external_concept_version v ON v.concept_id = c.concept_id AND v.release_id = %s "
    "WHERE c.concept_type = ANY(%s) AND c.concept_id <> ALL(%s::bigint[]) "
    "AND (%s::bigint[] IS NULL OR c.concept_id = ANY(%s::bigint[])) "
    "AND NOT EXISTS (SELECT 1 FROM ref.entity_external_map m "
    "WHERE m.concept_id = c.concept_id AND m.valid_to IS NULL AND m.match_type = 'exact')"
)
IDS_SQL = (
    "CREATE TEMP TABLE seed_ids ON COMMIT DROP AS "
    "SELECT row_number() OVER (ORDER BY id) AS rn, id FROM "
    "(SELECT generate_series(r.lo, r.hi) AS id FROM unnest(%s::bigint[], %s::bigint[]) "
    "AS r(lo, hi)) g"
)
# The permanent tables the statements above and below read. The ANALYZE of `run` needs the table
# owner: `std_app` does not own them (stdref/0001), so it runs on the admin connection.
ANALYZE_SQL = (
    "ANALYZE ref.external_concept, ref.external_concept_version, ref.entity_external_map, "
    "ref.concept_crosswalk, ref.entity, ref.entity_name, ref.entity_attribute, ref.entity_relation"
)
COUNT_SQL = "SELECT (SELECT count(*) FROM seed_todo), (SELECT count(*) FROM seed_ids)"
INSERT_ENTITY_SQL = (
    "INSERT INTO ref.entity (entity_id, entity_type, subtype, status, seed_concept_id, "
    "created_event_id) "
    "SELECT i.id, s.entity_type, COALESCE(s.subtype, v.content->'attributes'->>s.subtype_attr), "
    "CASE c.status WHEN 'active' THEN 'active' ELSE 'deprecated' END, t.concept_id, %s "
    "FROM seed_todo t JOIN seed_ids i USING (rn) "
    "JOIN ref.external_concept c ON c.concept_id = t.concept_id "
    "JOIN ref.external_concept_version v ON v.concept_id = t.concept_id AND v.release_id = %s "
    "JOIN unnest(%s::text[], %s::text[], %s::text[], %s::text[]) "
    "AS s(concept_type, entity_type, subtype, subtype_attr) ON s.concept_type = c.concept_type "
    "WHERE t.rn BETWEEN %s AND %s"
)
# Every concept this event covers, with its entity: its own (new) one, or the one it attaches to.
# `b` is the slice of STATEMENT_ROWS rows that the INSERT statements below take one at a time.
MAP_SQL = (
    "CREATE TEMP TABLE seed_map ON COMMIT DROP AS "
    "SELECT u.*, (row_number() OVER (ORDER BY u.concept_id) - 1) / %s AS b FROM ("
    "SELECT t.concept_id, i.id AS entity_id, true AS own, 'seed' AS via "
    "FROM seed_todo t JOIN seed_ids i USING (rn) "
    "UNION ALL "
    "SELECT a.concept_id, m.entity_id, false, a.via "
    "FROM unnest(%s::bigint[], %s::bigint[], %s::text[]) AS a(concept_id, end_concept, via) "
    "JOIN ref.entity_external_map m ON m.concept_id = a.end_concept "
    "AND m.valid_to IS NULL AND m.match_type = 'exact') u"
)
INSERT_MAP_SQL = (
    "INSERT INTO ref.entity_external_map (entity_id, concept_id, match_type, via, event_id) "
    "SELECT entity_id, concept_id, 'exact', via, %s FROM seed_map WHERE b = %s"
)
NAMES_SQL = (
    "SELECT m.entity_id, e.entity_type, m.concept_id, v.content->'names' FROM seed_map m "
    "JOIN ref.entity e ON e.entity_id = m.entity_id "
    "JOIN ref.external_concept_version v ON v.concept_id = m.concept_id AND v.release_id = %s "
    "ORDER BY m.concept_id"
)
NAMES_COPY = (
    "COPY ref.entity_name (entity_id, entity_type, name, norm_name, lang, name_type, "
    "source_kind, trusted, source_concept_id, source_release_id, event_id, translit_name) "
    "FROM STDIN"
)
# `std refdata seed --backfill-translit` (P2-S03): the keyset on name_id keeps a batch from being
# read twice and uses the primary key, so the run does not rescan the table.
TRANSLIT_TODO_SQL = (
    "SELECT name_id, name FROM ref.entity_name WHERE name_id > %s AND translit_name IS NULL "
    "ORDER BY name_id LIMIT %s"
)
TRANSLIT_SET_SQL = (
    "UPDATE ref.entity_name n SET translit_name = u.key "
    "FROM unnest(%s::bigint[], %s::text[]) AS u(name_id, key) WHERE n.name_id = u.name_id"
)
INSERT_ATTRIBUTES_SQL = (
    "INSERT INTO ref.entity_attribute (entity_id, key, value, source_concept_id) "
    "SELECT DISTINCT q.entity_id, q.key, q.value, q.concept_id FROM ("
    "SELECT m.entity_id, m.concept_id, a.key, "
    "jsonb_array_elements_text(CASE WHEN jsonb_typeof(a.value) = 'array' THEN a.value "
    "ELSE jsonb_build_array(a.value) END) AS value "
    "FROM seed_map m JOIN ref.external_concept_version v ON v.concept_id = m.concept_id "
    "AND v.release_id = %s CROSS JOIN LATERAL jsonb_each(v.content->'attributes') AS a(key, value) "
    "WHERE m.b = %s AND a.key = ANY(%s)) q WHERE q.value <> ''"
)
# `parent` links of the concepts that got their own entity: the concept's `parents` (same
# authority) and its `parent` relations to other authorities (Attach algorithm step 8).
INSERT_PARENTS_SQL = (
    "WITH links AS ("
    "SELECT m.entity_id, c.authority_id, p AS target FROM seed_map m "
    "JOIN ref.external_concept c ON c.concept_id = m.concept_id "
    "JOIN ref.external_concept_version v ON v.concept_id = m.concept_id AND v.release_id = %s "
    "CROSS JOIN LATERAL jsonb_array_elements_text(v.content->'parents') AS p "
    "WHERE m.own AND m.b = %s "
    "UNION ALL "
    "SELECT m.entity_id, ra.authority_id, rel->>'target_external_id' FROM seed_map m "
    "JOIN ref.external_concept_version v ON v.concept_id = m.concept_id AND v.release_id = %s "
    "CROSS JOIN LATERAL jsonb_array_elements(v.content->'relations') AS rel "
    "JOIN ref.authority ra ON ra.code = rel->>'target_authority' "
    "WHERE m.own AND m.b = %s AND rel->>'type' = 'parent') "
    "INSERT INTO ref.entity_relation (subject_id, relation_type, object_id, source_release_id, "
    "event_id) "
    "SELECT DISTINCT l.entity_id, 'parent', pm.entity_id, %s, %s FROM links l "
    "JOIN ref.external_concept pc ON pc.authority_id = l.authority_id "
    "AND pc.external_id = l.target "
    "JOIN ref.entity_external_map pm ON pm.concept_id = pc.concept_id "
    "AND pm.valid_to IS NULL AND pm.match_type = 'exact' "
    "WHERE pm.entity_id <> l.entity_id AND NOT EXISTS (SELECT 1 FROM ref.entity_relation r "
    "WHERE r.subject_id = l.entity_id AND r.object_id = pm.entity_id "
    "AND r.relation_type = 'parent' AND r.valid_to IS NULL)"
)
# `crosswalk` links (Attach algorithm step 5): for each crosswalk row of a concept with its own
# entity, one row per direction, once the other side has an entity too.
INSERT_LINKS_SQL = (
    "WITH pairs AS ("
    "SELECT from_concept AS a, to_concept AS b, source_code, source_release_id "
    "FROM ref.concept_crosswalk "
    "UNION ALL "
    "SELECT to_concept, from_concept, source_code, source_release_id FROM ref.concept_crosswalk), "
    "found AS (SELECT DISTINCT m.entity_id AS ea, mb.entity_id AS eb, p.source_code, "
    "p.source_release_id FROM seed_map m "
    "JOIN ref.external_concept c ON c.concept_id = m.concept_id AND c.concept_type = ANY(%s) "
    "JOIN pairs p ON p.a = m.concept_id "
    "JOIN ref.entity_external_map mb ON mb.concept_id = p.b AND mb.valid_to IS NULL "
    "AND mb.match_type = 'exact' WHERE m.own AND m.b = %s AND mb.entity_id <> m.entity_id) "
    "INSERT INTO ref.entity_relation (subject_id, relation_type, object_id, match_type, "
    "source_code, source_release_id, event_id) "
    "SELECT DISTINCT q.s, 'crosswalk', q.o, NULL, q.source_code, q.source_release_id, %s FROM ("
    "SELECT ea AS s, eb AS o, source_code, source_release_id FROM found "
    "UNION ALL SELECT eb, ea, source_code, source_release_id FROM found) q "
    "WHERE NOT EXISTS (SELECT 1 FROM ref.entity_relation r WHERE r.subject_id = q.s "
    "AND r.object_id = q.o AND r.relation_type = 'crosswalk' AND r.source_code = q.source_code "
    "AND r.valid_to IS NULL)"
)

# --------------------------------------------------------------------------- planning


def attachments(
    ref: psycopg.Connection[Any], release_id: int, types: list[str]
) -> dict[int, tuple[int, str]]:
    """{concept_id: (concept_id of the seed concept it attaches to, via)} for the concepts of the
    release with a 1:1 chain to a seed concept that already has an entity (Attach algorithm,
    steps 3 and 4). `via` is `crosswalk:<code>` for one hop and `chain:<code>+<code>...`."""
    found: dict[int, tuple[int, str]] = {}
    for start, (chain_types, codes) in CHAINS.items():
        if start not in types:
            continue
        starts = {r[0] for r in ref.execute(CANDIDATES_SQL, [release_id, [start]])}
        if not starts:
            continue
        hops = []
        for i, code in enumerate(codes):
            pairs = set()
            for a, b, type_a, type_b in ref.execute(CROSSWALK_PAIRS_SQL, [code]):
                if (type_a, type_b) == (chain_types[i], chain_types[i + 1]):
                    pairs.add((a, b))
                elif (type_b, type_a) == (chain_types[i], chain_types[i + 1]):
                    pairs.add((b, a))  # the file runs against the chain (ESCO to O*NET)
            hops.append(pairs)
        reached = {c: e for c, e in crosswalk.chain_attach(hops).items() if c in starts}
        with_entity = {r[0] for r in ref.execute(WITH_ENTITY_SQL, [list(reached.values())])}
        via = f"crosswalk:{codes[0]}" if len(codes) == 1 else "chain:" + "+".join(codes)
        found.update({c: (e, via) for c, e in reached.items() if e in with_entity})
    return found


def to_ranges(ids: list[int]) -> list[list[int]]:
    """Sorted IDs as inclusive `[first, last]` runs."""
    ranges: list[list[int]] = []
    for i in sorted(ids):
        if ranges and i == ranges[-1][1] + 1:
            ranges[-1][1] = i
        else:
            ranges.append([i, i])
    return ranges


def allocate(ref: psycopg.Connection[Any], n: int) -> list[list[int]]:
    """n entity IDs from `ref.entity_id_seq` (P0-S05), as a range list."""
    ranges: list[list[int]] = []
    while n > 0:
        chunk = events.allocate_entity_ids(ref, min(n, ID_CHUNK))
        n -= len(chunk)
        for first, last in to_ranges(chunk):
            if ranges and first == ranges[-1][1] + 1:
                ranges[-1][1] = last
            else:
                ranges.append([first, last])
    return ranges


def slices(n: int, size: int, first: int = 0) -> list[tuple[int, int]]:
    """The inclusive `(first, last)` runs of `size` that cover `first .. first + n - 1`."""
    return [(i, min(i + size - 1, first + n - 1)) for i in range(first, first + n, size)]


def seed_types(only: str | None) -> list[str]:
    return [t for t, row in SEED.items() if only in (None, row[0])]


# --------------------------------------------------------------------------- handler


def seed_release(ref: psycopg.Connection[Any], event_id: int, payload: dict[str, Any]) -> None:
    """Handler of `entity.seed`: give the payload's entity IDs, in order, to the concepts of the
    release that no entity covers, and write their entities, names, attributes and links. It uses
    the IDs of the payload and the state the event was planned on (events are applied in order)."""
    release_id, types = int(payload["release_id"]), list(payload["concept_types"])
    only = payload.get("concept_ids")  # P3-S04: seed only these concepts (None: every candidate)
    attach = attachments(ref, release_id, types)
    if only is not None:
        wanted = set(only)
        attach = {c: a for c, a in attach.items() if c in wanted}
    ranges = payload["id_ranges"]
    ref.execute(TODO_SQL, [release_id, types, list(attach), only, only])
    ref.execute(IDS_SQL, [[r[0] for r in ranges], [r[1] for r in ranges]])
    # Temp tables have no statistics (autovacuum never sees them): without ANALYZE the planner
    # joins them with the wrong plan, and one 250,000-row slice of the parent links took 8 minutes.
    ref.execute("ANALYZE seed_todo")
    ref.execute("ANALYZE seed_ids")
    ((todo, ids),) = ref.execute(COUNT_SQL).fetchall()
    if todo != ids:
        raise ValueError(
            f"event {event_id} lists {ids} entity IDs, but {todo} concepts of release "
            f"{release_id} have no entity. Fix: run `std refdata seed` again; do not edit events"
        )
    rows = list(SEED.items())
    for first, last in slices(todo, STATEMENT_ROWS, first=1):
        ref.execute(
            INSERT_ENTITY_SQL,
            [
                event_id,
                release_id,
                [t for t, _ in rows],
                [r[0] for _, r in rows],
                [r[1] for _, r in rows],
                [r[2] for _, r in rows],
                first,
                last,
            ],
        )
    ref.execute(
        MAP_SQL,
        [
            STATEMENT_ROWS,
            list(attach),
            [e for e, _ in attach.values()],
            [v for _, v in attach.values()],
        ],
    )
    ref.execute("ANALYZE seed_map")
    pieces = range(-(-(todo + len(attach)) // STATEMENT_ROWS))
    for b in pieces:
        ref.execute(INSERT_MAP_SQL, [event_id, b])
    write_names(ref, event_id, release_id)
    for b in pieces:
        ref.execute(INSERT_ATTRIBUTES_SQL, [release_id, b, ATTRIBUTE_KEYS])
    for b in pieces:
        ref.execute(INSERT_PARENTS_SQL, [release_id, b, release_id, b, release_id, event_id])
    for b in pieces:
        ref.execute(INSERT_LINKS_SQL, [LINKED, b, event_id])


def write_names(ref: psycopg.Connection[Any], event_id: int, release_id: int) -> None:
    """The names of the seeded concepts, with the name type and trust of their kind. The reading
    cursor stays open while COPY writes, so the names never all sit in memory."""
    with ref.cursor(name="seed_names") as cur:
        cur.execute(NAMES_SQL, [release_id])
        while batch := cur.fetchmany(BATCH):
            with ref.cursor() as out, out.copy(NAMES_COPY) as copy:
                for entity_id, entity_type, concept_id, names in batch:
                    seen = set()
                    for n in names:
                        trust = trust_of(n["kind"])
                        if trust is None:
                            raise ValueError(
                                f"unknown name kind {n['kind']!r}: add it to the trust table "
                                "after owner decision"
                            )
                        lang = n.get("lang") or None
                        norm = norm_value(n["text"])
                        if (norm, lang, n["kind"]) in seen:
                            continue  # D22: a name is stored once per entity
                        seen.add((norm, lang, n["kind"]))
                        copy.write_row(
                            (
                                entity_id,
                                entity_type,
                                n["text"],
                                norm,
                                lang,
                                trust[0],
                                n["kind"],
                                trust[1],
                                concept_id,
                                release_id,
                                event_id,
                                translit_key(n["text"]),
                            )
                        )


def backfill_translit_batch(ref: psycopg.Connection[Any], after: int, size: int) -> tuple[int, int]:
    """Give the next `size` names after `name_id` > `after` that have no translit key theirs.
    Returns the last `name_id` read and the number of names read (0: done). The caller commits."""
    rows = ref.execute(TRANSLIT_TODO_SQL, [after, size]).fetchall()
    if rows:
        ids = [name_id for name_id, _ in rows]
        ref.execute(TRANSLIT_SET_SQL, [ids, [translit_key(name) for _, name in rows]])
    return (rows[-1][0] if rows else after), len(rows)


def register() -> None:
    """Register the `entity.seed` handler (`std refdata seed`, `std events apply`)."""
    events.register_handler("entity.seed", seed_release)


# --------------------------------------------------------------------------- command


def run(settings: Settings, only: str | None = None) -> str:
    """`std refdata seed [--type T]`: seed every active release in `ORDER` that has concepts
    without an entity. Returns one line per release seeded."""
    from standard.refdata import stage  # lazy: stage imports this module for the trust table

    stage.register()
    types = seed_types(only)
    lines: list[str] = []
    ref_url = settings.std_ref_url.get_secret_value()
    admin_url = migrate.database_url(settings.std_admin_url.get_secret_value(), ref_url)
    with (
        psycopg.connect(ref_url) as ref,
        psycopg.connect(settings.std_work_url.get_secret_value()) as work,
        psycopg.connect(admin_url, autocommit=True) as admin,
    ):
        events.take_applier_lock(work, settings)
        # Stale statistics made the planner choose a nested loop: one release took 54 minutes
        # instead of seconds. Each earlier apply changes the tables, so analyze before each one.
        admin.execute(ANALYZE_SQL)
        stage.apply_until_done(ref, work, "std refdata seed")  # events a crash left behind
        releases: dict[str, int] = dict(ref.execute(RELEASES_SQL, [list(ORDER)]).fetchall())
        for authority in ORDER:
            if authority not in releases:
                continue
            release_id = releases[authority]
            admin.execute(ANALYZE_SQL)  # ANALYZE samples, so it stays cheap on big tables
            attach = attachments(ref, release_id, types)
            ((covered,),) = ref.execute(COUNT_CANDIDATES_SQL, [release_id, types]).fetchall()
            new = covered - len(attach)
            ref.commit()
            if not covered:
                continue
            ranges = allocate(ref, new)
            ref.commit()
            events.record(
                work,
                ACTOR,
                "entity.seed",
                "release",
                str(release_id),
                payload={
                    "authority": authority,
                    "release_id": release_id,
                    "concept_types": types,
                    "id_ranges": ranges,
                    "counts": {"entities": new, "attached": len(attach)},
                },
            )
            work.commit()
            stage.apply_until_done(ref, work, f"std refdata seed {authority}")
            lines.append(f"{authority}: {new} entities, {len(attach)} attached")
    return "\n".join(lines) or "nothing to seed"


def backfill_translit(settings: Settings) -> str:
    """`std refdata seed --backfill-translit`: fill `translit_name` of the names seeded before
    stdref/0009. One transaction per batch, so a stopped run continues where it stopped."""
    done, after = 0, 0
    with psycopg.connect(settings.std_ref_url.get_secret_value()) as ref:
        while True:
            after, n = backfill_translit_batch(ref, after, TRANSLIT_BATCH)
            ref.commit()
            if not n:
                return f"translit_name: {done} names filled"
            done += n
