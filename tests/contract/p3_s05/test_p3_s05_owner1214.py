"""P3-S05 contract tests X07 to X09: the owner decisions 12 to 14 of 2026-11-18 (decision-log
#286; HANDOFF 16:20Z), on top of the accepted T01 to X06 and RT1 tests.

- X07 (12): the survivor of an accepted `std_merge_suggest` merge is the suggestion's target — a
  suggestion "B into A" keeps A — and the direction is the reviewer's, chosen when accepting. The
  suggestion row is ordered by its CHECK (`entity_a < entity_b`), so the two cases make the
  survivor first the row's `entity_a` and then its `entity_b`: the row order carries no direction.
- X08 (13): the executor command (`std entity merge --accepted`, an owner-item choice, see
  `p3_s05_suggest.py`) performs accepted items through the existing merge code: the observable is
  the T01 state plus one `entity.merge` event with the existing payload (`from`, `into`); open and
  rejected suggestions are not performed. No second merge surface: an executed item ends exactly
  where `std entity merge --from A --into B --reason R` ends.
- X09 (14): a GLEIF `MERGED` record with a successor (`Entity.SuccessorEntity.1.SuccessorLEI` of
  the golden copy, LEI-CDF 3.1 CSV export) creates an open merge suggestion naming both LEIs and
  merges nothing: no redirect, no entity `merged`, no `entity.merge` event.

Worlds: `p3_s05_world.merge_world` (seeded CIP, planted values) and a generated GLEIF release in
the shape of `p0_s09_refdata.write_gleif_release`. Reviewer decisions are planted with the test's
own SQL in the shape `std review pull` leaves them (03 §2: nothing imports `standard.*`; expected
values come from the plan, the decision text and the planted input (L2)).
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from contract.p0_s07.p0_s07_refdata import fresh_stdref, load, load_first, out
from contract.p3_s03.p3_s03_world import entity_of
from contract.p3_s04.p3_s04_world import rows
from contract.p3_s05.p3_s05_world import (
    MWorld,
    entity_row,
    history,
    merge_events,
    merge_world,
    redirect_of,
    resolve,
)
from p3_s05_suggest import (
    LEI_MERGED,
    LEI_OTHER,
    LEI_SUCCESSOR,
    accept,
    gleif_record,
    plant_suggestion,
    reject,
    run_executor,
    suggestion_row,
    write_gleif_merged_release,
)
from support.cli import run_std
from support.containers import PgServer, WorkDb

# The planted values (current mappings) of each role, from `p3_s05_world.PLANTS`.
LABELS = {"A": ("a1", "a2", "a3"), "B": ("bb",), "X": ("x1",), "Y": (), "C": ("cc",)}

GLEIF_V1 = "2026-11-01 08:00:00"
GLEIF_V2 = "2026-11-02 08:00:00"

# (lei, legal name, v1 status, v2 status, v2 successor) of the generated release.
GLEIF_RECORDS = (
    (LEI_MERGED, "MERGED CO LTD", "ISSUED", "MERGED", LEI_SUCCESSOR),
    (LEI_SUCCESSOR, "SUCCESSOR CO LTD", "ISSUED", "ISSUED", ""),
    (LEI_OTHER, "OTHER CO LTD", "ISSUED", "ISSUED", ""),
)


def _gleif_rows(version: str) -> list[dict[str, str]]:
    if version == GLEIF_V1:
        return [gleif_record(lei, name, v1) for lei, name, v1, _, _ in GLEIF_RECORDS]
    return [gleif_record(lei, name, v2, succ) for lei, name, _, v2, succ in GLEIF_RECORDS]


@contextmanager
def gleif_world(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> Iterator[tuple[Path, str]]:
    """Fresh stdref + stdwork with the generated GLEIF v1 loaded (`active`) and seeded:
    (env, ref_url). v2 is written and loaded inside the block."""
    data_dir = tmp_path / "data"
    write_gleif_merged_release(data_dir, GLEIF_V1, _gleif_rows(GLEIF_V1))
    with fresh_stdref(refdb, work_db, tmp_path / "env", data_dir) as (env, ref_url):
        load_first(env, ref_url, "gleif", GLEIF_V1)
        seeded = run_std(["refdata", "seed"], env)
        assert seeded.returncode == 0, (
            f"`std refdata seed` exited {seeded.returncode}:\n{out(seeded)[-2000:]}"
        )
        yield env, ref_url


def entity_status(ref_url: str, entity_id: int) -> str:
    (row,) = rows(ref_url, "SELECT status FROM ref.entity WHERE entity_id = %s", (entity_id,))
    return str(row[0])


def _assert_merge(
    w: MWorld,
    merged: int,
    survivor: int,
    survivor_version: int,
    moved: tuple[str, ...],
    event_count: int,
) -> None:
    """The state `std entity merge` produces (T01, X02) must also be the state an executed
    accepted suggestion ends in: the redirect naming the event, `merged`, the survivor's version,
    the moved mappings, the public resolve."""
    events = merge_events(w)
    assert len(events) == event_count, f"{len(events)} entity.merge events, expected {event_count}"
    found_event = next(
        (
            e
            for e in events
            if e["payload"].get("from") == merged and e["payload"].get("into") == survivor
        ),
        None,
    )
    assert found_event is not None, f"no entity.merge event from {merged} into {survivor}"
    assert found_event["actor_type"] == "human", f"event actor: {found_event['actor_type']!r}"
    assert entity_row(w, merged)[0] == "merged"
    assert entity_row(w, survivor)[0] == "active", "the suggestion's target survives (decision 12)"
    assert entity_row(w, survivor)[1] == survivor_version + 1
    redirects = redirect_of(w, merged)
    assert [(r[0], r[1]) for r in redirects] == [(merged, survivor)], f"redirects: {redirects}"
    assert redirects[0][2] == found_event["event_id"], "the redirect names the merge event (D20a)"
    assert resolve(w, merged) == survivor
    for label in moved:
        hist = history(w, label)
        current = [h for h in hist if h["valid_to"] is None]
        assert len(current) == 1, f"{label}: {len(current)} current rows: {hist}"
        assert current[0]["entity_id"] == survivor, f"{label} did not move to the survivor"
        assert current[0]["method"] == "propagation", f"{label}: {current[0]['method']!r}"
        assert current[0]["event_id"] == found_event["event_id"]
        assert any(h["valid_to"] is not None for h in hist), f"{label}: the old row stayed open"
    leftover = rows(
        w.work_url,
        "SELECT count(*) FROM work.value_mapping WHERE entity_id = %s AND valid_to IS NULL",
        (merged,),
    )[0][0]
    assert int(leftover) == 0, f"{leftover} current mappings still point at the merged entity"


def test_P3_S05_X07_the_survivor_of_an_accepted_suggestion_is_the_suggestions_target(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    with merge_world(refdb, work_db, tmp_path) as w:
        role_of = {e: role for role, e in w.e.items()}
        untouched = ("a4", "cc")  # a value without an entity, and C's mapping

        # Case 1: the target is the row's entity_a (the smaller ID): the pair {A, B}, accepted
        # with the smaller entity as the survivor — the decision's "suggestion 'B into A' keeps
        # A" whichever of the two IDs is smaller.
        lo1, hi1 = sorted((w.e["A"], w.e["B"]))
        sid1 = plant_suggestion(w, lo1, hi1, {"planted": "p3s05 X07 case 1"})
        accept(w, sid1, into=lo1)
        before = {label: history(w, label) for label in untouched}
        survivor_version = entity_row(w, lo1)[1]
        code, printed = run_executor(w)
        assert code == 0, f"the executor exited {code}:\n{printed[-2000:]}"
        _assert_merge(w, hi1, lo1, survivor_version, LABELS[role_of[hi1]], event_count=1)

        # Case 2: the target is the row's entity_b: the pair {X, Y}, accepted with the larger ID
        # as the survivor. A later executor run performs only the newly accepted item.
        lo2, hi2 = sorted((w.e["X"], w.e["Y"]))
        sid2 = plant_suggestion(w, lo2, hi2, {"planted": "p3s05 X07 case 2"})
        accept(w, sid2, into=hi2)
        survivor_version = entity_row(w, hi2)[1]
        code, printed = run_executor(w)
        assert code == 0, f"the executor exited {code}:\n{printed[-2000:]}"
        _assert_merge(w, lo2, hi2, survivor_version, LABELS[role_of[lo2]], event_count=2)

        for label in untouched:
            assert history(w, label) == before[label], f"{label} moved although nothing accepts it"


def test_P3_S05_X08_the_executor_performs_accepted_suggestions_and_only_those(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    with merge_world(refdb, work_db, tmp_path) as w:
        a, b, c = w.e["A"], w.e["B"], w.e["C"]
        sid1 = plant_suggestion(w, a, b, {"planted": "p3s05 X08 accepted"})
        accept(w, sid1, into=b)
        sid2 = plant_suggestion(w, w.e["X"], w.e["Y"], {"planted": "p3s05 X08 open"})
        sid3 = plant_suggestion(w, b, c, {"planted": "p3s05 X08 rejected"})
        reject(w, sid3)
        b_version = entity_row(w, b)[1]

        code, printed = run_executor(w)
        assert code == 0, f"the executor exited {code}:\n{printed[-2000:]}"

        # The accepted item ends exactly where `std entity merge --from A --into B --reason R`
        # ends: the same event, the same state (13: the existing merge code, no second merge
        # surface, F5).
        _assert_merge(w, a, b, b_version, LABELS["A"], event_count=1)

        # The open and the rejected suggestion are not performed.
        assert suggestion_row(w, sid2)[2] == "open", "the executor consumed an open suggestion"
        assert suggestion_row(w, sid3)[2] == "rejected", "the executor consumed a rejection"
        for role in ("X", "Y", "C"):
            e = w.e[role]
            assert entity_row(w, e)[0] == "active", f"{role} has status {entity_row(w, e)[0]!r}"
            assert not redirect_of(w, e), f"{role} got a redirect"
        outside = rows(
            w.ref_url,
            "SELECT count(*) FROM ref.entity_redirect WHERE old_entity_id <> %s",
            (a,),
        )[0][0]
        assert int(outside) == 0, "a redirect was made outside the accepted suggestion"


def test_P3_S05_X09_a_gleif_merged_record_creates_a_suggestion_and_never_merges(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    with gleif_world(refdb, work_db, tmp_path) as (env, ref_url):
        e1 = entity_of(ref_url, "gleif", LEI_MERGED)
        e2 = entity_of(ref_url, "gleif", LEI_SUCCESSOR)
        assert entity_status(ref_url, e1) == "active" and entity_status(ref_url, e2) == "active"
        before = rows(
            ref_url, "SELECT entity_id, status, version FROM ref.entity ORDER BY entity_id"
        )

        # GLEIF marks LEI_MERGED as MERGED into LEI_SUCCESSOR. The load path must only suggest
        # the merge for review (decision 14: never an automatic merge).
        write_gleif_merged_release(tmp_path / "data", GLEIF_V2, _gleif_rows(GLEIF_V2))
        r = load(env, "gleif", GLEIF_V2)
        assert r.returncode == 0, (
            f"`std refdata load` of v2 exited {r.returncode}:\n{out(r)[-2000:]}"
        )
        applied = run_std(["events", "apply"], env)
        assert applied.returncode == 0, f"`std events apply` exited {applied.returncode}"

        work_url = work_db.admin_url()
        suggestions = rows(
            work_url,
            "SELECT entity_a, entity_b, status, reason, evidence FROM work.merge_suggestion",
        )
        assert len(suggestions) == 1, f"merge suggestions after the load: {suggestions}"
        entity_a, entity_b, status, reason, evidence = suggestions[0]
        assert {entity_a, entity_b} == {e1, e2}, (
            f"suggestion pair ({entity_a}, {entity_b}) is not the merged LEI's entity and the "
            f"successor's ({e1}, {e2})"
        )
        assert status == "open", f"the suggestion status is {status!r}, not open for review"
        text = json.dumps([reason, evidence], sort_keys=True, default=str)
        assert LEI_MERGED in text and LEI_SUCCESSOR in text, (
            f"the suggestion does not name both LEIs: {text[:400]}"
        )

        # Nothing merged: no redirect anywhere, no entity of the pair `merged`, no merge event,
        # and the release's other entity untouched.
        assert rows(ref_url, "SELECT count(*) FROM ref.entity_redirect")[0][0] == 0
        for e in (e1, e2):
            assert entity_status(ref_url, e) != "merged", f"entity {e} was auto-merged"
        assert (
            rows(
                work_url,
                "SELECT count(*) FROM work.decision_event WHERE action = 'entity.merge'",
            )[0][0]
            == 0
        ), "the load recorded an entity.merge event (decision 14: never)"
        after = rows(
            ref_url, "SELECT entity_id, status, version FROM ref.entity ORDER BY entity_id"
        )
        assert [r for r in after if r[1] == "merged"] == [], "an entity became merged"
        assert len(after) == len(before), "the merge suggestion path changed the entity rows"
