"""P2-S03 fix round 1, tests that plant their data (red team REDTEAM.md round 1, F1 and F3).

X09 is F1 (a legal form that contains a lone "&"). X11-X13, X16 and X17 close the test gaps of F3
(a wrong `retrieve` passed every test): `retrieve` uses `org_key` for organizations, blocking works
for organizations, closed names are never retrieved, the partial trigram index on `translit_name`
exists and is the one the search can use, and a Cyrillic query reaches an entity only through
`translit_name`. The code was correct when these were written, so X11-X13, X16 and X17 may pass at
once; the mutation each one fails under is listed in evidence/P2-S03/TESTS_FAIL.md.

Same rules as `test_p2_s03_planted.py`: the empty `refdb`, planted entities in rolled-back
transactions (`p2_s03_world.sandbox`), expected values from the plan text, from pg_trgm's own
`similarity` and from the test's own calculation.
"""

from __future__ import annotations

import random
import uuid
from typing import Any

import pytest
from p2_s03_world import B1, ids_of, retrieve, sandbox
from support.containers import PgServer

PLAN = "30-phase-2.md P2-S03 (query key)"
CLOSED_SQL = (
    "INSERT INTO ref.entity_name (entity_id, entity_type, name, norm_name, name_type, "
    "source_kind, trusted, translit_name, valid_from, valid_to) "
    "VALUES (%s, %s, %s, %s, 'alias', 'p2s03', true, %s, now() - interval '2 day', "
    "now() - interval '1 day')"
)
ELF_SQL = (
    "INSERT INTO ref.legal_form (release_id, row_no, elf_code, country, lang, local_name, "
    "translit_name, abbreviations, status) VALUES (%s, %s, %s, %s, 'xx', %s, %s, %s, 'active')"
)


# --------------------------------------------------------------------------- X09 (F1)

# (name, forms, key). The plan: legal-form suffixes and prefixes from `ref.legal_form` are removed,
# "matched as whole tokens at the end or start of the name"; the form is what the table holds, so
# a form with a lone "&" ("GmbH & Co. KG", an ISO 20275 form) is stripped as one form. The key is
# the normalized name without the form.
AMPERSAND_CASES = [
    ("Acme GmbH & Co. KG", ["GmbH & Co. KG", "KG", "GmbH"], "acme"),  # the red team's RT-01d
    ("Acme GmbH & Co. KG", ["GmbH & Co. KG"], "acme"),  # RT-01d2, only the full form
    ("Nordwind Stiftung & Co. KG", ["Stiftung & Co. KG", "KG"], "nordwind"),  # another form
    ("Stiftung & Co. KG Nordwind", ["Stiftung & Co. KG"], "nordwind"),  # at the start
    ("Berg Handels / Verwaltungs AG", ["Handels / Verwaltungs AG", "AG"], "berg"),  # a slash
    ("Delta Sp. z o.o.", ["Sp. z o.o."], "delta"),  # punctuation inside a form, no lone sign
]


@pytest.mark.parametrize(
    ("value", "forms", "expected"),
    AMPERSAND_CASES,
    ids=["amp_all", "amp_only_full", "amp_other_form", "amp_prefix", "slash", "dots"],
)
def test_P2_S03_X09_a_legal_form_with_punctuation_signs_is_stripped_whole(
    value: str, forms: list[str], expected: str
) -> None:
    from standard.match.tier1 import org_key

    assert org_key(value, forms) == expected, f"{PLAN}: {value!r} with forms {forms}"


# --------------------------------------------------------------------------- helpers


def plant_forms(box: Any, rows: list[tuple[str, str, str, list[str]]]) -> None:
    """One active release of the ELF authority with the given forms (country, local name,
    transliterated name, abbreviations)."""
    authority = box.ref.execute(
        "SELECT authority_id FROM ref.authority WHERE code = 'gleif_elf'"
    ).fetchone()
    assert authority is not None, "authority gleif_elf is missing"
    release = box.ref.execute(
        "INSERT INTO ref.authority_release (authority_id, version, retrieved_at, local_path, "
        "sha256, status) VALUES (%s, 'p2s03-r1', now(), '/none', 'x', 'active') "
        "RETURNING release_id",
        [authority[0]],
    ).fetchone()
    assert release is not None
    for n, (country, local, translit, abbreviations) in enumerate(rows):
        box.ref.execute(
            ELF_SQL, [release[0], n, f"P2R1{n}", country, local, translit, abbreviations]
        )


def similarity(box: Any, a: str, b: str) -> float:
    row = box.ref.execute("SELECT similarity(%s, %s)", [a, b]).fetchone()
    assert row is not None
    return float(row[0])


def word(rng: random.Random) -> str:
    return "q" + "".join(rng.choices("abcdefghijklmnopqrstuvwxyz", k=8))


# --------------------------------------------------------------------------- X11 (F3a)

FORM = "gesellschaft mit beschraenkter haftung"  # a long form: the full query is far from the name


