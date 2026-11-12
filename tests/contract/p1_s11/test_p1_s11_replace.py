"""P1-S11 contract tests T01, T02, T03 and two extras (20-phase-1.md P1-S11, in-place correction).

`std writeback apply --binding ID` of a binding confirmed with `--in-place` replaces the source
value by the name of its entity, only for a value whose mapping is `resolved` with
`match_type = 'exact'` (#45). Organizations get their GLEIF legal name as it is (#43). The history
rows of a chunk are committed in stdwork before its UPDATE runs (D17). The test plants the
entities, their names and the decision units, and compares every row with its own calculation.
"""

from __future__ import annotations

import random
from pathlib import Path

from p1_s04_world import noise
from p1_s11_world import (
    COL,
    Nm,
    Unit,
    World,
    assert_rows,
    audit_rows,
    english,
    entities,
    exact,
    expected_rows,
    source_rows,
    spellings,
    world,
)
from support.containers import PgServer, WorkDb


def assert_history(w: World, want: dict[int, tuple[str | None, int | None, str | None]]) -> int:
    """One `write_history` row per changed row: the row key `{pk: value}`, the bound column, the
    value the row was loaded with and the value it has now; all in `in_place` batches that are
    `done`. Returns the number of changed rows (it must not be 0, or the test proves nothing)."""
    changed = {rid: w.originals[rid] for rid in want if want[rid][0] != w.originals[rid]}
    assert changed, "no row was expected to change: the fixture proves nothing"
    hist = w.history()
    got = {
        int(h["row_key"]["id"]): (h["column_name"], h["old_value"], h["new_value"]) for h in hist
    }
    assert all(set(h["row_key"]) == {"id"} for h in hist), hist[:2]
    assert len(hist) == len(got) == len(changed), (
        f"{len(hist)} history rows for {len(changed)} changed rows"
    )
    wrong = [
        f"row {rid}: got {got.get(rid)}, want {(COL, old, want[rid][0])}"
        for rid, old in changed.items()
        if got.get(rid) != (COL, old, want[rid][0])
    ]
    assert not wrong, f"{len(wrong)} history rows are wrong, first: {wrong[:5]}"
    assert {(h["kind"], h["batch_status"]) for h in hist} == {("in_place", "done")}, hist[:2]
    return len(changed)


def history_problems(w: World, n_changed: int) -> list[str]:
    """The rows whose history is missing, wrong or late, from the test's own join of the row key
    of `write_history` with the source row and the time its trigger recorded."""
    got, audit = source_rows(w.db), audit_rows(w.db)
    changed = {rid for rid, row in got.items() if row[0] != w.originals[rid]}
    assert len(changed) == n_changed, len(changed)
    hist = {int(h["row_key"]["id"]): h for h in w.history()}
    assert len(w.history()) == len(hist) == len(changed), "history rows != changed rows"
    problems = []
    for rid in sorted(audit):
        changed_at, n_changes = audit[rid]
        if rid not in changed:
            if n_changes != 0:
                problems.append(f"row {rid} unchanged, n_changes {n_changes}")
            continue
        h = hist.get(rid)
        if h is None:
            problems.append(f"row {rid} changed with no history row")
        elif h["old_value"] != w.originals[rid] or h["new_value"] != got[rid][0]:
            problems.append(f"row {rid}: history {h['old_value']!r} -> {h['new_value']!r}")
        elif not h["at"] < changed_at:
            problems.append(f"row {rid}: history at {h['at']} not before {changed_at}")
        elif n_changes != 1:
            problems.append(f"row {rid} changed {n_changes} times")
    return problems


# --------------------------------------------------------------------------- T01


