"""P1-S11 contract test T04 (M): the replacement name over generated entity name sets
(20-phase-1.md P1-S11, "Replacement name").

The rule picks, in order, the first rule that yields exactly one name; no name (none, or more
than one at the deciding rule) keeps the original value, counted as
`inplace_skipped_no_unique_english`. Per entity type:

- organization: the current `legal` name of kind `gleif_legal`, else the `ror_display` name;
- technology: the `linguist_name`, else the `onet_software_name`;
- all other types (here `skill`): a trusted `common` name with `lang` `en-US`, else with `en`.

The test generates entities with 0, 1 or 2 names at each rule and decoys that no rule may take
(untrusted, `en-GB`, other languages, aliases, former names, other kinds), runs the CLI, and
compares every row with `chosen`, its own implementation of the plan's table over the planted
names. The generator leaves out the sets where a rule with 2 names is followed by a rule with
exactly 1 (the plan's text reads both ways there; progress.md, open question 1).
"""

from __future__ import annotations

import random
from collections.abc import Callable
from pathlib import Path

import pytest
from p1_s04_world import noise
from p1_s11_world import Nm, assert_rows, entities, exact, expected_rows, world
from support.containers import PgServer, WorkDb

Pred = Callable[[Nm], bool]

RULES: dict[str, list[Pred]] = {
    "organization": [
        lambda n: n.name_type == "legal" and n.source_kind == "gleif_legal",
        lambda n: n.source_kind == "ror_display",
    ],
    "technology": [
        lambda n: n.source_kind == "linguist_name",
        lambda n: n.source_kind == "onet_software_name",
    ],
    "skill": [
        lambda n: n.name_type == "common" and n.trusted and n.lang == "en-US",
        lambda n: n.name_type == "common" and n.trusted and n.lang == "en",
    ],
}
# (name_type, source_kind, trusted, lang or None for "any") of the names the two rules take.
KINDS: dict[str, list[tuple[str, str, bool, str | None]]] = {
    "organization": [
        ("legal", "gleif_legal", True, "fr"),
        ("common", "ror_display", True, "en"),
    ],
    "technology": [
        ("common", "linguist_name", True, "en"),
        ("common", "onet_software_name", True, "en"),
    ],
    "skill": [
        ("common", "esco_preferred", True, "en-US"),
        ("common", "esco_preferred", True, "en"),
    ],
}
DECOYS: dict[str, list[tuple[str, str, bool, str | None]]] = {
    "organization": [
        ("legal", "gleif_ALTERNATIVE_LANGUAGE_LEGAL_NAME", True, "en"),
        ("common", "ror_label", True, "en"),
        ("common", "vocab_label", True, "en-US"),
        ("alias", "ror_alias", True, "en"),
        ("abbreviation", "ror_acronym", False, "en"),
        ("former", "gleif_PREVIOUS_LEGAL_NAME", False, "en"),
    ],
    "technology": [
        ("alias", "linguist_alias", True, "en"),
        ("alias", "cpe_derived_title", False, "en"),
        ("common", "esco_preferred", True, "en-US"),
        ("common", "vocab_label", True, "en"),
    ],
    "skill": [
        ("common", "esco_preferred", True, "en-GB"),
        ("common", "esco_preferred", False, "en-US"),
        ("common", "esco_preferred", False, "en"),
        ("common", "esco_preferred", True, "de"),
        ("common", "esco_preferred", True, None),
        ("alias", "esco_alt", True, "en-US"),
        ("alias", "esco_alt", True, "en"),
        ("short", "onet_short_title", True, "en"),
    ],
}


def chosen(entity_type: str, names: list[Nm]) -> str | None:
    """The plan's table: the first rule that yields exactly one current name; else None."""
    for rule in RULES[entity_type]:
        found = [n.name for n in names if not n.closed and rule(n)]
        if len(found) == 1:
            return found[0]
    return None


def name_set(
    rng: random.Random, entity_type: str, counts: tuple[int, int], words: list[str]
) -> list[Nm]:
    """`counts[i]` current names of the kind of rule `i`, a closed name of the first rule's kind
    sometimes, and 0 to 3 decoys; every name text is unique."""
    names: list[Nm] = []

    def fresh(kind: tuple[str, str, bool, str | None], closed: bool = False) -> Nm:
        name_type, source_kind, trusted, lang = kind
        return Nm(f"{words.pop()} std", lang, name_type, source_kind, trusted, closed)

    for kind, n in zip(KINDS[entity_type], counts, strict=True):
        names += [fresh(kind) for _ in range(n)]
    if rng.random() < 0.4:
        names.append(fresh(KINDS[entity_type][0], closed=True))
    names += [fresh(rng.choice(DECOYS[entity_type])) for _ in range(rng.randint(0, 3))]
    rng.shuffle(names)
    return names


@pytest.mark.parametrize("entity_type", ["skill", "organization", "technology"])
def test_P1_S11_T04_zero_or_two_candidates_at_the_deciding_rule_keep_the_value(
    refdb: PgServer,
    src_pg: PgServer,
    work_db: WorkDb,
    tmp_path: Path,
    rng: random.Random,
    entity_type: str,
) -> None:
    combos = [(a, b) for a in range(3) for b in range(3) if not (a >= 2 and b == 1)]
    reps = 4
    words = [f"w{w}" for w in noise(rng, len(combos) * reps * 14)]
    sets = [name_set(rng, entity_type, c, words) for c in combos for _ in range(reps)]
    rng.shuffle(sets)
    want_names = [chosen(entity_type, s) for s in sets]
    skipped = sum(n is None for n in want_names)
    assert 0 < skipped < len(sets), "the generator must give both outcomes"
    assert {n is not None for n in want_names} == {True, False}
    raws = noise(rng, len(sets))
    with entities(refdb, entity_type, sets) as ids:
        units = [exact([raw], entity) for raw, entity in zip(raws, ids, strict=True)]
        with world(refdb, src_pg, work_db, tmp_path, rng, units, entity_type=entity_type) as w:
            want = expected_rows(w, dict(zip(ids, want_names, strict=True)))

            w.apply_ok(chunk_rows=40)

            assert_rows(w, want)  # every value is its name, or unchanged; every row has its ID
            assert w.skipped_reported() == skipped, w.printed