def test_P2_S03_X11_retrieve_searches_the_legal_form_key_of_an_organization(
    refdb: PgServer,
) -> None:
    rng = random.Random(uuid.uuid4().int)
    with sandbox(refdb) as box:
        # The legal form belongs to country XA only (the plan: the forms of the context country if
        # one is known, else of all countries).
        plant_forms(box, [("XA", FORM, FORM, ["GmbH"])])
        base_a, base_b, base_s = word(rng), word(rng), word(rng)
        org_a = box.entity("organization", [(base_a, True)], attributes={"country": "XA"})
        org_b = box.entity("organization", [(base_b, True)], attributes={"country": "XB"})
        skill = box.entity("skill", [(base_s, True)])  # only organizations have a legal-form key
        query = {b: f"{b} {FORM}" for b in (base_a, base_b, base_s)}
        # Control: the full query alone is below pg_trgm's default 0.3 to the bare name, so only the
        # key without the form can find it (the union of two keys).
        for b in query:
            assert similarity(box, b, query[b]) < 0.3, f"{b}: the full query is too similar"
            assert similarity(box, b, b) == 1.0
        in_a = ids_of(retrieve(box.ref, box.work, "organization", query[base_a],
                               context={"country": "XA"}))  # fmt: skip
        no_ctx_a = ids_of(retrieve(box.ref, box.work, "organization", query[base_a]))
        in_b = ids_of(retrieve(box.ref, box.work, "organization", query[base_b],
                               context={"country": "XB"}))  # fmt: skip
        no_ctx_b = ids_of(retrieve(box.ref, box.work, "organization", query[base_b]))
        as_skill = ids_of(retrieve(box.ref, box.work, "skill", query[base_s]))
    assert in_a == [org_a], f"context XA: the form of XA must be stripped, got {in_a}"
    assert no_ctx_a == [org_a], f"no context: the forms of all countries apply, got {no_ctx_a}"
    assert no_ctx_b == [org_b], f"no context: the XA form must strip the XB name, got {no_ctx_b}"
    assert in_b == [], f"context XB has no legal form of its own: {org_b} must not be found"
    assert as_skill == [], f"a skill is searched with its full name only, got {as_skill} ({skill})"


# --------------------------------------------------------------------------- X12 (F3b)


@pytest.mark.parametrize("entity_type", ["organization", "location"])
def test_P2_S03_X12_a_known_country_blocks_organizations_and_locations(
    refdb: PgServer, entity_type: str
) -> None:
    with sandbox(refdb) as box:
        q = box.unique()
        fr = box.entity(entity_type, [(q, True)], attributes={"country": "FR"})
        de = box.entity(entity_type, [(q, True)], attributes={"country": "DE"})
        none = box.entity(entity_type, [(q, True)])  # no country attribute at all
        skill_de = box.entity("skill", [(q, True)], attributes={"country": "DE"})
        in_fr = ids_of(retrieve(box.ref, box.work, entity_type, q, context={"country": "FR"}))
        in_de = ids_of(retrieve(box.ref, box.work, entity_type, q, context={"country": "DE"}))
        anywhere = ids_of(retrieve(box.ref, box.work, entity_type, q))
        skill_fr = ids_of(retrieve(box.ref, box.work, "skill", q, context={"country": "FR"}))
    assert in_fr == [fr], f"{entity_type} with country FR: only the FR entity, got {in_fr}"
    assert in_de == [de], f"{entity_type} with country DE: only the DE entity, got {in_de}"
    assert set(anywhere) == {fr, de, none}, f"without a country there is no filter: {anywhere}"
    assert skill_fr == [skill_de], "a type other than organization and location is never blocked"


# --------------------------------------------------------------------------- X13 (F3d)


@pytest.mark.parametrize("entity_type", ["skill", "organization", "location"])
def test_P2_S03_X13_closed_names_are_never_retrieved(refdb: PgServer, entity_type: str) -> None:
    from standard.norm import norm_value, translit_key

    with sandbox(refdb) as box:
        q = box.unique()
        open_name = box.entity(entity_type, [(q, True)])
        only_closed = box.entity(entity_type)
        box.ref.execute(CLOSED_SQL, [only_closed, entity_type, q, q, q])
        mixed = box.entity(entity_type, [(box.unique("zz other"), True)])
        box.ref.execute(CLOSED_SQL, [mixed, entity_type, q, q, q])
        # The transliteration search reads only current names too.
        cyrillic = norm_value("кварцлуг" + "".join(random.Random(q).choices("абвгдежз", k=4)))
        latin = translit_key(cyrillic)
        assert latin != cyrillic and latin.isascii(), (latin, cyrillic)
        current_tr = box.entity(entity_type, [(latin, True, None, latin)])
        closed_tr = box.entity(entity_type)
        box.ref.execute(CLOSED_SQL, [closed_tr, entity_type, latin, latin, latin])
        got = ids_of(retrieve(box.ref, box.work, entity_type, q))
        got_tr = ids_of(retrieve(box.ref, box.work, entity_type, cyrillic))
    assert got == [open_name], (
        f"{entity_type}: only the entity with a current name; closed names (valid_to set) of "
        f"{only_closed} and {mixed} must not match, got {got}"
    )
    assert got_tr == [current_tr], (
        f"{entity_type}: the transliteration search also skips closed names ({closed_tr}), "
        f"got {got_tr}"
    )


