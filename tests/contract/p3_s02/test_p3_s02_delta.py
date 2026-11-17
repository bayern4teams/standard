"""P3-S02 contract tests T01 and T04: the diff of delta releases (40-phase-3.md P3-S02, Delta
sources; D23, #17).

A delta release is a staged release that holds only the changed records, plus a deletes list; the
diff applies only to those records. The tests plant a small full release (v1, loaded and active)
and a delta folder under `releases/<source>/<version>/` in the format of the source's real delta
files, then run `std release diff --delta`. T01 also reads the live GLEIF golden-copy API (public
metadata, no data file) for the delta keys the plan says to check. Outcomes are read with the
test's own SQL (D1). The surface the plan does not name is in `p3_s02_world.py` and
evidence/P3-S02/progress.md.
"""

from __future__ import annotations

from pathlib import Path
from random import Random
from typing import Any

import httpx
from contract.p0_s07.p0_s07_refdata import (
    active_release,
    fresh_stdref,
    load_first,
    out,
    release_row,
)
from contract.p0_s09.p0_s09_refdata import (
    RR_PARENT_TYPE,
    gleif_records,
    gleif_relationships,
    write_gleif_release,
)
from contract.p0_s10.p0_s10_refdata import write_geonames_release
from p3_s02_world import (
    GLEIF_API,
    GLEIF_DELTA_KEYS,
    concept_status,
    csv_lines,
    diff,
    diff_rows,
    entity_snapshot,
    listed,
    name_pairs,
    rows_of,
    version_ids,
    write_geonames_delta,
    write_gleif_delta,
)
from support.cli import run_std
from support.containers import PgServer, WorkDb

# --------------------------------------------------------------------------- T01

GLEIF_V1, GLEIF_V2 = "2026-11-17-s02", "2026-11-18-s02-delta"


def test_P3_S02_T01_gleif_delta_changes_exactly_the_leis_of_the_delta_file(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path, rng: Random
) -> None:
    """v1 holds 14 LEIs. The 24 h delta lists 3: two LEIs renamed and one new one (with a parent).
    The diff changes exactly the LEIs of the delta file (counted from the file); the other 11 are
    not listed, no LEI is `removed` (a delta lists no absent record), and the new release has a
    version row for the 3 only. The live API of GLEIF has the delta keys the plan uses."""
    records = gleif_records(rng, 14)
    rels = gleif_relationships(rng, records)
    children = {x["child"] for x in rels}
    # A delta's rr file lists changed relationships only, so the renamed LEIs have none (their
    # relations stay as they are): pick two that no rr row names as a child.
    free = [x for x in records if x["lei"] not in children]
    assert len(free) >= 2, "the generated releases have no two LEIs without a relationship"
    old = free[:2]
    renamed = [dict(x, legal=x["legal"] + " (renamed)") for x in old]
    added = gleif_records(rng, 8)[0]
    assert added["lei"] not in {x["lei"] for x in records}
    delta_rels = [
        {
            "child": added["lei"],
            "parent": records[0]["lei"],
            "type": RR_PARENT_TYPE,
            "status": "ACTIVE",
        }
    ]
    data_dir = tmp_path / "data"
    write_gleif_release(data_dir, GLEIF_V1, records, rels)
    folder = write_gleif_delta(data_dir, GLEIF_V2, [*renamed, added], delta_rels)
    (lei2,) = [p for p in folder.glob("*.zip") if "-lei2-" in p.name]
    header, data = csv_lines(lei2)
    in_file = [row[header.index("LEI")] for row in data]  # counted from the delta file

    with fresh_stdref(refdb, work_db, tmp_path / "env", data_dir) as (env, ref_url):
        v1_id = load_first(env, ref_url, "gleif", GLEIF_V1)
        r = diff(env, "gleif", GLEIF_V2, delta=True)
        row = release_row(ref_url, "gleif", GLEIF_V2)
        found = diff_rows(ref_url, "gleif", GLEIF_V2)
        v2_versions = version_ids(ref_url, int(row["release_id"])) if row else []
        active = active_release(ref_url, "gleif")

    assert r.returncode == 0, (
        f"`std release diff --source gleif --version {GLEIF_V2} --delta` exited {r.returncode}:\n"
        f"{out(r)[-2000:]}"
    )
    assert len(in_file) == 3, f"the planted delta file lists {in_file}"
    changes = listed(found)
    assert sorted(changes) == sorted(in_file), (
        f"the diff lists {sorted(changes)}; the delta file lists {sorted(in_file)}"
    )
    assert len(changes) == len(in_file) == 3
    assert "removed" not in changes.values(), f"a delta lists no absent record: {changes}"
    assert changes == {x["lei"]: "changed" for x in renamed} | {added["lei"]: "added"}, changes
    for was, now in zip(old, renamed, strict=True):
        detail = found[now["lei"]][1]
        assert name_pairs(detail, "added") == {(now["legal"], "gleif_legal")}, detail
        assert name_pairs(detail, "removed") == {(was["legal"], "gleif_legal")}, detail
    assert v2_versions == sorted(in_file), (
        f"version rows of the delta release: {v2_versions}; the delta file lists {sorted(in_file)}"
    )
    assert row is not None and row["status"] == "validated", f"delta release after diff: {row}"
    assert active == v1_id, f"the diff activated release {active}, v1 is {v1_id}"

    # The plan's key check (stop and ask the owner when a key is absent): the 24 h delta URLs of
    # `lei2` and `rr` are in the golden-copy API's `delta_files`.
    response = httpx.get(GLEIF_API, timeout=60)
    response.raise_for_status()
    data_api: dict[str, Any] = response.json()["data"]
    for file in ("lei2", "rr"):
        node: Any = data_api
        for key in (file, *GLEIF_DELTA_KEYS):
            assert isinstance(node, dict) and key in node, (
                f"the GLEIF API has no data.{file}.{'.'.join(GLEIF_DELTA_KEYS)} (missing {key!r}); "
                "stop and ask the owner (40-phase-3.md P3-S02)"
            )
            node = node[key]
        assert isinstance(node, str) and node.startswith("https://"), (
            f"delta url of {file}: {node!r}"
        )


