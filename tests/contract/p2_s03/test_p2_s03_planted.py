"""P2-S03 contract test T06 and the rules of the step that the full data cannot show
(30-phase-2.md P2-S03).

They run on the empty `refdb` (no reference data loaded): the test plants entities, names,
rejections and values with its own SQL in rolled-back transactions (`p2_s03_world.sandbox`), so
every candidate is a planted entity and the expected sets are exact. The names contain a random
hex word, so nothing else can match them. Planted entities are of type `skill`: no blocking, no
organization key. Expected scores come from pg_trgm's own `similarity` (the test's SQL).
"""

from __future__ import annotations

import random
import string

from p2_s03_world import B1, B2, LIMIT, SEED, ids_of, retrieve, sandbox
from support.containers import PgServer

TYPE = "skill"
SIMILARITY_SQL = "SELECT similarity(%s, %s)"


# --------------------------------------------------------------------------- T06


def test_P2_S03_T06_other_bindings_and_rejected_candidates_never_appear(refdb: PgServer) -> None:
    with sandbox(refdb) as box:
        q = box.unique()
        glob = box.entity(TYPE, [(q, True)])
        own = box.entity(TYPE, [(q, True, B1)])  # scoped to the binding asked
        other = box.entity(TYPE, [(q, True, B2)])  # scoped to another binding
        other_fuzzy = box.entity(TYPE, [(q[:-1], True, B2)])  # a near spelling, other binding
        rejected = box.entity(TYPE, [(q, True)])
        box.reject(q, TYPE, rejected)
        rejected_here = box.entity(TYPE, [(q, True)])
        box.reject(q, TYPE, rejected_here, binding_id=B1)

        got_b1 = ids_of(retrieve(box.ref, box.work, TYPE, q, binding_id=B1))
        got_b2 = ids_of(retrieve(box.ref, box.work, TYPE, q, binding_id=B2))

    assert set(got_b1) == {glob, own}, (
        f"binding {B1}: expected the global and the own scoped entity {sorted({glob, own})}, got "
        f"{sorted(got_b1)}; scoped to {B2}: {other}, {other_fuzzy}; rejected: {rejected}, "
        f"{rejected_here}"
    )
    # Control: the other binding sees its own scoped names (so the scope filter is what hid them
    # from B1) and not B1's; a global rejection holds for it too.
    assert {glob, other, other_fuzzy} <= set(got_b2), f"binding {B2} lost its own scoped names"
    assert not {own, rejected} & set(got_b2), f"binding {B2} got {sorted(got_b2)}"


# --------------------------------------------------------------------------- X02


def test_P2_S03_X02_one_candidate_per_entity_best_first_at_most_fifty_saved(
    refdb: PgServer,
) -> None:
    rng = random.Random(SEED)
    print(f"P2-S03 X02 seed={SEED}")  # L6
    with sandbox(refdb) as box:
        q = box.unique()
        # Two entities at similarity 1: one with two names (the best name must count once), one
        # with only an untrusted name (tier 1 is candidate search, #115).
        twice = box.entity(TYPE, [(q + " zzzz", True), (q, True)])
        untrusted = box.entity(TYPE, [(q, False)])
        # 56 more, each with a name that shares most trigrams (every one above the default 0.3).
        others = [
            box.entity(TYPE, [(q + " " + "".join(rng.choices(string.ascii_lowercase, k=k)), True)])
            for k in [1 + i % 6 for i in range(56)]
        ]
        best = {
            int(e): float(score)
            for e, score in box.ref.execute(
                "SELECT entity_id, max(similarity(norm_name, %s)) FROM ref.entity_name "
                "WHERE entity_id = ANY(%s) GROUP BY entity_id",
                [q, [twice, untrusted, *others]],
            ).fetchall()
        }
        value_id = box.value(TYPE, q)  # the value the output is saved for
        twice_name = box.name_id(twice, q)
        from standard.match.tier1 import save_retrieved  # after the plants: a missing module fails

        got = retrieve(box.ref, box.work, TYPE, q)
        save_retrieved(box.work, value_id, "fp-p2s03", got)
        saved = box.work.execute(
            "SELECT stage, candidates FROM work.candidate_set WHERE value_id = %s AND "
            "ref_fingerprint = 'fp-p2s03'",
            [value_id],
        ).fetchall()

    ids = ids_of(got)
    assert len(ids) == len(set(ids)) == LIMIT, f"expected {LIMIT} distinct entities, got {len(ids)}"
    assert twice in ids and untrusted in ids, "the exact-name entities must be in the top 50"
    scores = [float(c["lexical"]) for c in got]
    assert scores == sorted(scores, reverse=True), f"not ordered by score: {scores[:8]}"
    for c in got:  # the score is the entity's best name similarity
        assert abs(float(c["lexical"]) - best[int(c["entity_id"])]) < 1e-6, c
    by_entity = {int(c["entity_id"]): c for c in got}
    assert by_entity[twice]["name_id"] == twice_name, "the best name of the entity is kept"
    omitted = [best[e] for e in best if e not in by_entity]
    assert omitted and max(omitted) <= min(scores) + 1e-6, "a better entity was left out"
    assert [(s, [int(c["entity_id"]) for c in cs]) for s, cs in saved] == [("retrieved", ids)]


# --------------------------------------------------------------------------- X03


def test_P2_S03_X03_the_policy_threshold_sets_pg_trgm_similarity(refdb: PgServer) -> None:
    with sandbox(refdb) as box:
        q = box.unique()
        near = q[:-3] + "xyz"
        entity = box.entity(TYPE, [(near, True)])
        score = float(box.ref.execute(SIMILARITY_SQL, [near, q]).fetchone()[0])  # type: ignore[index]
        assert 0.4 < score < 0.9, f"the planted pair has similarity {score}, expected 0.4 to 0.9"
        below = ids_of(retrieve(box.ref, box.work, TYPE, q, threshold=score - 0.05))
        above = ids_of(retrieve(box.ref, box.work, TYPE, q, threshold=score + 0.05))
        default = ids_of(retrieve(box.ref, box.work, TYPE, q, threshold=None))
    assert entity in below, f"threshold {score - 0.05:.2f} (below similarity {score:.2f}) lost it"
    assert entity not in above, (
        f"threshold {score + 0.05:.2f} (above similarity {score:.2f}) kept it"
    )
    assert entity in default, "a NULL threshold uses the pg_trgm default 0.3"


# --------------------------------------------------------------------------- X04


def test_P2_S03_X04_the_transliteration_key_finds_the_latin_spelling(refdb: PgServer) -> None:
    from standard.norm import norm_value, translit_key

    with sandbox(refdb) as box:
        cyrillic = norm_value("Кварцлуг")
        latin = translit_key(cyrillic)  # the Latin key of the Cyrillic query
        assert latin != cyrillic and latin.isascii(), (latin, cyrillic)
        # Cyrillic-named entity: found by the main search. Latin-named entity: no trigram in
        # common with the Cyrillic query, found only through `translit_name`.
        in_cyrillic = box.entity(TYPE, [(cyrillic, True, None, latin)])
        in_latin = box.entity(TYPE, [(latin, True, None, latin)])
        other = box.unique("zz other")
        unrelated = box.entity(TYPE, [(other, True, None, other)])
        got = ids_of(retrieve(box.ref, box.work, TYPE, cyrillic))
    assert in_cyrillic in got, "the entity with the Cyrillic name is missing"
    assert in_latin in got, (
        f"the entity named {latin!r} is missing: the translit key is not searched"
    )
    assert unrelated not in got
