"""Shared helpers of the P0-S13 contract tests (10-phase-0.md P0-S13: seeding, attach, links,
trust).

`std refdata seed` is driven in a subprocess (03 §1.1) against a freshly migrated stdref and the
test's own work database; outcomes are read with the test's own SQL as `std_admin` (D1). Two kinds
of data are used:

- the **world** (`world_context`): real small releases (hard links into `STD_DATA_DIR`, 03 §9:
  ISCO-08,
  ISIC Rev.4 and Rev.5, NAICS 2022, CIP 2020, ISO 639-3) and generated releases in the real
  formats of the earlier steps (ESCO, GeoNames, GLEIF, ROR, CPE, linguist, Wikidata, the
  vocabulary), loaded by `std refdata load` and seeded once. The generated releases fix every name
  kind and every case the checks need; the real ones give true crosswalks.
- the **full data** (T02, T03), through the locked `refdb_loaded` fixture.

Nothing here imports `standard.*`. Expected values come from the plan text, the decisions and the
test's own calculation from the loaded rows (L2): the trust table below is the test's own copy of
the table in 10-phase-0.md P0-S13 (#115, #125).
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import shutil
import subprocess
import uuid
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from random import Random
from typing import Any

import psycopg
from contract.p0_s07.p0_s07_refdata import (
    fresh_stdref,
    load_first,
    out,
    write_sums_and_manifest,
)
from contract.p0_s08.p0_s08_refdata import (
    ESCO_HEADERS,
    esco_rows,
    isco08_codes,
    link_release,
    write_esco_release,
)
from contract.p0_s09.p0_s09_refdata import (
    gleif_records,
    gleif_relationships,
    ror_records_generated,
    write_gleif_release,
    write_psl_release,
    write_ror_release,
)
from contract.p0_s10.p0_s10_refdata import write_geonames_release
from contract.p0_s11.p0_s11_refdata import write_cpe_release, write_linguist_release
from contract.p0_s12.p0_s12_refdata import (
    approve_or_fail,
    gen_items,
    gen_vocab,
    vocab_load,
    write_vocab,
    write_wikidata_release,
)
from psycopg import sql
from support import gen
from support.cli import run_std
from support.containers import PgServer, WorkDb, release_dir, write_env

# --------------------------------------------------------------------------- the plan's tables

# 10-phase-0.md P0-S13, Trust table (#115, #125): source kind -> (name_type, trusted). The test's
# own copy, written from the plan text. "(and any `gleif_translit_*` of a legal name)" is
# TRANSLIT_PREFIX; "alias / former" of the GeoNames colloquial and historic kinds is read in the
# order of the two kind names.
TRUST: dict[str, tuple[str, bool]] = {
    "esco_preferred": ("common", True),
    "esco_alt": ("alias", True),
    "esco_hidden": ("alias", False),
    "isco_title": ("common", True),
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
    "wikidata_label": ("alias", False),
    "wikidata_alias": ("alias", False),
    "vocab_label": ("common", True),
    "vocab_alias": ("alias", True),
}
TRANSLIT_PREFIX = "gleif_translit_"


def trust_of(kind: str) -> tuple[str, bool] | None:
    if kind.startswith(TRANSLIT_PREFIX):
        return ("legal", True)
    return TRUST.get(kind)


# 10-phase-0.md P0-S13, Seed table (#113): concept_type -> (entity type, subtype or None when the
# plan says "per authority" or gives none). `geonames_feature`'s subtype is its feature code.
SEED_TYPES: dict[str, tuple[str, str | None]] = {
    "esco_skill": ("skill", "esco_skill"),
    "esco_occupation": ("occupation", "esco_occupation"),
    "isco_group": ("occupation", "isco_group"),
    "onet_occupation": ("occupation", "onet_occupation"),
    "cip_code": ("field_of_study", "cip"),
    "iscedf_field": ("field_of_study", "iscedf"),
    "isic5_code": ("industry", None),
    "isic4_code": ("industry", None),
    "nace2_code": ("industry", None),
    "nace21_code": ("industry", None),
    "naics2022_code": ("industry", None),
    "naics2017_code": ("industry", None),
    "gleif_lei": ("organization", "legal_entity"),
    "ror_org": ("organization", "institution"),
    "linguist_language": ("technology", None),
    "cpe_product": ("technology", None),
    "onet_software": ("technology", None),
    "geonames_feature": ("location", None),
    "geonames_country": ("country", None),
    "iso639_3_language": ("language", None),
    "seniority": ("seniority", None),
    "job_function": ("job_function", None),
}

# 10-phase-0.md P0-S13, Attach algorithm, "Chains considered": the concept types along the chain
# and the crosswalk `source_code` of each hop, in the direction of the chain.
CHAINS: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "isic4_code": (("isic4_code", "isic5_code"), ("isic4_isic5",)),
    "nace2_code": (("nace2_code", "isic4_code", "isic5_code"), ("nace2_isic4", "isic4_isic5")),
    "naics2022_code": (
        ("naics2022_code", "naics2017_code", "isic4_code", "isic5_code"),
        ("naics2022_naics2017", "naics2017_isic4", "isic4_isic5"),
    ),
}

# The allowed `entity_attribute.key` values (0001_core.sql), which no concept attribute of another
# name may reach.
ATTRIBUTE_KEYS = (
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
)

# The real releases of the world: STD_DATA_DIR/releases/<source>/<version> (03 §9;
# reference-data-setup.md §4.3 to §4.10).
REAL_RELEASES = {
    "isco08": "08-2021",
    "isic4": "4",
    "isic5": "5",
    "naics2022": "2022",
    "cip2020": "2020",
    "iso639_3": "2026-07-22",
}

# --------------------------------------------------------------------------- SQL

COUNT_SQL = {
    "entity": "SELECT count(*) FROM ref.entity",
    "entity_name": "SELECT count(*) FROM ref.entity_name",
    "entity_external_map": "SELECT count(*) FROM ref.entity_external_map",
    "entity_relation": "SELECT count(*) FROM ref.entity_relation",
    "entity_attribute": "SELECT count(*) FROM ref.entity_attribute",
}

CONCEPTS_SQL = (
    "SELECT c.concept_id, c.external_id, c.concept_type, a.code, v.content "
    "FROM ref.external_concept c JOIN ref.authority a ON a.authority_id = c.authority_id "
    "JOIN ref.external_concept_version v ON v.concept_id = c.concept_id"
)
MAPS_SQL = (
    "SELECT m.concept_id, m.entity_id, m.via, e.entity_type, e.subtype, e.seed_concept_id "
    "FROM ref.entity_external_map m JOIN ref.entity e ON e.entity_id = m.entity_id "
    "WHERE m.valid_to IS NULL AND m.match_type = 'exact'"
)
CROSSWALK_SQL = (
    "SELECT x.from_concept, x.to_concept, f.concept_type, t.concept_type "
    "FROM ref.concept_crosswalk x JOIN ref.external_concept f ON f.concept_id = x.from_concept "
    "JOIN ref.external_concept t ON t.concept_id = x.to_concept WHERE x.source_code = %s"
)


def query(ref_url: str, text: str, params: list[Any] | None = None) -> list[tuple[Any, ...]]:
    with psycopg.connect(ref_url, autocommit=True) as conn:
        return conn.execute(
            text, params
        ).fetchall()  # params None: a bare % (LIKE) is not a placeholder


def table_counts(ref_url: str) -> dict[str, int]:
    with psycopg.connect(ref_url, autocommit=True) as conn:
        return {t: conn.execute(q).fetchone()[0] for t, q in COUNT_SQL.items()}  # type: ignore[index]


def seed_events(work: WorkDb) -> list[tuple[int, int, dict[str, Any]]]:
    """(event_id, release_id, payload) of every `entity.seed` event, oldest first. Release events
    have `subject_kind = 'release'` and `subject_id` = the `release_id` (#196)."""
    text = (
        "SELECT event_id, subject_kind, subject_id, payload FROM work.decision_event "
        "WHERE action = 'entity.seed' ORDER BY event_id"
    )
    with psycopg.connect(work.admin_url(), autocommit=True) as conn:
        rows = conn.execute(text).fetchall()
    return [(r[0], int(r[2]), r[3]) for r in rows]


def expand_ranges(ranges: list[list[int]]) -> list[int]:
    """The entity IDs of an `entity.seed` payload's `id_ranges`: inclusive `[first, last]` pairs
    (10-phase-0.md P0-S13: "the full list of IDs as a range list")."""
    ids: list[int] = []
    for first, last in ranges:
        assert first <= last, f"range [{first}, {last}] is empty or reversed"
        ids.extend(range(first, last + 1))
    return ids


# --------------------------------------------------------------------------- the test's own graph


def partner(edges: set[tuple[Any, Any]], node: Any, side: int) -> Any | None:
    """The one neighbour of `node` (on `side` 0 = left, 1 = right) when `node` and that neighbour
    both have degree 1 in the bipartite graph `edges`: the plan's "1:1 within that crosswalk
    file" (#112), written naively."""
    mine = [e for e in edges if e[side] == node]
    if len(mine) != 1:
        return None
    other = mine[0][1 - side]
    return other if sum(1 for e in edges if e[1 - side] == other) == 1 else None


def expected_attach(
    start_type: str, concepts: dict[int, str], crosswalks: dict[str, set[tuple[int, int]]]
) -> dict[int, tuple[int, str]]:
    """concept_id -> (seed concept_id, expected `via`) for every concept of `start_type` whose
    chain (CHAINS) is 1:1 at every hop, from the rows of `ref.concept_crosswalk` (#124)."""
    types, codes = CHAINS[start_type]
    found: dict[int, tuple[int, str]] = {}
    for cid, ctype in concepts.items():
        if ctype != start_type:
            continue
        node: int | None = cid
        for code in codes:
            node = partner(crosswalks[code], node, 0)
            if node is None:
                break
        if node is not None:
            via = f"crosswalk:{codes[0]}" if len(codes) == 1 else "chain:" + "+".join(codes)
            found[cid] = (node, via)
    assert types[-1] == "isic5_code"
    return found


def oriented_crosswalks(ref_url: str, start_type: str) -> dict[str, set[tuple[int, int]]]:
    """The crosswalk rows of each hop of the chain of `start_type`, each pair oriented along the
    chain: the concept of the earlier type first."""
    types, codes = CHAINS[start_type]
    out_: dict[str, set[tuple[int, int]]] = {}
    for i, code in enumerate(codes):
        pairs: set[tuple[int, int]] = set()
        for a, b, ta, tb in query(ref_url, CROSSWALK_SQL, [code]):
            if (ta, tb) == (types[i], types[i + 1]):
                pairs.add((a, b))
            elif (tb, ta) == (types[i], types[i + 1]):
                pairs.add((b, a))
        out_[code] = pairs
    return out_


# --------------------------------------------------------------------------- the world


@dataclass
class World:
    env: Path
    ref_url: str = field(repr=False)  # holds the admin password: never in a traceback
    work: WorkDb
    data_dir: Path
    first_seed: subprocess.CompletedProcess[str]
    counts_after_first: dict[str, int]
    generated: dict[str, Any] = field(default_factory=dict)


@contextlib.contextmanager
def work_database(refdb: PgServer, folder: Path) -> Iterator[WorkDb]:
    """A fresh migrated `stdwork_<rand>` database that outlives one test (the module's world)."""
    name = f"stdwork_{uuid.uuid4().hex[:12]}"
    ident = sql.Identifier(name)
    with psycopg.connect(refdb.admin_url("postgres"), autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE DATABASE {} OWNER std_admin").format(ident))
    try:
        with psycopg.connect(refdb.admin_url("postgres"), autocommit=True) as conn:
            conn.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(ident))
            conn.execute(
                sql.SQL("GRANT CONNECT, TEMPORARY ON DATABASE {} TO std_app").format(ident)
            )
        with psycopg.connect(refdb.admin_url(name), autocommit=True) as conn:
            conn.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
            conn.execute("CREATE EXTENSION IF NOT EXISTS btree_gist")
        env = write_env(folder / "work-db-env", refdb=refdb, work_db=name)
        r = run_std(["db", "migrate", "--target", "stdwork"], env)
        assert r.returncode == 0, f"`std db migrate --target stdwork` on {name}:\n{out(r)[-2000:]}"
        yield WorkDb(name, refdb)
    finally:
        with psycopg.connect(refdb.admin_url("postgres"), autocommit=True) as conn:
            conn.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(ident))