# --------------------------------------------------------------------------- X16 (F3e)

SCAN_SQL = (
    "EXPLAIN SELECT n.entity_id, n.name_id, similarity(n.translit_name, %(q)s) AS s "
    "FROM ref.entity_name n "
    "WHERE n.entity_type = 'skill' AND n.valid_to IS NULL AND n.translit_name %% %(q)s "
    "AND (n.scope_binding_id IS NULL OR n.scope_binding_id = %(binding)s)"
)
OTHER_INDEXES_SQL = (
    "SELECT indexname FROM pg_indexes WHERE schemaname = 'ref' AND tablename = 'entity_name' "
    "AND indexdef !~ 'USING gin' AND indexname NOT IN "
    "(SELECT conname FROM pg_constraint WHERE conrelid = 'ref.entity_name'::regclass)"
)
TRANSLIT_GIN_SQL = (
    "SELECT indexname, indexdef FROM pg_indexes WHERE schemaname = 'ref' "
    "AND tablename = 'entity_name' AND indexdef LIKE '%translit_name%'"
)


def test_P2_S03_X16_a_partial_gin_trigram_index_on_translit_name_serves_the_search(
    refdb: PgServer,
) -> None:
    from psycopg import sql

    with sandbox(refdb) as box:
        # The plan: "a partial GIN trigram index (WHERE valid_to IS NULL)" on translit_name.
        indexes = box.ref.execute(TRANSLIT_GIN_SQL).fetchall()
        assert len(indexes) == 1, f"expected one index on translit_name, found {indexes}"
        name, definition = indexes[0]
        assert "USING gin" in definition and "gin_trgm_ops" in definition, definition
        assert "valid_to IS NULL" in definition, f"the index must be partial: {definition}"
        # 3,000 current names with a key; the btree indexes of the table dropped (rolled back with
        # the sandbox) so that the planner can choose only between a scan and the GIN indexes, then
        # sequential scans switched off: the plan shows which trigram index the search can use.
        entity = box.entity("skill")
        box.ref.execute(
            "INSERT INTO ref.entity_name (entity_id, entity_type, name, norm_name, name_type, "
            "source_kind, trusted, translit_name) SELECT %s, 'skill', n, n, 'alias', 'p2s03', "
            "true, n FROM (SELECT 'p2s03 ' || md5(g::text) AS n FROM generate_series(1, 3000) g) s",
            [entity],
        )
        for (other,) in box.ref.execute(OTHER_INDEXES_SQL).fetchall():
            box.ref.execute(sql.SQL("DROP INDEX ref.{}").format(sql.Identifier(other)))
        box.ref.execute("ANALYZE ref.entity_name")
        box.ref.execute("SET LOCAL enable_seqscan = off")
        plan = "\n".join(
            r[0] for r in box.ref.execute(SCAN_SQL, {"q": "p2s03 abcdef", "binding": B1}).fetchall()
        )
    assert f"Bitmap Index Scan on {name}" in plan, f"the search cannot use {name}:\n{plan}"


# --------------------------------------------------------------------------- X17 (F3 T04 variant)


def test_P2_S03_X17_a_cyrillic_query_reaches_a_latin_only_entity_through_translit_name(
    refdb: PgServer,
) -> None:
    """The T04 case on planted data, without the Cyrillic alternate name that GeoNames gives
    Moscow: the planted location has one Latin name and no Cyrillic alias, so the main search
    (`norm_name`) cannot find it and only the transliteration key can."""
    from standard.norm import norm_value, translit_key

    rng = random.Random(uuid.uuid4().int)
    with sandbox(refdb) as box:
        cyrillic = norm_value("".join(rng.choices("абвгдезиклмнпрстуфх", k=9)))
        latin = translit_key(cyrillic)
        assert latin != cyrillic and latin.isascii(), (latin, cyrillic)
        assert similarity(box, latin, cyrillic) == 0.0, "the Latin name shares a trigram with it"
        target = box.entity(
            "location", [(latin, True, None, latin)], attributes={"country": "RU"}
        )  # one Latin name, no Cyrillic alias
        wrong_country = box.entity(
            "location", [(latin, True, None, latin)], attributes={"country": "DE"}
        )
        other = "zz " + word(rng)
        unrelated = box.entity("location", [(other, True, None, other)])
        with_ctx = ids_of(retrieve(box.ref, box.work, "location", cyrillic,
                                   context={"country": "RU"}))  # fmt: skip
        no_ctx = ids_of(retrieve(box.ref, box.work, "location", cyrillic))
    assert with_ctx == [target], f"Cyrillic {cyrillic!r} with country RU must find {latin!r}"
    assert set(no_ctx) == {target, wrong_country}, f"without a country: {no_ctx}"
    assert unrelated not in no_ctx
