"""Unit tests of `standard.refdata.stage` (10-phase-0.md P0-S07): the validation and crosswalk
rules on hand-made records, and `std refdata load` / `status` / `events apply` against a real
Postgres on tiny releases (`release_files.py`), including the reload of deferred crosswalk rows
(#192), which no contract test covers."""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any, cast

import psycopg
import pytest
from release_files import (
    CIP_FILE,
    cip_files,
    csv_text,
    isic4_files,
    isic5_files,
    write_release,
)
from stage_db import fresh_stdref, load, out, query
from support.cli import child_env, run_std
from support.containers import PgServer, WorkDb

from standard import events
from standard.refdata import stage
from standard.refdata.loaders import LoaderError, isco
from standard.refdata.stage import ConceptRecord, Name, Parsed, Rel, XRow

# --------------------------------------------------------------------------- pure rules


def rec(authority: str, code: str, *parents: str, kind: str = "isic_title", text: str = "t"):  # noqa: ANN201
    return ConceptRecord(
        authority=authority,
        external_id=code,
        concept_type="x",
        names=[Name(text=text, lang="en", kind=kind)],
        parents=list(parents),
    )


def parsed(records: list[ConceptRecord], expected: int | None = None) -> Parsed:
    n = len(records) if expected is None else expected
    return Parsed(records=records, crosswalks=[], rows=n, expected=n)


def test_valid_records_have_no_error() -> None:
    assert stage.check_records(parsed([rec("a", "1"), rec("a", "11", "1"), rec("b", "1")])) == []


def test_record_count_must_match_the_files_count() -> None:
    p = parsed([rec("a", "1"), rec("a", "2")], expected=3)
    p.excluded = 1
    assert stage.check_records(p) == [
        "2 records, but the file's 3 data rows (1 excluded by documented rules) give 3"
    ]


def test_duplicate_ids_are_per_authority() -> None:
    errors = stage.check_records(
        parsed([rec("a", "1"), rec("a", "1"), rec("a", "1"), rec("b", "1")])
    )
    assert errors == ["duplicate external_id '1' of a (3 times)"]


def test_parents_must_exist_in_the_same_authority() -> None:
    p = parsed([rec("a", "1"), rec("a", "11", "1"), rec("a", "12", "9"), rec("b", "21", "1")])
    assert stage.check_records(p) == [
        "parent '9' of '12' (a) not found",
        "parent '1' of '21' (b) not found",
    ]


def test_parent_relations_to_another_authority_need_the_target_unless_it_is_deferred() -> None:
    def child(code: str, authority: str = "isco08", kind: str = "parent") -> ConceptRecord:
        r = rec("esco", code)
        r.relations = [Rel(type=kind, target_authority=authority, target_external_id=code)]  # type: ignore[arg-type]
        return r

    records = [child("2512"), child("9999"), child("0000", kind="crosswalk"), child("7", "esco")]
    # isco08 active (or staged in the same release) without 9999: the load fails naming it
    for local, active in (({}, {"isco08": {"2512"}}), ({"isco08": {"2512"}}, {})):
        assert stage.check_relation_parents(records, local, active) == (
            ["parent isco08:9999 of '9999' (esco) not found"],
            [],
        )
    # isco08 has no active release: every link is deferred
    assert stage.check_relation_parents(records, {}, {}) == ([], [])
    # ESCO-6: a target the active release excluded is counted, named, and not an error
    assert stage.check_relation_parents(
        records, {}, {"isco08": {"2512"}}, {"isco08": {"9999", "5"}}
    ) == ([], ["isco08:9999"])


def test_replaced_by_must_exist() -> None:
    old = rec("a", "1")
    old.replaced_by = "2"
    assert stage.check_records(parsed([old, rec("a", "2")])) == []
    assert stage.check_records(parsed([old])) == ["replaced_by '2' of '1' not found"]


def test_blank_names_and_unknown_kinds_are_errors() -> None:
    p = parsed(
        [
            rec("a", "1", text="  \t"),
            rec("a", "2", text=""),
            rec("a", "3", kind="made_up"),
            rec("a", "4", kind="gleif_translit_AUTO", text="ok"),
            rec("a", "5", text="x"),
        ]
    )
    assert stage.check_records(p) == [
        "blank isic_title name of '1' (a)",
        "blank isic_title name of '2' (a)",
        "unknown name kind 'made_up': add it to the trust table after the owner's decision",
    ]


# The kinds of the trust table in 10-phase-0.md P0-S13 (#115, #125), copied from the plan,
# plus the SKOS loader kinds nace_code/nace_title the owner approved afterwards
# (decision-log #290, seed 9003ddf: nace_title common/trusted, nace_code code/trusted).
PLAN_KINDS_TEXT = """
esco_preferred esco_alt esco_hidden isco_title isco_code isic_code cip_code naics_code iscedf_code
isced_code iso639_code isic_title cip_title naics_title iscedf_name isced_name onet_title
onet_alt_title onet_short_title onet_reported_title naics_index onet_software_name gleif_legal
gleif_ALTERNATIVE_LANGUAGE_LEGAL_NAME gleif_PREVIOUS_LEGAL_NAME gleif_TRADING_OR_OPERATING_NAME
ror_display ror_label ror_alias ror_acronym geonames_name geonames_ascii geonames_alt
geonames_alt_preferred geonames_alt_short geonames_code_iata geonames_code_icao geonames_code_unlc
geonames_code_abbr iso3166_code geonames_colloquial geonames_historic cpe_derived_title
cpe_derived_key linguist_name linguist_alias iso639_ref_name wikidata_label wikidata_alias
vocab_label vocab_alias nace_code nace_title
"""
PLAN_KINDS = frozenset(re.findall(r"\w+", PLAN_KINDS_TEXT))