# --------------------------------------------------------------------------- T04

GN_V1, GN_DELTA, GN_DATE = "2026-11-17-s02", "2026-11-18-s02-delta", "2026-11-18"
NEW_NAME, ALT_NAME = "Renamed by the delta", "Alt added by the delta"
ENTITY_OF_SQL = (
    "SELECT c.external_id, e.entity_id, e.status FROM ref.entity e "
    "JOIN ref.external_concept c ON c.concept_id = e.seed_concept_id "
    "JOIN ref.authority a ON a.authority_id = c.authority_id "
    "WHERE a.code = 'geonames' AND c.external_id = ANY(%s) ORDER BY c.external_id"
)


def test_P3_S02_T04_geonames_deletes_remove_the_features_and_leave_their_entities(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path, rng: Random
) -> None:
    """v1 is a generated GeoNames release, loaded and seeded (so every feature has an entity). The
    daily delta deletes two leaf features, renames a third and adds an alternate name. After the
    diff the two features have status `removed` (release ID in the diff detail), no other feature
    does, the diff lists only the three ids of the delta, and no entity table changed by one row
    or one byte: entities change only when P3-S04 decides."""
    data_dir = tmp_path / "data"
    info = write_geonames_release(data_dir, GN_V1, rng)
    parent_ids = {p for ps in info["parents"].values() for p in ps}
    leaves = sorted(
        (g for g, t in info["concepts"].items() if t == "geonames_feature" and g not in parent_ids),
        key=int,
    )
    assert len(leaves) >= 3, f"the generated release has {len(leaves)} leaf features"
    deleted, modified = leaves[:2], leaves[2]
    attrs = info["attributes"][modified]
    fclass, fcode = attrs["feature_code"].split(".")
    mod_row = [modified, NEW_NAME, "Renamed Feature", "", "10.00000", "20.00000", fclass, fcode]
    mod_row += [attrs["country"], "", attrs["admin1"], "", "", "", "100", "", "10", "Etc/UTC"]
    mod_row += ["2026-11-17"]
    alt_row = ["9000001", modified, "en", ALT_NAME, "", "", "", "", "", ""]
    write_geonames_delta(data_dir, GN_DELTA, GN_DATE, deleted, [mod_row], [alt_row])
    old_name = next(t for (t, k) in info["names"][modified] if k == "geonames_name")

    with fresh_stdref(refdb, work_db, tmp_path / "env", data_dir) as (env, ref_url):
        load_first(env, ref_url, "geonames", GN_V1)
        seeded = run_std(["refdata", "seed"], env)
        assert seeded.returncode == 0, (
            f"`std refdata seed` exited {seeded.returncode}:\n{out(seeded)[-2000:]}"
        )
        entities_before = rows_of(ref_url, ENTITY_OF_SQL, (deleted,))
        snapshot_before = entity_snapshot(ref_url)
        r = diff(env, "geonames", GN_DELTA, delta=True)
        row = release_row(ref_url, "geonames", GN_DELTA)
        found = diff_rows(ref_url, "geonames", GN_DELTA)
        status = concept_status(ref_url, "geonames", sorted(info["concepts"]))
        entities_after = rows_of(ref_url, ENTITY_OF_SQL, (deleted,))
        snapshot_after = entity_snapshot(ref_url)
        v2_versions = version_ids(ref_url, int(row["release_id"])) if row else []
        n_removed_rows = rows_of(
            ref_url, "SELECT count(*) FROM ref.release_diff WHERE change = 'removed'"
        )[0][0]

    assert len(entities_before) == 2, f"the seed made no entity for the features: {entities_before}"
    assert r.returncode == 0, (
        f"`std release diff --source geonames --version {GN_DELTA} --delta` exited "
        f"{r.returncode}:\n{out(r)[-2000:]}"
    )
    assert row is not None, "no release row for the delta"
    assert {g for g, s in status.items() if s == "removed"} == set(deleted), (
        f"features with status removed: {[g for g, s in status.items() if s == 'removed']}, "
        f"deleted by the delta: {deleted}"
    )
    assert {s for g, s in status.items() if g not in deleted} == {"active"}, status
    assert listed(found) == dict.fromkeys(deleted, "removed") | {modified: "changed"}, (
        f"the diff lists {listed(found)}; the delta names {deleted} (deleted) and {modified}"
    )
    assert n_removed_rows == 2, f"{n_removed_rows} removed rows in release_diff"
    for gid in deleted:
        assert found[gid][1].get("release_id") == row["release_id"], (
            f"removed {gid}: detail must hold the release ID {row['release_id']}: {found[gid][1]}"
        )
    detail = found[modified][1]
    assert (NEW_NAME, "geonames_name") in name_pairs(detail, "added"), detail
    assert (ALT_NAME, "geonames_alt") in name_pairs(detail, "added"), detail
    assert (old_name, "geonames_name") in name_pairs(detail, "removed"), detail
    assert v2_versions == [modified], f"version rows of the delta: {v2_versions}"
    assert entities_after == entities_before, (
        f"entities of the deleted features changed: {entities_before} -> {entities_after}"
    )
    assert snapshot_after == snapshot_before, "the diff changed an entity table (P3-S04 decides)"