def seed(env: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return run_std(["refdata", "seed", *args], env)


def seed_ok(env: Path, *args: str) -> subprocess.CompletedProcess[str]:
    r = seed(env, *args)
    assert r.returncode == 0, (
        f"`std refdata seed {' '.join(args)}` exited {r.returncode}:\n{out(r)[-3000:]}"
    )
    return r


def sha256_of(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@contextlib.contextmanager
def world_context(refdb: PgServer, folder: Path) -> Iterator[World]:
    """Load the world's releases into a fresh stdref, seed once, and yield it."""
    r = gen.rng("P0-S13/world")
    data_dir = folder / "data"
    for source, version in REAL_RELEASES.items():
        link_release(release_dir(source, version), data_dir, source, version)

    isco = sorted(
        c for c in isco08_codes(release_dir("isco08", REAL_RELEASES["isco08"])) if len(c) == 4
    )
    esco_version = "1.2.1-s13"
    write_esco_release(
        data_dir,
        esco_version,
        {k: list(h) for k, h in ESCO_HEADERS.items()},
        {kind: esco_rows(r, kind, isco) for kind in ESCO_HEADERS},
    )
    geonames_version = "2026-11-05-s13"
    geonames = write_geonames_release(data_dir, geonames_version, r)
    gleif_version, ror_version = "2026-11-08-s13", "2.14-s13"
    gleif_gen = gleif_records(r, 16)
    write_gleif_release(data_dir, gleif_version, gleif_gen, gleif_relationships(r, gleif_gen))
    write_ror_release(data_dir, ror_version, ror_records_generated(r, 9))
    write_psl_release(data_dir, "2026-11-08-s13")  # the ROR loader's offline tldextract
    cpe_version = "2026-11-08-s13"
    write_cpe_release(data_dir, cpe_version, r)
    write_linguist_release(data_dir, cpe_version, r)
    wikidata_version = "2026-11-08-s13"
    items = gen_items(r, 8)
    write_wikidata_release(data_dir, wikidata_version, items)

    with (
        work_database(refdb, folder) as work,
        fresh_stdref(refdb, work, folder / "env", data_dir) as (env, ref_url),
    ):
        for source, version in (
            *REAL_RELEASES.items(),
            ("esco", esco_version),
            ("geonames", geonames_version),
            ("gleif", gleif_version),
            ("ror", ror_version),
            ("cpe", cpe_version),
            ("linguist", cpe_version),
            ("wikidata", wikidata_version),
        ):
            load_first(env, ref_url, source, version)
        vocab = write_vocab(folder / "vocab" / "list.yaml", gen_vocab(r, 6))
        approve_or_fail(env, work, vocab, sha256_of(vocab), f"test-owner-{r.getrandbits(24):06x}")
        v = vocab_load(env, vocab)
        assert v.returncode == 0, f"`std vocab load` exited {v.returncode}:\n{out(v)[-2000:]}"
        first = seed(env)
        counts = table_counts(ref_url) if first.returncode == 0 else {}
        yield World(
            env, ref_url, work, data_dir, first, counts, {"geonames": geonames, "items": items}
        )


def assert_seeded(w: World) -> None:
    """The first `std refdata seed` of the world exited 0 (every test of the world needs it)."""
    assert w.first_seed.returncode == 0, (
        f"`std refdata seed` exited {w.first_seed.returncode}:\n{out(w.first_seed)[-3000:]}"
    )


# --------------------------------------------------------------------------- T09: a broken hop


def isic_correspondence_cells(xlsx: Path) -> tuple[list[list[Any]], int, int]:
    """(all rows of the first sheet, index of the Rev.4 column, index of the Rev.5 column) of
    `ISIC_Rev4_to_ISIC_Rev5_Correspondence_Table-17Jan2025.xlsx`, columns found by header text."""
    import openpyxl

    wb = openpyxl.load_workbook(xlsx, read_only=True, data_only=True)
    rows = [list(r) for r in wb.worksheets[0].iter_rows(values_only=True)]
    wb.close()
    header = [str(c).strip() if c is not None else "" for c in rows[0]]
    return rows, header.index("ISIC Rev. 4 Code"), header.index("ISIC Rev. 5 Code")


def break_one_hop(folder: Path, data_dir: Path, r: Random) -> tuple[str, str]:
    """A copy of the real `isic5` release whose correspondence table has one Rev.4 class turned
    from 1:1 into 1:2 (a generated n:m hop, T09). Returns (Rev.4 code, its original Rev.5 code),
    both as the loader writes them (4 characters, leading zeros restored)."""
    import openpyxl

    src = release_dir("isic5", REAL_RELEASES["isic5"])
    dest = data_dir / "releases" / "isic5" / "5-broken"
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(src, dest)  # a real copy: the hard-linked original is never written to
    path = dest / "ISIC_Rev4_to_ISIC_Rev5_Correspondence_Table-17Jan2025.xlsx"
    rows, c4, c5 = isic_correspondence_cells(path)
    data = [
        (i, row)
        for i, row in enumerate(rows[1:], start=1)
        if row[c4] is not None and row[c5] is not None
    ]
    left = Counter(str(row[c4]).strip() for _, row in data)
    right = Counter(str(row[c5]).strip() for _, row in data)
    ones = [
        (i, row)
        for i, row in data
        if left[str(row[c4]).strip()] == 1 and right[str(row[c5]).strip()] == 1
    ]
    assert ones, "the real correspondence table has no 1:1 pair to break"
    _, row = ones[r.randrange(len(ones))]
    other = next(x for _, x in data if str(x[c5]).strip() != str(row[c5]).strip())
    extra = list(row)
    extra[c5] = other[c5]
    wb = openpyxl.load_workbook(path)
    wb.worksheets[0].append(extra)
    wb.save(path)
    wb.close()
    write_sums_and_manifest(dest, "isic5", "5-broken")
    return str(row[c4]).strip().zfill(4), str(row[c5]).strip().zfill(4)


def concept_id(ref_url: str, authority: str, external_id: str) -> int:
    rows = query(
        ref_url,
        "SELECT c.concept_id FROM ref.external_concept c "
        "JOIN ref.authority a ON a.authority_id = c.authority_id "
        "WHERE a.code = %s AND c.external_id = %s",
        [authority, external_id],
    )
    assert len(rows) == 1, f"{authority} {external_id}: {len(rows)} concepts, expected 1"
    return int(rows[0][0])


def dump(obj: Any) -> str:
    return json.dumps(obj, default=str)[:2000]