def test_known_kinds_are_the_trust_table_of_p0_s13() -> None:
    assert PLAN_KINDS == stage.KNOWN_KINDS
    assert stage.known_kind("gleif_translit_AUTO_ASCII_TRANSLITERATED_LEGAL_NAME")
    for kind in ("", "isic", "translit_x", "esco", "gleif_translit", "Isic_title"):
        assert not stage.known_kind(kind), kind


def x(source: str, a: str, b: str, left: str = "p", right: str = "q") -> XRow:
    return XRow(source, left, a, right, b)


def test_classify_resolved_deferred_and_unresolved() -> None:
    local = {"p": {"1", "2"}}
    active = {"q": {"9"}, "r": {"7"}}
    rows = [
        x("s", "1", "9"),  # local + active: resolved
        x("s", "2", "9"),  # resolved
        x("s", "1", "8"),  # active authority lacks the code: unresolved
        x("s", "3", "9"),  # local authority lacks the code: unresolved
        x("t", "1", "5", right="n"),  # n has no active release: deferred
        x("t", "1", "5", right="r"),  # r is active, 5 is missing: unresolved
        x("t", "3", "5", right="n"),  # unresolved wins over deferred
    ]
    found = stage.classify(rows, local, active)
    assert found.resolved == [rows[0], rows[1]]
    assert found.deferred == 1
    assert found.unresolved == ["q:8 (s)", "p:3 (s)", "r:5 (t)", "p:3 (t)"]


def test_classify_an_empty_local_set_still_counts_as_known() -> None:
    found = stage.classify([x("s", "1", "9")], {"p": set()}, {"q": {"9"}})
    assert (found.resolved, found.deferred, found.unresolved) == ([], 0, ["p:1 (s)"])


def test_classify_checks_both_sides_of_a_row_in_the_same_authority() -> None:
    row = XRow("s", "p", "1", "p", "2")
    assert stage.classify([row], {"p": {"1", "2"}}, {}).resolved == [row]
    assert stage.classify([row], {"p": {"1"}}, {}).unresolved == ["p:2 (s)"]


def test_classify_finds_the_from_concept_by_its_attribute() -> None:
    aliases = {("p", "code"): {"c1": "u1", "c2": "u2"}}
    row = XRow("s", "p", "c1", "q", "9", from_by="code")
    local, active = {"p": {"u1", "u2"}}, {"q": {"9"}}
    found = stage.classify([row], local, active, aliases)
    assert found.resolved == [XRow("s", "p", "u1", "q", "9")]  # from_by is spent
    unknown = XRow("s", "p", "c3", "q", "9", from_by="code")
    found = stage.classify([unknown], local, active, aliases)  # ESCO-3: counted, not unresolved
    assert (found.unresolved, found.unmatched, found.resolved) == ([], ["p:c3 (s)"], [])
    bad_other_side = XRow("s", "p", "c3", "q", "8", from_by="code")  # any other missing code fails
    found = stage.classify([bad_other_side], local, active, aliases)
    assert (found.unresolved, found.unmatched) == (["p:c3 (s)", "q:8 (s)"], [])
    assert stage.classify([row], {}, {"q": {"9"}}, aliases).deferred == 1  # p is not active


NO_DB = cast("psycopg.Connection[Any]", None)  # a local authority is read from the records only


def test_aliases_of_reads_the_staged_records_of_a_local_authority() -> None:
    r = rec("p", "u1")
    r.attributes = {"code": "c1"}
    row = XRow("s", "p", "c1", "q", "9", from_by="code")
    got = stage.aliases_of(
        NO_DB, [row, x("t", "1", "2")], [r, rec("p", "u2"), rec("o", "u3")], {"p": {"u1", "u2"}}
    )
    assert got == {("p", "code"): {"c1": "u1"}}


def test_aliases_of_stops_when_two_concepts_share_the_attribute_value() -> None:
    a, b = rec("p", "u1"), rec("p", "u2")
    a.attributes = b.attributes = {"code": "c1"}
    row = XRow("s", "p", "c1", "q", "9", from_by="code")
    with pytest.raises(stage.LoadError) as excinfo:
        stage.aliases_of(NO_DB, [row], [a, b], {"p": {"u1", "u2"}})
    message = str(excinfo.value)
    assert "code 'c1'" in message and "u1" in message and "u2" in message
    assert "Fix:" in message


MINIMAL_JSON = (
    '{"attributes":{},"authority":"a","concept_type":"t","external_id":"1","flags":[],'
    '"names":[{"kind":"k","lang":null,"text":"é"}],"parents":[],"relations":[],'
    '"replaced_by":null,"status":"active"}'
)


