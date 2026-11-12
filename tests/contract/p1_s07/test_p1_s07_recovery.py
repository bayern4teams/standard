"""P1-S07 contract tests T01-T03 (20-phase-1.md P1-S07, invalid values and recovery suggestions,
libpostal; D10, #28, #121) and the rules of the step that the table does not name (the X tests).

Every test runs `std run --binding ID` as a user does against the real libpostal container
(`libpostal` fixture, 03 §3; T02: a stopped container of the same image) and reads `work.*` with its
own SQL. The recovery is a part of the run (progress.md choice 1): after tier 0, every value that is
`needs_review` with `suspected_invalid`, or `unresolved`, of a `location` or `country` binding whose
context has `full_address`, is sent to libpostal `POST /parse` in batches of 500, and the `country`
and `city` components are stored as `work.recovery_suggestion` rows.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from p1_s06_world import out
from p1_s07_world import (
    BATCH,
    EXAMPLE_ADDRESS,
    EXAMPLE_VALUE,
    LONG_VALUE,
    flags_of,
    model_sha256,
    norm,
    parse_lines,
    plant,
    recovered,
    run_checked,
    run_text,
    server_parse_calls,
    states,
    stopped_libpostal,
    suggestions,
    unique_rows,
    world,
)
from support.containers import HttpService, PgServer, WorkDb

RESOLVED_NAME = "zz p1s07 resolved place"
AMBIGUOUS_NAME = "zz p1s07 ambiguous place"


# --------------------------------------------------------------------------- T01


@pytest.mark.libpostal
def test_P1_S07_T01_description_value_gets_a_country_suggestion_and_is_never_resolved(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, libpostal: HttpService, tmp_path: Path
) -> None:
    rows = [(EXAMPLE_VALUE, EXAMPLE_ADDRESS), (LONG_VALUE, EXAMPLE_ADDRESS)]
    with world(refdb, src_pg, work_db, tmp_path, rows, libpostal=libpostal) as w:
        run_checked(w)
        current = w.current()
        assert set(current) == {norm(EXAMPLE_VALUE), norm(LONG_VALUE)}, sorted(current)

        # The plan's real example. Tier 0 finds no entity for it, and the example has 6 tokens and
        # 42 characters, so P1-S05's suspect rule (over 120 characters or 12 tokens) does not flag
        # it: the state is `unresolved` by P1-S05 and `needs_review` by this table (progress.md,
        # open question 1). Both are an unresolved value for the recovery; neither is `resolved`.
        example = current[norm(EXAMPLE_VALUE)]
        assert example["state"] in ("needs_review", "unresolved"), example
        assert example["entity_id"] is None, example

        # The same text over 12 tokens: the exact state and flag of the table.
        long = current[norm(LONG_VALUE)]
        assert long["state"] == "needs_review", long
        assert long["entity_id"] is None, long
        # P1-S05 records the flag as the mapping reason; observed_value.flags may carry it too.
        assert "suspected_invalid" in [long["reason"], *flags_of(w, LONG_VALUE)], (
            long,
            flags_of(w, LONG_VALUE),
        )

        # Both get the recovery suggestion: component country = canada (libpostal lower-cases).
        found = recovered(w)
        for value in (EXAMPLE_VALUE, LONG_VALUE):
            assert found.get(norm(value), {}).get("country") == "canada", (value, found)
        assert {s["source"] for s in suggestions(w)} == {"libpostal"}
        assert not [m for m in current.values() if m["state"] == "resolved"]


# --------------------------------------------------------------------------- T02


def test_P1_S07_T02_stopped_libpostal_run_completes_failure_recorded_states_unchanged(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    rows = [
        (EXAMPLE_VALUE, EXAMPLE_ADDRESS),
        (LONG_VALUE, EXAMPLE_ADDRESS),
        (RESOLVED_NAME, EXAMPLE_ADDRESS),
        *unique_rows(3, "t02"),
    ]
    expected = {
        norm(EXAMPLE_VALUE): "unresolved",  # as in T01: not flagged by P1-S05's 12-token rule
        norm(LONG_VALUE): "needs_review",
        RESOLVED_NAME: "resolved",
        **{norm(v): "unresolved" for v, _ in unique_rows(3, "t02")},
    }
    with (
        stopped_libpostal() as dead,
        world(refdb, src_pg, work_db, tmp_path, rows, libpostal=dead) as w,
    ):
        plant(w, "location", [RESOLVED_NAME])
        before = w.scalar("SELECT coalesce(max(event_id), 0) AS n FROM work.decision_event")
        r = run_checked(w)  # exit 0 and a `done` run: the run completes without libpostal

        # The mapping states are those of a run without recovery (tier 0 alone decides them).
        assert states(w) == expected

        # The failure is recorded in an event of the run: its text names recovery and failure.
        failed = w.rows(
            "SELECT event_id, action FROM work.decision_event WHERE event_id > %s AND "
            "(coalesce(reason, '') || ' ' || evidence::text || ' ' || payload::text) ~* 'recover' "
            "AND (coalesce(reason, '') || ' ' || evidence::text || ' ' || payload::text) ~* "
            "'fail|error|unreachable|unavailable'",
            [before],
        )
        assert failed, f"no event after the run records a failed recovery. Output:\n{out(r)}"
        assert suggestions(w) == []


# --------------------------------------------------------------------------- T03 (M)


@pytest.mark.libpostal
def test_P1_S07_T03_1201_values_make_exactly_3_http_calls(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, libpostal: HttpService, tmp_path: Path
) -> None:
    n = 1201  # the plan's number: ceil(1201 / 500) = 3
    assert -(-n // BATCH) == 3  # the test's own calculation
    rows = unique_rows(n, "t03")
    with world(refdb, src_pg, work_db, tmp_path, rows, libpostal=libpostal) as w:
        server_before = server_parse_calls(libpostal)
        r = run_checked(w)

        # Counted from std's own request log lines, not by patching (the plan) ...
        assert parse_lines(run_text(r)) == 3, f"std logged request lines != 3:\n{out(r)}"
        # ... and, independently, from the requests the libpostal server itself served.
        assert server_parse_calls(libpostal) - server_before == 3
        # Every value was sent: one country suggestion each.
        assert {v: c.get("country") for v, c in recovered(w).items()} == {
            norm(v): "canada" for v, _ in rows
        }


# ------------------------------------------------------------ X: the rules of the step


@pytest.mark.libpostal
@pytest.mark.parametrize(("n", "calls"), [(500, 1), (501, 2), (1000, 2), (1100, 3)])
def test_P1_S07_X01_batch_boundaries_of_500(
    refdb: PgServer,
    src_pg: PgServer,
    work_db: WorkDb,
    libpostal: HttpService,
    tmp_path: Path,
    n: int,
    calls: int,
) -> None:
    assert calls == -(-n // BATCH)  # the test's own calculation
    with world(refdb, src_pg, work_db, tmp_path, unique_rows(n, "x01"), libpostal=libpostal) as w:
        server_before = server_parse_calls(libpostal)
        r = run_checked(w)
        assert parse_lines(run_text(r)) == calls, out(r)
        assert server_parse_calls(libpostal) - server_before == calls
        assert len(recovered(w)) == n


@pytest.mark.libpostal
def test_P1_S07_X02_model_checksum_is_stored_in_the_event_evidence(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, libpostal: HttpService, tmp_path: Path
) -> None:
    rows = [(EXAMPLE_VALUE, EXAMPLE_ADDRESS)]
    with world(refdb, src_pg, work_db, tmp_path, rows, libpostal=libpostal) as w:
        sha = model_sha256(libpostal)  # what the service itself reports (/health.model_sha256)
        run_checked(w)
        found = suggestions(w)
        assert found, "no recovery suggestion"
        for s in found:
            evidence = w.scalar(
                "SELECT evidence::text AS e FROM work.decision_event WHERE event_id = %s",
                [s["event_id"]],
            )
            assert sha in evidence, (sha, evidence)


@pytest.mark.libpostal
@pytest.mark.parametrize("entity_type", ["location", "country"])
def test_P1_S07_X03_tier0_on_the_recovered_value_is_shown_but_never_resolves(
    refdb: PgServer,
    src_pg: PgServer,
    work_db: WorkDb,
    libpostal: HttpService,
    tmp_path: Path,
    entity_type: str,
) -> None:
    rows = [(EXAMPLE_VALUE, EXAMPLE_ADDRESS)]
    with world(
        refdb, src_pg, work_db, tmp_path, rows, libpostal=libpostal, entity_type=entity_type
    ) as w:
        entity = plant(w, entity_type, ["canada"])  # tier 0 resolves the recovered value "canada"
        run_checked(w)
        country = [s for s in suggestions(w) if s["component"] == "country"]
        assert [s["recovered_value"] for s in country] == ["canada"], suggestions(w)
        shown = country[0]["tier0_result"]
        assert shown["state"] == "resolved", shown  # shown to the reviewer ...
        assert shown.get("entity_id", entity) == entity, shown
        mapping = w.current()[norm(EXAMPLE_VALUE)]  # ... but never applied to the value (#121)
        assert mapping["state"] != "resolved", mapping
        assert mapping["entity_id"] is None, mapping


@pytest.mark.libpostal
def test_P1_S07_X04_location_binding_gets_the_city_component_too(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, libpostal: HttpService, tmp_path: Path
) -> None:
    rows = [(EXAMPLE_VALUE, EXAMPLE_ADDRESS)]
    with world(refdb, src_pg, work_db, tmp_path, rows, libpostal=libpostal) as w:
        run_checked(w)
        # "The `country` or `city` component becomes a recovery suggestion": the address names both.
        assert recovered(w) == {norm(EXAMPLE_VALUE): {"country": "canada", "city": "toronto"}}


@pytest.mark.libpostal
@pytest.mark.parametrize(
    ("entity_type", "full_address"),
    [("location", False), ("skill", True), ("organization", True)],
)
def test_P1_S07_X05_no_recovery_without_full_address_or_for_other_types(
    refdb: PgServer,
    src_pg: PgServer,
    work_db: WorkDb,
    libpostal: HttpService,
    tmp_path: Path,
    entity_type: str,
    full_address: bool,
) -> None:
    rows = unique_rows(3, "x05")
    with world(
        refdb,
        src_pg,
        work_db,
        tmp_path,
        rows,
        libpostal=libpostal,
        entity_type=entity_type,
        full_address=full_address,
    ) as w:
        server_before = server_parse_calls(libpostal)
        r = run_checked(w)
        assert set(states(w).values()) <= {"unresolved", "needs_review"}  # tier 0 ran
        assert suggestions(w) == []
        assert parse_lines(run_text(r)) == 0, out(r)
        assert server_parse_calls(libpostal) == server_before  # libpostal was not called


@pytest.mark.libpostal
def test_P1_S07_X06_only_unresolved_and_suspected_values_are_recovered(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, libpostal: HttpService, tmp_path: Path
) -> None:
    rows = [
        (RESOLVED_NAME, EXAMPLE_ADDRESS),  # one entity: resolved
        (AMBIGUOUS_NAME, EXAMPLE_ADDRESS),  # two entities: ambiguous
        ("", EXAMPLE_ADDRESS),  # blank: invalid
        ("zz p1s07 unknown place", EXAMPLE_ADDRESS),  # unresolved
        (LONG_VALUE, EXAMPLE_ADDRESS),  # needs_review, suspected_invalid
    ]
    with world(refdb, src_pg, work_db, tmp_path, rows, libpostal=libpostal) as w:
        plant(w, "location", [RESOLVED_NAME])
        plant(w, "location", [AMBIGUOUS_NAME])
        plant(w, "location", [AMBIGUOUS_NAME])
        run_checked(w)
        assert states(w) == {
            RESOLVED_NAME: "resolved",
            AMBIGUOUS_NAME: "ambiguous",
            "": "invalid",
            "zz p1s07 unknown place": "unresolved",
            norm(LONG_VALUE): "needs_review",
        }  # tier 0 as P1-S05 decides it (the world is built to give each state once)
        # Recovery: exactly the unresolved value and the suspected one (step 1).
        assert sorted(recovered(w)) == sorted(["zz p1s07 unknown place", norm(LONG_VALUE)])
