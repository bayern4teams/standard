"""P3-S02 contract tests T02, T02b, T03, X01 and X02: the diff of a full-file release against the
active one (40-phase-3.md P3-S02, Full-file sources and Storage; D23, #17).

Each test plants a v1 and a v2 release in the real file format of a source, loads v1 (a first
load: `active`) and v2 (a later load: `validated`, P0-S07) with `std refdata load` into its own
migrated stdref, then runs `std release diff`. Outcomes are read with the test's own SQL (D1).
Expected values come from the planted input (L2). The surface the plan does not name is in
`p3_s02_world.py` and evidence/P3-S02/progress.md.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from contract.p0_s07.p0_s07_refdata import active_release, fresh_stdref, out, release_row
from p3_s02_world import (
    CIP,
    CIP_ADDED,
    CIP_CODES,
    CIP_REMOVED,
    CIP_RENAMED,
    CIP_SAME,
    CIP_V2,
    ISIC,
    ISIC_REPARENTED,
    ISIC_V2,
    cip_title_v1,
    cip_title_v2,
    cip_world,
    concept_status,
    diff,
    diff_rows,
    field_change,
    isic_world,
    listed,
    look_like,
    name_pairs,
    rows_of,
    version_ids,
)
from support.containers import PgServer, WorkDb

# --------------------------------------------------------------------------- T02


def test_P3_S02_T02_diff_lists_exactly_the_added_removed_and_renamed_codes(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    """v1 and v2 of a small CIP-format release: 3 codes added, 2 removed, 4 renamed. The diff lists
    exactly those; every other code is `same` or not listed. A renamed code is `changed` and its
    detail names the title that went and the title that came (names per kind)."""
    with cip_world(refdb, work_db, tmp_path) as w:
        r = diff(w.env, CIP, CIP_V2)
        found = diff_rows(w.ref_url, CIP, CIP_V2)
        status = concept_status(w.ref_url, CIP, list(CIP_REMOVED))

    assert r.returncode == 0, (
        f"`std release diff --source {CIP} --version {CIP_V2}` exited {r.returncode}:\n"
        f"{out(r)[-2000:]}"
    )
    expected = (
        dict.fromkeys(CIP_ADDED, "added")
        | dict.fromkeys(CIP_REMOVED, "removed")
        | dict.fromkeys(CIP_RENAMED, "changed")
    )
    assert len(CIP_ADDED) == 3 and len(CIP_REMOVED) == 2 and len(CIP_RENAMED) == 4  # the plan
    assert listed(found) == expected, f"the diff lists {listed(found)}, planted {expected}"
    for code in CIP_SAME:
        assert found.get(code, ("same", None))[0] == "same", f"unchanged {code}: {found[code]}"
    for code in CIP_RENAMED:
        detail = found[code][1]
        assert name_pairs(detail, "added") == {(cip_title_v2(code), "cip_title")}, (
            f"{code} detail.names.added: {detail}"
        )
        assert name_pairs(detail, "removed") == {(cip_title_v1(code), "cip_title")}, (
            f"{code} detail.names.removed: {detail}"
        )
        for field in ("parents", "relations"):
            assert not field_change(detail, field, "added") + field_change(
                detail, field, "removed"
            ), f"{code} only changed its title, detail.{field}: {detail}"
    for code in CIP_REMOVED:
        assert (found[code][1] or {}).get("release_id") == w.v2_id, (
            f"removed {code}: detail must hold the release ID {w.v2_id}: {found[code][1]}"
        )
    assert status == dict.fromkeys(CIP_REMOVED, "removed"), f"status of removed codes: {status}"


def test_P3_S02_T02b_diff_lists_the_reparented_code_with_old_and_new_parent(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    """The plan's T02 counts 1 re-parented code in a CIP release; a CIP code's parent follows from
    the code, so it cannot change (question for the lead). Here the same check on an ISIC Rev.4
    release, where division 05 moves from section B to section A: exactly that code is `changed`,
    and its detail holds the parent that went and the parent that came."""
    with isic_world(refdb, work_db, tmp_path) as w:
        r = diff(w.env, ISIC, ISIC_V2)
        found = diff_rows(w.ref_url, ISIC, ISIC_V2)

    assert r.returncode == 0, (
        f"`std release diff --source {ISIC} --version {ISIC_V2}` exited {r.returncode}:\n"
        f"{out(r)[-2000:]}"
    )
    assert listed(found) == dict.fromkeys(ISIC_REPARENTED, "changed"), (
        f"the diff lists {listed(found)}; planted: only the parent of 05 changed"
    )
    for code, (old, new) in ISIC_REPARENTED.items():
        detail = found[code][1]
        assert field_change(detail, "parents", "removed") == old, f"{code} detail: {detail}"
        assert field_change(detail, "parents", "added") == new, f"{code} detail: {detail}"
        assert not name_pairs(detail, "added") | name_pairs(detail, "removed"), (
            f"{code} kept its names, detail: {detail}"
        )


# --------------------------------------------------------------------------- T03


def test_P3_S02_T03_version_rows_only_for_added_and_changed_concepts(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    """The same CIP releases. The new release has a version row for each added and each changed
    code and for no other (the count equals added + changed); a removed code gets none. "What did
    concept X look like in release R" is the latest version with release_id <= R. The diff leaves
    v1 active and v2 `validated` (P3-S04 applies)."""
    with cip_world(refdb, work_db, tmp_path) as w:
        r = diff(w.env, CIP, CIP_V2)
        in_v2 = version_ids(w.ref_url, w.v2_id)
        in_v1 = version_ids(w.ref_url, w.v1_id)
        views = {
            (code, rid): look_like(w.ref_url, CIP, code, rid)
            for code in ("01.0101", "01.0102", "01.0104", "01.0105")
            for rid in (w.v1_id, w.v2_id)
            if not (code == "01.0105" and rid == w.v1_id)  # added in v2: nothing before
        }
        no_version_before = rows_of(
            w.ref_url,
            "SELECT 1 FROM ref.external_concept_version v JOIN ref.external_concept c "
            "ON c.concept_id = v.concept_id WHERE c.external_id = '01.0105' AND v.release_id <= %s",
            (w.v1_id,),
        )
        row2 = release_row(w.ref_url, CIP, CIP_V2)
        active = active_release(w.ref_url, CIP)

    assert r.returncode == 0, f"`std release diff` exited {r.returncode}:\n{out(r)[-2000:]}"
    changed_or_added = sorted(CIP_ADDED + CIP_RENAMED)
    assert in_v2 == changed_or_added, (
        f"version rows of the new release: {in_v2}; planted added + changed: {changed_or_added}"
    )
    assert len(in_v2) == len(CIP_ADDED) + len(CIP_RENAMED), "count must equal added + changed"
    assert in_v1 == sorted(CIP_CODES), f"the diff changed the version rows of v1: {in_v1}"
    assert no_version_before == [], "an added code has a version row before the new release"
    # Looked up as of each release: unchanged and removed codes show v1, a renamed code its title
    # of that release, an added code only exists in v2.

    def title(content: dict[str, Any]) -> str:
        return str(content["names"][0]["text"])

    assert views[("01.0102", w.v2_id)][0] == w.v1_id, "unchanged: latest version <= v2 is v1's"
    assert views[("01.0104", w.v2_id)][0] == w.v1_id, "removed: latest version <= v2 is v1's"
    assert title(views[("01.0101", w.v1_id)][1]) == cip_title_v1("01.0101")
    assert title(views[("01.0101", w.v2_id)][1]) == cip_title_v2("01.0101")
    assert views[("01.0105", w.v2_id)][0] == w.v2_id
    assert row2 is not None and row2["status"] == "validated", f"v2 after the diff: {row2}"
    assert active == w.v1_id, f"the diff activated release {active}, v1 is {w.v1_id}"


# --------------------------------------------------------------------------- X01, X02

RELEASE_DIFF_COLUMNS = {
    "release_id": "integer",
    "external_id": "text",
    "change": "text",
    "detail": "jsonb",
}  # 40-phase-3.md P3-S02 Storage: ref.release_diff(release_id, external_id, change, detail)


def test_P3_S02_X01_release_diff_table_has_the_planned_columns(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    with fresh_stdref(refdb, work_db, tmp_path / "env", tmp_path / "data") as (_env, ref_url):
        found = dict(
            rows_of(
                ref_url,
                "SELECT column_name, data_type FROM information_schema.columns "
                "WHERE table_schema = 'ref' AND table_name = 'release_diff'",
            )
        )
    assert found == RELEASE_DIFF_COLUMNS, (
        f"ref.release_diff has columns {found}, the plan says {RELEASE_DIFF_COLUMNS}"
    )


def test_P3_S02_X02_diff_of_a_release_that_was_not_loaded_fails_and_names_the_fix(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    """A version that `std refdata load` never staged cannot be diffed: exit 1, a message that says
    to load it first (J11), and no release_diff row."""
    with fresh_stdref(refdb, work_db, tmp_path / "env", tmp_path / "data") as (env, ref_url):
        r = diff(env, CIP, "never-loaded")
        n = rows_of(ref_url, "SELECT count(*) FROM ref.release_diff")[0][0]

    assert r.returncode == 1, f"exit code {r.returncode}, expected 1:\n{out(r)[-2000:]}"
    assert "std refdata load" in out(r), f"the message does not name the fix:\n{out(r)[-2000:]}"
    assert n == 0, f"{n} release_diff rows after a failed diff"