def test_canonical_json_and_hash_follow_the_stored_definition() -> None:
    record = ConceptRecord(
        authority="a", external_id="1", concept_type="t", names=[Name(text="é", kind="k")]
    )
    assert stage.canonical_json(record) == MINIMAL_JSON
    assert stage.content_hash(record) == hashlib.sha256(MINIMAL_JSON.encode()).hexdigest()


def test_listed_keeps_the_first_items_only() -> None:
    items = [str(i) for i in range(stage.MAX_LISTED + 5)]
    assert stage.listed(items) == items[: stage.MAX_LISTED]
    assert stage.listed(["a"]) == ["a"]


def test_summary_shows_ten_problems_and_counts_the_rest() -> None:
    assert stage.summary(["a", "b"]) == "a; b"
    ten = [str(i) for i in range(10)]
    assert stage.summary(ten) == "; ".join(ten)
    assert stage.summary([*ten, "x"]) == "; ".join(ten) + " (and 1 more)"
    assert stage.summary([*ten, "x", "y"]).endswith("; 9 (and 2 more)")


def test_build_counts_names_every_key() -> None:
    p = Parsed(records=[rec("a", "1")], crosswalks=[x("s", "1", "2")], rows=4, expected=1)
    p.excluded, p.aggregate_code, p.empty_code = 3, 2, 1
    found = stage.Classified(deferred=5)
    counts = stage.build_counts(p, found, ["e"], 7, ["u1", "u2"])
    assert counts == {
        "records": 1, "rows": 4, "excluded": 3, "aggregate_code": 2, "crosswalk_rows": 1,
        "unresolved_empty_code": 1, "deferred": 5, "reloaded": 7,
        "unresolved": ["u1", "u2"], "unresolved_count": 2, "errors": ["e"], "errors_count": 1,
    }  # fmt: skip
    found.unmatched = ["p:c3 (s)"]
    p.counts = {"excluded_parents": ["q:1"]}
    counts = stage.build_counts(p, found, [], 0, [])
    assert counts["unmatched"] == ["p:c3 (s)"] and counts["unmatched_count"] == 1
    assert counts["excluded_parents"] == ["q:1"]


def test_ids_by_authority_groups_external_ids() -> None:
    assert stage.ids_by_authority([rec("a", "1"), rec("b", "1"), rec("a", "2")]) == {
        "a": {"1", "2"},
        "b": {"1"},
    }


def test_parse_release_runs_the_loader_of_the_source(tmp_path: Path) -> None:
    head = ["ISCO-08", "1", "M", "11", "C", "111", "L", "1111", "Leg"]
    folder = write_release(
        tmp_path, "isco08", "08", {isco.FILE: csv_text(isco.HEADER, [head]).encode("cp1252")}
    )
    assert [r.external_id for r in stage.parse_release("isco08", folder).records] == [
        "1", "11", "111", "1111",
    ]  # fmt: skip
    assert set(stage.LOADER_MODULES) == {
        "isco08", "isic4", "isic5", "naics2022", "cip2020", "iscedf2013", "isced2011",
        "esco", "onet", "geonames", "cpe", "linguist", "iso639_3", "psl",
        "gleif", "gleif_elf", "ror", "wikidata", "std_vocab", "nace2", "nace21",
    }  # fmt: skip


def test_verify_stops_on_a_missing_or_wrong_checksum(tmp_path: Path) -> None:
    ok = write_release(tmp_path / "a", "isco08", "1", {"f.csv": b"data", "g.csv": b"more"})
    stage.verify(ok)
    (ok / "g.csv").write_bytes(b"changed")
    mismatch = (
        f"checksum mismatch in {ok}: g.csv. Fix: fetch the release again as a new version; "
        "never edit a release"
    )
    (ok / "f.csv").write_bytes(b"changed")
    with pytest.raises(stage.LoadError) as both:
        stage.verify(ok)
    assert str(both.value).startswith(f"checksum mismatch in {ok}: f.csv, g.csv. Fix")
    (ok / "f.csv").write_bytes(b"data")
    with pytest.raises(stage.LoadError) as changed:
        stage.verify(ok)
    assert str(changed.value) == mismatch
    (ok / "g.csv").unlink()
    with pytest.raises(stage.LoadError) as gone:
        stage.verify(ok)
    assert str(gone.value) == mismatch
    bare = write_release(tmp_path / "b", "isco08", "1", {"f.csv": b"data"}, sums=False)
    with pytest.raises(stage.LoadError) as no_sums:
        stage.verify(bare)
    assert str(no_sums.value) == (
        f"{bare} has no SHA256SUMS. Fix: run `std refdata fetch` or `register-manual` for this "
        "version first"
    )
    (bare / "SHA256SUMS").write_text("not a sums line\n", encoding="utf-8")
    with pytest.raises(stage.LoadError, match="not in sha256sum format"):
        stage.verify(bare)


def test_retrieved_at_comes_from_the_manifest(tmp_path: Path) -> None:
    folder = write_release(tmp_path, "isco08", "1", {"f": b"x"})
    manifest = json.loads((folder / "MANIFEST.json").read_text(encoding="utf-8"))
    assert stage.retrieved_at(folder).isoformat(timespec="seconds") == manifest["retrieved_at"]
    (folder / "MANIFEST.json").write_text("{}", encoding="utf-8")
    with pytest.raises(stage.LoadError) as bad:
        stage.retrieved_at(folder)
    assert str(bad.value) == (
        f"{folder / 'MANIFEST.json'} is missing or unreadable. Fix: fetch the release again"
    )