def test_P1_S11_T01_exact_values_change_to_the_chosen_name_and_all_get_ids(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    n_exact, n_narrow, n_related, per_raw = 30, 8, 8, 10
    total = n_exact + n_narrow + n_related
    names = [f"std {w}" for w in noise(rng, total)]
    sets = [
        [
            english(n),
            english(f"{n} de", "de"),
            Nm(f"{n} alias", "en-US", "alias", "esco_alt"),
        ]
        for n in names
    ]
    bases = noise(rng, total + 12)
    with entities(refdb, "skill", sets) as ids:
        units: list[Unit] = []
        for i, entity in enumerate(ids):
            match = (
                "exact"
                if i < n_exact
                else "value_narrower"
                if i < n_exact + n_narrow
                else "related"
            )
            units.append(Unit(spellings(bases[i]), "resolved", match, entity))
        for j, state in enumerate(("needs_review", "ambiguous", "unresolved") * 4):
            units.append(Unit([bases[total + j]], state, "none", None))
        with world(
            refdb, src_pg, work_db, tmp_path, rng, units, entity_type="skill", per_raw=per_raw,
            extra=["not in the run 0001"], nulls=5,
        ) as w:  # fmt: skip
            want = expected_rows(w, dict(zip(ids, names, strict=True)))

            w.apply_ok(chunk_rows=300)

            assert_rows(w, want)
            assert assert_history(w, want) == n_exact * 3 * per_raw
            # The narrower and related values kept their value but have their IDs (the checks of
            # `assert_rows` hold for every row; here the two groups are named).
            got = source_rows(w.db)
            for u in units[n_exact:total]:
                for rid, raw in w.originals.items():
                    if raw in u.raws:
                        assert got[rid][:3] == (raw, u.entity, "resolved"), (rid, got[rid])


# --------------------------------------------------------------------------- T02

LEGAL = [  # (the legal name as the register has it, its language, an English rendering)
    ("Établissements Dupont-Lefèvre S.A.R.L.", "fr", "Dupont-Lefevre Establishments Ltd"),
    ("Müller & Söhne Maschinenbau GmbH", "de", "Mueller and Sons Machine Works"),
    ("株式会社みらいテクノロジーズ", "ja", "Mirai Technologies Co., Ltd."),
    ('ОБЩЕСТВО С ОГРАНИЧЕННОЙ ОТВЕТСТВЕННОСТЬЮ "ПРИМЕР"', "ru", "Primer Limited Liability Company"),
    ("PEREIRA & FILHOS, LDA.", "pt", "Pereira and Sons Ltd"),
    ("Acme  Trading Company, Inc.", "en", "ACME Trading"),
]


def test_P1_S11_T02_organizations_get_the_legal_name_exactly_as_registered(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    """The gleif_legal name wins over an English name, a `ror_display` name and a translation
    (#43, never translated); `ror_display` is used when there is no legal name; a former legal
    name (closed) is not used; an organization with no such name keeps its value (#44)."""
    ror_only = [f"Institute of {w}" for w in noise(rng, 3)]
    renamed = [(f"OLD {w}", f"NEW {w}") for w in noise(rng, 2)]
    nameless = [f"Holding {w}" for w in noise(rng, 2)]
    sets: list[list[Nm]] = []
    want_name: list[str | None] = []
    for legal, lang, translation in LEGAL:
        sets.append(
            [
                Nm(legal, lang, "legal", "gleif_legal"),
                english(translation),
                Nm(f"{translation} (display)", "en", "common", "ror_display"),
                Nm(f"{translation} Ltd", "en", "legal", "gleif_ALTERNATIVE_LANGUAGE_LEGAL_NAME"),
            ]
        )
        want_name.append(legal)
    for display in ror_only:
        sets.append(
            [
                Nm(display, "en", "common", "ror_display"),
                Nm(f"{display} (fr)", "fr", "common", "ror_label"),
                Nm(f"{display[:6]}", "en", "alias", "ror_alias"),
            ]
        )
        want_name.append(display)
    for old, new in renamed:
        sets.append(
            [
                Nm(old, "en", "legal", "gleif_legal", closed=True),
                Nm(new, "en", "legal", "gleif_legal"),
                Nm(f"{new} display", "en", "common", "ror_display"),
            ]
        )
        want_name.append(new)
    for name in nameless:  # an English common name is not a rule for organizations
        sets.append([english(name), Nm(f"{name} abbr", "en", "abbreviation", "ror_acronym", False)])
        want_name.append(None)
    raws = noise(rng, len(sets))
    with entities(refdb, "organization", sets) as ids:
        units = [exact([raw], entity) for raw, entity in zip(raws, ids, strict=True)]
        with world(
            refdb, src_pg, work_db, tmp_path, rng, units, entity_type="organization",
            extra=[f"unmapped {w}" for w in noise(rng, 3)],
        ) as w:  # fmt: skip
            want = expected_rows(w, dict(zip(ids, want_name, strict=True)))

            w.apply_ok()

            assert_rows(w, want)
            assert assert_history(w, want) == len(sets) - len(nameless)
            for legal, _, _ in LEGAL:  # the exact text, byte for byte
                assert legal in {v[0] for v in source_rows(w.db).values()}
            assert w.skipped_reported() == len(nameless), w.printed


# --------------------------------------------------------------------------- T03


def test_P1_S11_T03_no_history_row_means_no_change_and_history_comes_first(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    """For every changed row there is a history row with the same old value (an equality join of
    the row key), and its `at` is before the time the source row changed (`clock_timestamp()`
    recorded by a test-only trigger): the history of a chunk is committed before its UPDATE. No
    row changes twice."""
    n_exact, per_raw = 40, 8
    names = [f"std {w}" for w in noise(rng, n_exact)]
    bases = noise(rng, n_exact + 5)
    with entities(refdb, "skill", [[english(n)] for n in names]) as ids:
        units = [Unit(spellings(bases[i]), "resolved", "exact", e) for i, e in enumerate(ids)]
        units += [Unit([b], "resolved", "related", ids[0]) for b in bases[n_exact:]]
        with world(
            refdb, src_pg, work_db, tmp_path, rng, units, entity_type="skill", per_raw=per_raw,
            audit=True,
        ) as w:  # fmt: skip
            w.apply_ok(chunk_rows=200)

            problems = history_problems(w, n_exact * 3 * per_raw)
            assert not problems, f"{len(problems)} problems, first: {problems[:5]}"


# --------------------------------------------------------------------------- extras


def test_P1_S11_a_second_apply_changes_nothing_and_adds_no_history(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    """After the correction the rows hold the standard name, not the raw spelling: a second apply
    finds nothing to correct, keeps IDs and status, and writes no history."""
    names = [f"std {w}" for w in noise(rng, 12)]
    bases = noise(rng, 12)
    with entities(refdb, "skill", [[english(n)] for n in names]) as ids:
        units = [
            Unit(spellings(b), "resolved", "exact", e) for b, e in zip(bases, ids, strict=True)
        ]
        with world(
            refdb, src_pg, work_db, tmp_path, rng, units, entity_type="skill", per_raw=4
        ) as w:
            want = expected_rows(w, dict(zip(ids, names, strict=True)))
            w.apply_ok(chunk_rows=100)
            assert_rows(w, want)
            n_hist = assert_history(w, want)

            w.apply_ok(chunk_rows=100)

            assert_rows(w, want)
            assert len(w.history()) == n_hist, "the second apply wrote history rows"


def test_P1_S11_in_place_runs_in_mode_d_with_the_grants_of_the_plan(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    """Mode D: the app user is a login role with only the grants of the DBA's script (SELECT, the
    UPDATE of the two new columns and of the bound column, TEMPORARY): the correction needs no
    more. One chunk, so no wait for autovacuum."""
    names = [f"std {w}" for w in noise(rng, 10)]
    bases = noise(rng, 10)
    with entities(refdb, "skill", [[english(n)] for n in names]) as ids:
        units = [exact([b], e) for b, e in zip(bases, ids, strict=True)]
        with world(
            refdb, src_pg, work_db, tmp_path, rng, units, entity_type="skill", per_raw=6,
            mode="D",
        ) as w:  # fmt: skip
            assert w.login is not None
            want = expected_rows(w, dict(zip(ids, names, strict=True)))

            w.apply_ok()

            assert_rows(w, want)
            assert assert_history(w, want) == 10 * 6
