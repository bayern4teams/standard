"""P3-S07 contract tests T01 and T02 (40-phase-3.md P3-S07, propagation to source databases; D18,
#41): the command that changes mappings ends by writing the source, with no extra command.

T01 (marker `review`, Argilla): a reviewer approves values of a mode-D binding through the Argilla
REST API, `std review pull --type skill` ends, and the source rows show the chosen entity: the
PostgreSQL `_std_id` and `_std_status` columns, and the ClickHouse ALIAS columns (dictionary
reloaded). T02: `std entity merge --from A --into B` ends, and the rows that were written with A's
ID now show B, on PostgreSQL and on ClickHouse. The plan says "PostgreSQL and ClickHouse" in each
row; there is one test per database.

Every state is read with the test's own SQL (D1). The expected values are the planted input and the
plan's rules (L2): a `resolved` value shows its entity and the text `resolved`, a value without an
entity shows no ID and `needs_review` (P1-S09, #38). The source is read right after the command
ends: no `std events apply`, no `std writeback apply` in between (progress.md, choice 1).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from p3_s07_world import (
    Prop,
    answer_in_argilla,
    ch_prop,
    check_link,
    last_event,
    merge,
    new_tag,
    pg_prop,
    std_ok,
)
from support.containers import ChServer, HttpService, PgServer, WorkDb

NEEDS = (None, "needs_review")
RESOLVED = "resolved"
State = dict[int, tuple[Any, Any]]


def t01_values(tag: str) -> list[str]:
    """Three values, two rows each: rows 1 and 2, 3 and 4, 5 and 6."""
    return [f"{tag} v{n}" for n in (1, 2, 3) for _ in range(2)]


def t01_body(p: Prop, svc: HttpService) -> tuple[State, State]:
    """The reviewer answers the first two values with one entity and leaves the third open."""
    v1, v2 = f"{p.tag} v1", f"{p.tag} v2"
    target = p.plant(f"{p.tag} target")
    p.run()
    p.apply()
    first = p.state()
    assert first == {i: NEEDS for i in range(1, 7)}, (
        f"before the review every row shows no ID and needs_review: {first}"
    )
    base = p.updated() if p.updated else 0
    answer_in_argilla(p, svc, {v1: target, v2: target})
    before = last_event(p.work_url)

    std_ok(p.env, "review", "pull", "--type", "skill")

    got = p.state()
    want = {i: (target, RESOLVED) for i in (1, 2, 3, 4)} | {5: NEEDS, 6: NEEDS}
    assert got == want, f"the rows right after `std review pull`: {got}, expected {want}"
    if p.updated:
        assert p.updated() - base == 4, (
            f"{p.updated() - base} rows were updated, expected only the 4 that changed"
        )
    check_link(p, before, ("review.approve",))
    return got, want


@pytest.mark.review
def test_P3_S07_T01_pg_a_review_approval_updates_the_postgresql_rows_with_no_extra_command(
    request: pytest.FixtureRequest, refdb: PgServer, src_pg: PgServer, work_db: WorkDb,
    tmp_path: Path,
) -> None:  # fmt: skip
    svc: HttpService = request.getfixturevalue("argilla")
    tag = new_tag()
    with pg_prop(refdb, src_pg, work_db, tmp_path, tag, t01_values(tag), svc=svc) as p:
        got, want = t01_body(p, svc)
    assert got == want, f"the source rows right after `std review pull`: {got}, expected {want}"


@pytest.mark.review
def test_P3_S07_T01_ch_a_review_approval_makes_the_clickhouse_alias_show_the_new_id(
    request: pytest.FixtureRequest, refdb: PgServer, src_ch: ChServer, work_db: WorkDb,
    tmp_path: Path,
) -> None:  # fmt: skip
    svc: HttpService = request.getfixturevalue("argilla")
    tag = new_tag()
    with ch_prop(refdb, src_ch, work_db, tmp_path, tag, t01_values(tag), svc=svc) as p:
        got, want = t01_body(p, svc)
    assert got == want, f"the ALIAS columns right after `std review pull`: {got}, expected {want}"


NAMES = ("alpha one", "alpha one", "alpha two", "beta", "gamma", "stray")


def t02_values(tag: str) -> list[str]:
    return [f"{tag} {n}" for n in NAMES]


def t02_body(p: Prop) -> tuple[State, State]:
    """A has two names, B and C one each; rows 1 to 3 hold A's names, 4 B's, 5 C's, 6 none's."""
    a = p.plant(f"{p.tag} alpha one", f"{p.tag} alpha two")
    b = p.plant(f"{p.tag} beta")
    c = p.plant(f"{p.tag} gamma")
    p.run()
    p.apply()
    written = {i: (a, RESOLVED) for i in (1, 2, 3)} | {4: (b, RESOLVED), 5: (c, RESOLVED), 6: NEEDS}
    first = p.state()
    assert first == written, f"rows written with A's ID: {first}, expected {written}"
    base = p.updated() if p.updated else 0
    before = last_event(p.work_url)

    code, printed = merge(p.env, a, b)

    assert code == 0, f"`std entity merge --from {a} --into {b}` exited {code}:\n{printed[-2000:]}"
    got = p.state()
    want = written | {i: (b, RESOLVED) for i in (1, 2, 3)}
    assert got == want, f"the rows right after the merge: {got}, expected {want}"
    if p.updated:
        assert p.updated() - base == 3, (
            f"{p.updated() - base} rows were updated, expected only the 3 rows of A"
        )
    check_link(p, before, ("entity.merge",))
    return got, want


def test_P3_S07_T02_pg_a_merge_rewrites_the_postgresql_rows_of_the_merged_entity(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    tag = new_tag()
    with pg_prop(refdb, src_pg, work_db, tmp_path, tag, t02_values(tag)) as p:
        got, want = t02_body(p)
    assert got == want, f"the source rows right after the merge: {got}, expected {want}"


def test_P3_S07_T02_ch_a_merge_makes_the_clickhouse_alias_show_the_survivor(
    refdb: PgServer, src_ch: ChServer, work_db: WorkDb, tmp_path: Path
) -> None:
    tag = new_tag()
    with ch_prop(refdb, src_ch, work_db, tmp_path, tag, t02_values(tag)) as p:
        got, want = t02_body(p)
    assert got == want, f"the ALIAS columns right after the merge: {got}, expected {want}"