# --------------------------------------------------------------------------- real database

STRUCTURE = [
    ("A", "Agriculture"), ("01", "Crop"), ("011", "Growing"), ("0111", "Cereals"), ("0112", "Rice"),
]  # fmt: skip


def release_status(ref_url: str, source: str, version: str) -> tuple[int, str, dict[str, object]]:
    [(release_id, status, counts)] = query(
        ref_url,
        "SELECT r.release_id, r.status::text, r.counts FROM ref.authority_release r "
        "JOIN ref.authority a USING (authority_id) WHERE a.code = %s AND r.version = %s",
        [source, version],
    )
    return release_id, status, counts


def crosswalk(ref_url: str) -> list[tuple[str, str, str, int]]:
    return [
        (a, b, c, d)
        for a, b, c, d in query(
            ref_url,
            "SELECT x.source_code, f.external_id, t.external_id, x.source_release_id "
            "FROM ref.concept_crosswalk x "
            "JOIN ref.external_concept f ON f.concept_id = x.from_concept "
            "JOIN ref.external_concept t ON t.concept_id = x.to_concept ORDER BY 2, 3",
        )
    ]


def actions(work_db: WorkDb, release_id: int) -> list[tuple[str, dict[str, object]]]:
    return [
        (a, p)
        for a, p in query(
            work_db.admin_url(),
            "SELECT action, payload FROM work.decision_event "
            "WHERE subject_kind = 'release' AND subject_id = %s ORDER BY event_id",
            [str(release_id)],
        )
    ]


def stage_tables(ref_url: str) -> list[str]:
    return [
        t
        for (t,) in query(
            ref_url,
            "SELECT tablename FROM pg_tables WHERE schemaname = 'ref' AND tablename LIKE 'stage%%' "
            "ORDER BY 1",
        )
    ]


def test_deferred_crosswalk_rows_load_when_the_other_authority_activates(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    data = tmp_path / "data"
    write_release(data, "isic5", "5", isic5_files(STRUCTURE, [("0111", "0111"), (112, 112)]))
    write_release(data, "isic4", "4", isic4_files(STRUCTURE))
    with fresh_stdref(refdb, work_db, tmp_path / "env", data) as (env, ref_url):
        r5 = load(env, "isic5", "5")
        id5, status5, counts5 = release_status(ref_url, "isic5", "5")
        before = crosswalk(ref_url)
        r4 = load(env, "isic4", "4")
        id4, status4, counts4 = release_status(ref_url, "isic4", "4")
        after = crosswalk(ref_url)
        acts = actions(work_db, id4)
    assert (r5.returncode, status5, counts5["deferred"], before) == (0, "active", 2, [])
    assert "2 deferred, 0 deferred rows of other releases loaded" in r5.stdout
    assert (r4.returncode, status4, counts4["reloaded"]) == (0, "active", 2)
    assert "2 deferred rows of other releases loaded" in r4.stdout
    # the reloaded rows belong to the isic5 release that carries them
    assert after == [("isic4_isic5", "0111", "0111", id5), ("isic4_isic5", "0112", "0112", id5)]
    assert [a for a, _ in acts] == ["release.stage", "release.validate", "release.activate"]
    assert acts[2][1] == {"release_id": id4}
    assert acts[0][1] == {"version": "4"}
    assert acts[1][1] == {"ok": True}


def test_deferred_row_with_an_unknown_code_rejects_the_activating_release(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    data = tmp_path / "data"
    write_release(data, "isic5", "5", isic5_files(STRUCTURE, [("0111", "0111"), ("0199", "0111")]))
    write_release(data, "isic4", "4", isic4_files(STRUCTURE))
    with fresh_stdref(refdb, work_db, tmp_path / "env", data) as (env, ref_url):
        assert load(env, "isic5", "5").returncode == 0
        r4 = load(env, "isic4", "4")
        id4, status4, counts4 = release_status(ref_url, "isic4", "4")
        concepts4 = query(
            ref_url,
            "SELECT count(*) FROM ref.external_concept c JOIN ref.authority a USING (authority_id) "
            "WHERE a.code = 'isic4'",
        )
        rows = crosswalk(ref_url)
        acts = actions(work_db, id4)
        stages = stage_tables(ref_url)
    assert r4.returncode == 1
    assert "isic4:0199 (isic4_isic5)" in out(r4)
    assert status4 == "rejected"
    assert counts4["unresolved"] == ["isic4:0199 (isic4_isic5)"]
    assert counts4["unresolved_count"] == 1
    assert concepts4 == [(0,)]
    assert rows == []
    assert [a for a, _ in acts] == ["release.stage", "release.validate", "release.reject"]
    assert acts[1][1] == {"ok": False}
    assert stages == []  # a rejected release leaves no staging table


def test_deferred_rows_are_read_from_files_that_still_match_their_checksums(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    data = tmp_path / "data"
    folder5 = write_release(data, "isic5", "5", isic5_files(STRUCTURE, [("0111", "0111")]))
    write_release(data, "isic4", "4", isic4_files(STRUCTURE))
    with fresh_stdref(refdb, work_db, tmp_path / "env", data) as (env, ref_url):
        assert load(env, "isic5", "5").returncode == 0
        (folder5 / "ISIC_Rev_5_english_structure.csv").write_bytes(b"edited after the load")
        r4 = load(env, "isic4", "4")
        _, status4, counts4 = release_status(ref_url, "isic4", "4")
    assert r4.returncode == 1
    assert "checksum mismatch" in out(r4)
    assert status4 == "rejected"
    assert "checksum mismatch" in str(counts4["errors"])


def test_a_rejected_release_can_be_loaded_again_after_the_file_is_fixed(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    data = tmp_path / "data"
    rows = [["01", "01", "New", "Agri.", "d"], ["01", "01.03", "Renamed", "Plants.", "d"]]
    write_release(data, "cip2020", "2020", cip_files(rows))
    with fresh_stdref(refdb, work_db, tmp_path / "env", data) as (env, ref_url):
        bad = load(env, "cip2020", "2020")
        rid, status, counts = release_status(ref_url, "cip2020", "2020")
        bad_acts = actions(work_db, rid)
        bad_stages = stage_tables(ref_url)
        (data / "releases" / "cip2020" / "2020" / CIP_FILE).write_bytes(
            cip_files([rows[0]])[CIP_FILE]
        )
        write_release_sums(data / "releases" / "cip2020" / "2020")
        good = load(env, "cip2020", "2020")
        rid2, status2, counts2 = release_status(ref_url, "cip2020", "2020")
        good_acts = actions(work_db, rid)
        again = load(env, "cip2020", "2020")
        with psycopg.connect(ref_url, autocommit=True) as conn:
            conn.execute("UPDATE ref.authority_release SET status = 'superseded'")
        old = load(env, "cip2020", "2020")
        stages = stage_tables(ref_url)
    assert bad.returncode == 1
    assert "Action 'Renamed'" in out(bad)
    assert status == "rejected"
    assert "Action 'Renamed'" in str(counts["errors"])
    assert counts["errors_count"] == 1
    assert [a for a, _ in bad_acts] == ["release.stage", "release.reject"]
    assert bad_stages == []
    assert (good.returncode, status2, rid2) == (0, "active", rid)  # the same release row
    assert counts2["errors"] == []
    assert counts2["records"] == 1
    assert [a for a, _ in good_acts] == [
        "release.stage", "release.reject", "release.stage", "release.validate", "release.activate",
    ]  # fmt: skip
    assert again.returncode == 1
    assert again.stderr.endswith(
        "error: cip2020 2020 is already active. Fix: load a new version, or check "
        "`std refdata status`\n"
    )
    assert old.stderr.endswith(
        "error: cip2020 2020 is already superseded. Fix: load a new version, or check "
        "`std refdata status`\n"
    )
    assert good.stdout == (
        "std refdata load: cip2020 2020 active: 1 concepts, 0 crosswalk rows, 0 deferred, "
        "0 deferred rows of other releases loaded\n"
    )
    assert stages == []  # an active release leaves no staging table


def write_release_sums(folder: Path) -> None:
    lines = "".join(
        f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.name}\n"
        for p in sorted(folder.iterdir())
        if p.name not in ("SHA256SUMS", "MANIFEST.json")
    )
    (folder / "SHA256SUMS").write_text(lines, encoding="utf-8")


def test_load_says_how_to_fix_a_bad_request(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    data = tmp_path / "data"
    write_release(data, "cip2020", "2020", cip_files([]), sums=False)
    with fresh_stdref(refdb, work_db, tmp_path / "env", data) as (env, ref_url):
        unknown = load(env, "nope", "1")
        # soc_isco: the only SOURCES entry with no loader (the crosswalk is applied inside the
        # isco08 loader); nace2 gained its SKOS loader in P0-S07, so it no longer fits here.
        no_loader = load(env, "soc_isco", "1")
        no_sums = load(env, "cip2020", "2020")
        no_dir = load(env, "cip2020", "1999")
        with psycopg.connect(ref_url, autocommit=True) as conn:
            conn.execute("DELETE FROM ref.authority WHERE code = 'cip2020'")
        write_release(data, "cip2020", "2021", cip_files([]))
        no_authority = load(env, "cip2020", "2021")
    assert unknown.returncode == 1
    assert "error: unknown source 'nope'. Fix: use one of " in unknown.stderr
    assert no_loader.returncode == 1
    assert no_loader.stderr.endswith(
        "error: no loader for soc_isco in this version. Fix: use one of cip2020, cpe, esco, "
        "geonames, gleif, gleif_elf, isced2011, iscedf2013, isco08, isic4, isic5, iso639_3, "
        "linguist, nace2, nace21, naics2022, onet, psl, ror, wikidata\n"
    )
    assert no_sums.returncode == 1
    release = data / "releases" / "cip2020"
    assert no_sums.stderr.endswith(
        f"error: {release / '2020'} has no SHA256SUMS. Fix: run `std refdata fetch` or "
        "`register-manual` for this version first\n"
    )
    assert no_dir.returncode == 1
    assert f"error: {release / '1999'} has no SHA256SUMS." in no_dir.stderr
    assert no_authority.returncode == 1
    assert no_authority.stderr.endswith(
        "error: authority 'cip2020' is not in ref.authority. Fix: run `std db migrate`\n"
    )


def test_status_lists_every_release_with_its_record_count(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    data = tmp_path / "data"
    rows = [["01", "01", "New", "Agri.", "d"], ["01", "01.03", "New", "Plants.", "d"]]
    write_release(data, "cip2020", "2020", cip_files(rows))
    write_release(data, "cip2020", "2022", cip_files([["01", "01", "Renamed", "Agri.", "d"]]))
    with fresh_stdref(refdb, work_db, tmp_path / "env", data) as (env, ref_url):
        empty = run_std(["refdata", "status"], env)
        assert load(env, "cip2020", "2020").returncode == 0
        write_release(data, "cip2020", "2021", cip_files(rows[:1]))
        assert load(env, "cip2020", "2021").returncode == 0
        assert load(env, "cip2020", "2022").returncode == 1
        full = run_std(["refdata", "status"], env)
        ids = query(ref_url, "SELECT release_id FROM ref.authority_release ORDER BY release_id")
        stages = stage_tables(ref_url)
    assert empty.stdout == "source\tversion\tstatus\trecords\n"
    assert full.stdout == (
        "source\tversion\tstatus\trecords\n"
        "cip2020\t2020\tactive\t2\n"
        "cip2020\t2021\tvalidated\t1\n"
        "cip2020\t2022\trejected\t\n"
    )
    # a validated release keeps its staging tables for Phase 3; active and rejected ones have none
    assert stages == [f"stage_{ids[1][0]}", f"stage_{ids[1][0]}_xw"]


def test_events_carry_the_counts_as_evidence(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    data = tmp_path / "data"
    write_release(data, "cip2020", "2020", cip_files([["01", "01", "New", "Agri.", "d"]]))
    write_release(data, "cip2020", "bad", cip_files([["01", "01", "Renamed", "Agri.", "d"]]))
    with fresh_stdref(refdb, work_db, tmp_path / "env", data) as (env, ref_url):
        assert load(env, "cip2020", "2020").returncode == 0
        assert load(env, "cip2020", "bad").returncode == 1
        good, _, good_counts = release_status(ref_url, "cip2020", "2020")
        bad, _, bad_counts = release_status(ref_url, "cip2020", "bad")
        evidence = query(
            work_db.admin_url(),
            "SELECT subject_id, action, evidence, actor, actor_type FROM work.decision_event "
            "WHERE subject_kind = 'release' AND action <> 'release.stage' ORDER BY event_id",
        )
    assert evidence == [
        (str(good), "release.validate", good_counts, "std refdata load", "system"),
        (str(good), "release.activate", {}, "std refdata load", "system"),
        (str(bad), "release.reject", bad_counts, "std refdata load", "system"),
    ]
    assert good_counts["records"] == 1
    assert bad_counts["errors_count"] == 1


def test_a_failing_activation_is_reported_and_leaves_the_release_validated(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    data = tmp_path / "data"
    write_release(data, "cip2020", "2020", cip_files([["01", "01", "New", "Agri.", "d"]]))
    with fresh_stdref(refdb, work_db, tmp_path / "env", data) as (env, ref_url):
        with psycopg.connect(ref_url, autocommit=True) as conn:
            conn.execute("DROP TABLE ref.concept_crosswalk")
        r = load(env, "cip2020", "2020")
        _, status, _ = release_status(ref_url, "cip2020", "2020")
        [(attempts, last_error)] = query(
            work_db.admin_url(), "SELECT attempts, last_error FROM work.outbox_state"
        )
        # The failing event is the pending activation; its number depends on the events the
        # migrated stdwork already holds (P1-S01 seeds policy.change events), so read it.
        [(activate_id,)] = query(
            work_db.admin_url(),
            "SELECT event_id FROM work.decision_event WHERE action = 'release.activate'",
        )
    assert r.returncode == 1
    assert status == "validated"
    assert attempts == 1
    assert "concept_crosswalk" in last_error
    assert f"error: cip2020 2020: event {activate_id} failed: UndefinedTable: " in r.stderr
    assert r.stderr.rstrip().endswith("Fix the cause, then run `std events apply` again")


def test_activation_handler_is_idempotent_and_refuses_an_unvalidated_release(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    data = tmp_path / "data"
    write_release(data, "cip2020", "2020", cip_files([["01", "01", "New", "Agri.", "d"]]))
    write_release(data, "cip2020", "bad", cip_files([["01", "01", "Renamed", "Agri.", "d"]]))
    with fresh_stdref(refdb, work_db, tmp_path / "env", data) as (env, ref_url):
        assert load(env, "cip2020", "2020").returncode == 0
        assert load(env, "cip2020", "bad").returncode == 1
        good, _, _ = release_status(ref_url, "cip2020", "2020")
        bad, _, _ = release_status(ref_url, "cip2020", "bad")
        before = query(ref_url, "SELECT count(*) FROM ref.external_concept_version")
        with psycopg.connect(ref_url) as ref:
            stage.activate_release(ref, 1, {"release_id": good})  # already active: nothing to do
            with pytest.raises(LookupError) as rejected:
                stage.activate_release(ref, 1, {"release_id": bad})
            with pytest.raises(LookupError) as missing:
                stage.activate_release(ref, 1, {"release_id": 999})
        after = query(ref_url, "SELECT count(*) FROM ref.external_concept_version")
    assert before == after == [(1,)]
    fix = "Fix: run `std refdata load` for it again"
    assert str(rejected.value) == f"release {bad} is rejected, not validated. {fix}"
    assert str(missing.value) == f"release 999 is missing, not validated. {fix}"


def test_events_apply_registers_the_activation_handler(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    """A load that dies between the stdref commit and the stdwork update leaves the activation
    event pending; `std events apply` must know the handler to see it was already applied."""
    data = tmp_path / "data"
    write_release(data, "cip2020", "2020", cip_files([["01", "01", "New", "Agri.", "d"]]))
    command = "import sys; from standard.cli import main; sys.exit(main(sys.argv[1:]))"
    with fresh_stdref(refdb, work_db, tmp_path / "env", data) as (env, ref_url):
        crashed = subprocess.run(
            [sys.executable, "-c", command, "refdata", "load", "--source", "cip2020",
             "--version", "2020"],
            cwd=env.parent,
            env=child_env({events.CRASH_VAR: "1"}),
            capture_output=True,
            text=True,
            timeout=300,
            check=False,
        )  # fmt: skip
        _, status, _ = release_status(ref_url, "cip2020", "2020")
        pending = query(
            work_db.admin_url(), "SELECT count(*) FROM work.outbox_state WHERE applied_at IS NULL"
        )
        applied = run_std(["events", "apply"], env)
        pending_after = query(
            work_db.admin_url(), "SELECT count(*) FROM work.outbox_state WHERE applied_at IS NULL"
        )
    assert crashed.returncode != 0
    assert status == "active"
    assert pending == [(1,)]
    assert applied.returncode == 0, out(applied)
    assert applied.stdout.strip() == "std events apply: 0 applied, 1 already applied"
    assert pending_after == [(0,)]


def test_stage_register_binds_the_activation_handler_under_the_exact_action_name() -> None:
    """`stage.register` binds `activate_release` under the exact action name `release.activate`
    — the registry key IS the name argument. Pop the real key first, register, and only the exact
    name can put `release.activate` back: a mutated name (None / XX..XX / RELEASE.ACTIVATE — the
    x_register 1/5/6 survivors of the scored run) then cannot hide behind the key an earlier
    registration left (the seed.py seam, b426137, owner ruling 2026-12-10 #300)."""
    snapshot = dict(events._HANDLERS)
    try:
        events._HANDLERS.pop("release.activate", None)
        stage.register()
        assert events._HANDLERS.get("release.activate") is stage.activate_release
    finally:
        events._HANDLERS.clear()
        events._HANDLERS.update(snapshot)


# --------------------------------------------------------------------------- red team round 1


def test_verify_refuses_an_empty_sha256sums(tmp_path: Path) -> None:
    """S07-A1b: an interrupted write leaves SHA256SUMS empty; it proves nothing (P0-S06 S06-04)."""
    folder = write_release(tmp_path / "a", "isco08", "1", {"f.csv": b"data"})
    (folder / "SHA256SUMS").write_text("", encoding="utf-8")
    (folder / "f.csv").write_bytes(b"tampered")
    with pytest.raises(stage.LoadError) as empty:
        stage.verify(folder)
    assert str(empty.value) == (
        f"{folder / 'SHA256SUMS'} is empty (an interrupted write leaves it so). Fix: fetch the "
        "release again as a new version; never edit a release"
    )


def rejected_cleanly(
    r: subprocess.CompletedProcess[str], ref_url: str, work_db: WorkDb, version: str
) -> dict[str, object]:
    """The checks every rejection after the release row exists has to pass; returns the counts."""
    rid, status, counts = release_status(ref_url, "cip2020", version)
    assert r.returncode == 1
    assert "Traceback" not in out(r)
    assert "start docker/refdb" not in out(r)  # not an infrastructure message
    assert "Fix:" in r.stderr
    assert status == "rejected"
    assert [a for a, _ in actions(work_db, rid)] == ["release.stage", "release.reject"]
    assert stage_tables(ref_url) == []
    return counts


def test_a_nul_byte_in_a_name_rejects_the_release(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    """S07-O1: PostgreSQL text cannot hold NUL; that is a data error of the release."""
    data = tmp_path / "data"
    write_release(data, "cip2020", "2020", cip_files([["01", "01", "New", "Bad\x00name.", "d"]]))
    with fresh_stdref(refdb, work_db, tmp_path / "env", data) as (env, ref_url):
        r = load(env, "cip2020", "2020")
        counts = rejected_cleanly(r, ref_url, work_db, "2020")
    assert "cip2020 2020 rejected: " in r.stderr
    assert counts["errors_count"] == 1


def test_a_nul_byte_in_an_id_names_the_cause(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    """S07-R2-1: psycopg's client-side error has no diag fields; the message must still say why."""
    data = tmp_path / "data"
    rows = [["01", "01", "New", "Agri.", "d"], ["a\x00", "a\x00", "New", "Nul code.", "d"]]
    write_release(data, "cip2020", "2020", cip_files(rows))
    with fresh_stdref(refdb, work_db, tmp_path / "env", data) as (env, ref_url):
        r = load(env, "cip2020", "2020")
        counts = rejected_cleanly(r, ref_url, work_db, "2020")
    assert "None None" not in r.stderr
    assert "None None" not in str(counts["errors"])
    assert "NUL" in r.stderr


def test_a_corrupt_workbook_rejects_the_release(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    """S07-O2: a truncated download with a matching SHA256SUMS passes verify, breaks the parser."""
    data = tmp_path / "data"
    files = cip_files([["01", "01", "New", "Agri.", "d"]])
    files["CIP2020_SOC2018_Crosswalk.xlsx"] = b"PK\x03\x04 truncated download"
    write_release(data, "cip2020", "2020", files)
    with fresh_stdref(refdb, work_db, tmp_path / "env", data) as (env, ref_url):
        r = load(env, "cip2020", "2020")
        counts = rejected_cleanly(r, ref_url, work_db, "2020")
    assert "BadZipFile" in r.stderr
    assert "CIP2020_SOC2018_Crosswalk.xlsx" in str(counts["errors"]) or str(data) in str(
        counts["errors"]
    )


def test_a_crash_after_activation_leaves_no_staging_table_after_the_next_load(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    """S07-O4: the process died between the stdref commit and the drop of the staging tables."""
    data = tmp_path / "data"
    write_release(data, "cip2020", "2020", cip_files([["01", "01", "New", "Agri.", "d"]]))
    write_release(data, "cip2020", "2021", cip_files([["01", "01", "New", "Agri.", "d"]]))
    command = "import sys; from standard.cli import main; sys.exit(main(sys.argv[1:]))"
    with fresh_stdref(refdb, work_db, tmp_path / "env", data) as (env, ref_url):
        crashed = subprocess.run(
            [sys.executable, "-c", command, "refdata", "load", "--source", "cip2020",
             "--version", "2020"],
            cwd=env.parent,
            env=child_env({events.CRASH_VAR: "1"}),
            capture_output=True,
            text=True,
            timeout=300,
            check=False,
        )  # fmt: skip
        rid, status, _ = release_status(ref_url, "cip2020", "2020")
        leftovers = stage_tables(ref_url)
        again = load(env, "cip2020", "2020")
        after_again = stage_tables(ref_url)
        with psycopg.connect(ref_url, autocommit=True) as conn:  # leftovers of the same kind
            conn.execute(f"CREATE TABLE ref.stage_{rid} (x int)")
        other = load(env, "cip2020", "2021")
        rid_other = release_status(ref_url, "cip2020", "2021")[0]
        after_other = stage_tables(ref_url)
    assert crashed.returncode != 0
    assert status == "active"
    assert leftovers == [f"stage_{rid}", f"stage_{rid}_xw"]
    assert again.returncode == 1
    assert "is already active" in again.stderr
    assert after_again == []
    assert other.returncode == 0  # a later release: validated, keeps its own staging tables
    assert after_other == [f"stage_{rid_other}", f"stage_{rid_other}_xw"]


def test_a_release_that_lost_the_race_to_activate_completes_its_event(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    """S07-O3c: two first loads of one authority both saw no active release. The loser's
    `release.activate` must not fail forever (it would block the whole outbox): it completes and
    leaves the release `validated`."""
    data = tmp_path / "data"
    write_release(data, "cip2020", "2020", cip_files([["01", "01", "New", "Agri.", "d"]]))
    write_release(data, "cip2020", "2021", cip_files([["01", "01", "New", "Agri.", "d"]]))
    with fresh_stdref(refdb, work_db, tmp_path / "env", data) as (env, ref_url):
        assert load(env, "cip2020", "2020").returncode == 0
        assert load(env, "cip2020", "2021").returncode == 0  # validated: a later release
        loser, status, _ = release_status(ref_url, "cip2020", "2021")
        assert status == "validated"
        with psycopg.connect(work_db.admin_url()) as work:
            events.record(
                work, stage.ACTOR, "release.activate", "release", str(loser),
                payload={"release_id": loser},
            )  # fmt: skip
            work.commit()
        applied = run_std(["events", "apply"], env)
        pending = query(
            work_db.admin_url(), "SELECT count(*) FROM work.outbox_state WHERE applied_at IS NULL"
        )
        _, status_after, _ = release_status(ref_url, "cip2020", "2021")
        concepts = query(ref_url, "SELECT count(*) FROM ref.external_concept")
        active = query(ref_url, "SELECT count(*) FROM ref.authority_release WHERE status='active'")
    assert applied.returncode == 0, out(applied)
    assert pending == [(0,)]
    assert status_after == "validated"
    assert concepts == [(1,)]
    assert active == [(1,)]


def test_parse_release_turns_a_library_failure_into_a_loader_error(tmp_path: Path) -> None:
    files = cip_files([["01", "01", "New", "Agri.", "d"]])
    files["CIP2020_SOC2018_Crosswalk.xlsx"] = b"PK\x03\x04 truncated download"
    folder = write_release(tmp_path, "cip2020", "2020", files)
    with pytest.raises(LoaderError) as bad:
        stage.parse_release("cip2020", folder)
    assert str(bad.value) == (
        f"cannot read the files of {folder} (BadZipFile: File is not a zip file). Fix: fetch the "
        "release again as a new version; if it fails again, the publisher's file is damaged: "
        "ask the owner"
    )
