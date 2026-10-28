"""Red-team attacks on P0-S08 (round 1). Run from the repo root with:

    PYTHONPATH=tests:tests/contract/p0_s08 STD_DATA_DIR=<scratch data> uv run pytest \
        evidence/P0-S08/redteam/attacks.py -p conftest -x -q

The ESCO release is generated here (gate G-ESCO: the real files are missing). Codes of the
generated ESCO occupations come from the real ESCO_to_ONET-SOC.xlsx, so the crosswalk resolves.
"""

from __future__ import annotations

import csv
import io
import json
import shutil
import subprocess
import threading
import zipfile
from pathlib import Path

import openpyxl
import psycopg
import pytest
from contract.p0_s07.p0_s07_refdata import (
    concept_snapshot,
    fresh_stdref,
    load,
    load_first,
    out,
    records,
    release_row,
    write_sums_and_manifest,
)
from p0_s08_refdata import ESCO_HEADERS, link_release, write_esco_csv
from support.cli import run_std
from support.containers import PgServer, WorkDb, release_dir

OCC = "http://data.europa.eu/esco/occupation/"
SK = "http://data.europa.eu/esco/skill/"


def xlsx_codes() -> list[str]:
    onet = release_dir("onet", "31.0")
    wb = openpyxl.load_workbook(onet / "ESCO_to_ONET-SOC.xlsx", read_only=True, data_only=True)
    rows = list(wb.worksheets[0].iter_rows(values_only=True))[4:]
    wb.close()
    # the 8 three-digit rows are ISCO-08 minor groups, not ESCO codes (see a_three_digit_codes.txt); a
    # generated ESCO gets them as occupation codes so that the rest of the crosswalk can be tested
    return sorted({str(r[0]).strip() for r in rows if r[0] and (len(str(r[0]).strip()) != 4)})


def occ_row(i: int, code: str, isco: str | None = None, **kw: str) -> dict[str, str]:
    row = {h: "" for h in ESCO_HEADERS["occupations"]}
    row.update(
        conceptType="Occupation",
        conceptUri=f"{OCC}rt-{i:05d}",
        iscoGroup=isco if isco is not None else (code + "0000")[:4],
        preferredLabel=f"occupation {i}",
        status="released",
        code=code,
    )
    row.update(kw)
    return row


def skill_row(i: int, **kw: str) -> dict[str, str]:
    row = {h: "" for h in ESCO_HEADERS["skills"]}
    row.update(
        conceptType="KnowledgeSkillCompetence",
        conceptUri=f"{SK}rt-{i:05d}",
        preferredLabel=f"skill {i}",
        status="released",
    )
    row.update(kw)
    return row


def world(tmp: Path, esco_version: str | None = "1.2.1", *, onet: bool = True) -> Path:
    """data_dir with real isco08 (+ real onet) linked."""
    d = tmp / "data"
    link_release(release_dir("isco08", "08-2021"), d, "isco08", "08-2021")
    if onet:
        link_release(release_dir("onet", "31.0"), d, "onet", "31.0")
    return d


def esco(
    d: Path,
    occ: dict[str, list[dict[str, str]]],
    sk: dict[str, list[dict[str, str]]],
    version: str = "1.2.1",
    pillar: dict[str, str] | None = None,
    occ_header: list[str] | None = None,
    sk_header: dict[str, list[str]] | None = None,
) -> Path:
    f = d / "releases" / "esco" / version
    f.mkdir(parents=True)
    for lang, rows in occ.items():
        write_esco_csv(f / f"occupations_{lang}.csv", occ_header or ESCO_HEADERS["occupations"], rows)
    for lang, rows in sk.items():
        h = (sk_header or {}).get(lang, ESCO_HEADERS["skills"])
        write_esco_csv(f / f"skills_{lang}.csv", h, rows)
    for lang in occ:
        (f / f"ISCOGroups_{lang}.csv").write_text("conceptType,conceptUri\n")
    for name, text in (pillar or {}).items():
        (f / name).write_text(text, encoding="utf-8")
    write_sums_and_manifest(f, "esco", version)
    return f


def pg(ref_url: str, sql: str, args: list | None = None) -> list:
    with psycopg.connect(ref_url, autocommit=True) as c:
        return c.execute(sql, args or []).fetchall()


def n_concepts(ref_url: str) -> int:
    return pg(ref_url, "SELECT count(*) FROM ref.external_concept WHERE authority_id = (SELECT authority_id FROM ref.authority WHERE code='esco')")[0][0]


def counts_of(ref_url: str, source: str, version: str) -> dict:
    row = release_row(ref_url, source, version)
    return row["counts"] if row else {}


# ---------------------------------------------------------------- step attack: unknown column (T07 variants)


@pytest.mark.parametrize("variant", ["extra_fr_skills", "reordered", "missing_code", "renamed"])
def test_A01_header_differences_stop_and_insert_nothing(refdb: PgServer, work_db: WorkDb, tmp_path: Path, variant: str) -> None:
    d = world(tmp_path)
    oh = list(ESCO_HEADERS["occupations"])
    shk: dict[str, list[str]] = {}
    occ = {"en": [occ_row(1, "2512.1")], "fr": [occ_row(1, "2512.1")]}
    sk = {"en": [skill_row(1)], "fr": [skill_row(1, extraColumn="x")]}
    if variant == "extra_fr_skills":
        shk["fr"] = [*ESCO_HEADERS["skills"], "extraColumn"]
        sk["fr"][0]["extraColumn"] = "x"
        want = "extraColumn"
    elif variant == "reordered":
        oh[2], oh[3] = oh[3], oh[2]
        want = "iscoGroup"
    elif variant == "missing_code":
        oh.remove("code")
        want = "code"
    else:
        oh[oh.index("iscoGroup")] = "iscoGroupUri"
        want = "iscoGroupUri"
    esco(d, occ, sk, occ_header=oh, sk_header=shk)
    with fresh_stdref(refdb, work_db, tmp_path / "env", d) as (env, ref_url):
        load_first(env, ref_url, "isco08", "08-2021")
        r = load(env, "esco", "1.2.1")
        row = release_row(ref_url, "esco", "1.2.1")
        assert r.returncode != 0, out(r)[-800:]
        assert want in out(r) or want in json.dumps(row["counts"] if row else {}), out(r)[-1500:]
        assert row is None or row["status"] not in ("validated", "active"), row
        assert n_concepts(ref_url) == 0
    print("A01", variant, "exit", r.returncode, out(r)[-400:])


# ---------------------------------------------------------------- status, iscoGroup, duplicates


@pytest.mark.parametrize("status", ["deprecated", "", "Released", "released "])
def test_A02_status_other_than_released_stops(refdb: PgServer, work_db: WorkDb, tmp_path: Path, status: str) -> None:
    d = world(tmp_path)
    esco(d, {"en": [occ_row(1, "2512.1"), occ_row(2, "2512.2", status=status)]}, {"en": [skill_row(1)]})
    with fresh_stdref(refdb, work_db, tmp_path / "env", d) as (env, ref_url):
        load_first(env, ref_url, "isco08", "08-2021")
        r = load(env, "esco", "1.2.1")
        row = release_row(ref_url, "esco", "1.2.1")
        assert r.returncode != 0
        assert "status" in out(r) or "status" in json.dumps(row["counts"] if row else {})
        assert n_concepts(ref_url) == 0
    print("A02", repr(status), out(r)[-300:])


@pytest.mark.parametrize(
    "isco,ok",
    [("251", False), ("25120", False), ("C2512", False), ("2512x", False), ("", False), ("２５１２", False),
     ("http://data.europa.eu/esco/isco/c2512", False), ("http://data.europa.eu/esco/isco/C2512", True), (" 2512 ", True)],
)
def test_A03_isco_group_forms(refdb: PgServer, work_db: WorkDb, tmp_path: Path, isco: str, ok: bool) -> None:
    d = world(tmp_path)
    esco(d, {"en": [occ_row(1, "2512.1", isco=isco)]}, {"en": [skill_row(1)]})
    with fresh_stdref(refdb, work_db, tmp_path / "env", d) as (env, ref_url):
        load_first(env, ref_url, "isco08", "08-2021")
        r = load(env, "esco", "1.2.1")
        row = release_row(ref_url, "esco", "1.2.1")
        if ok:
            assert r.returncode == 0, out(r)[-800:]
            rec = records(ref_url, "esco", row["release_id"])[f"{OCC}rt-00001"]["content"]
            assert rec["relations"] == [{"type": "parent", "target_authority": "isco08", "target_external_id": "2512"}], rec
            print("A03 ok", repr(isco), rec["attributes"])
        else:
            assert r.returncode != 0, out(r)[-500:]
            assert n_concepts(ref_url) == 0
            print("A03 stop", repr(isco), out(r)[-300:])


def test_A04_isco_differs_between_languages_stops(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> None:
    d = world(tmp_path)
    esco(d, {"en": [occ_row(1, "2512.1")], "fr": [occ_row(1, "2512.1", isco="2511")]}, {"en": [skill_row(1)], "fr": [skill_row(1)]})
    with fresh_stdref(refdb, work_db, tmp_path / "env", d) as (env, ref_url):
        load_first(env, ref_url, "isco08", "08-2021")
        r = load(env, "esco", "1.2.1")
        assert r.returncode != 0 and "iscoGroup" in out(r), out(r)[-600:]
    print("A04", out(r)[-300:])


def test_A05_duplicate_uri_and_both_files(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> None:
    d = world(tmp_path)
    esco(d, {"en": [occ_row(1, "2512.1"), occ_row(1, "2512.2")]}, {"en": [skill_row(1)]})
    d2 = world(tmp_path / "b")
    esco(d2, {"en": [occ_row(1, "2512.1")]}, {"en": [skill_row(1, conceptUri=f"{OCC}rt-00001")]})
    for data, tag in ((d, "dup-in-file"), (d2, "occ-and-skill")):
        with fresh_stdref(refdb, work_db, tmp_path / ("env" + tag), data) as (env, ref_url):
            load_first(env, ref_url, "isco08", "08-2021")
            r = load(env, "esco", "1.2.1")
            assert r.returncode != 0, tag
            assert n_concepts(ref_url) == 0
        print("A05", tag, out(r)[-250:])


# ---------------------------------------------------------------- skill pillar file


PILLAR = "conceptType,conceptUri,broaderType,broaderUri\nKnowledgeSkillCompetence,{c},SkillGroup,{p}\n"


def test_A06_pillar_variants(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> None:
    sk = {"en": [skill_row(1), skill_row(2)]}
    cases = {
        "valid-skill-parent": (PILLAR.format(c=f"{SK}rt-00001", p=f"{SK}rt-00002"), True),
        "parent-is-skill-group-outside-skills-file": (PILLAR.format(c=f"{SK}rt-00001", p=f"{SK}group-S1"), False),
        "self-parent": (PILLAR.format(c=f"{SK}rt-00001", p=f"{SK}rt-00001"), None),
        "cycle": (PILLAR.format(c=f"{SK}rt-00001", p=f"{SK}rt-00002") + f"KnowledgeSkillCompetence,{SK}rt-00002,SkillGroup,{SK}rt-00001\n", None),
        "wrong-header": ("conceptUri,parentUri\n" + f"{SK}rt-00001,{SK}rt-00002\n", False),
    }
    for tag, (text, ok) in cases.items():
        d = world(tmp_path / tag)
        esco(d, {"en": [occ_row(1, "2512.1")]}, sk, pillar={"broaderRelationsSkillPillar_en.csv": text})
        with fresh_stdref(refdb, work_db, tmp_path / ("env" + tag), d) as (env, ref_url):
            load_first(env, ref_url, "isco08", "08-2021")
            r = load(env, "esco", "1.2.1")
            row = release_row(ref_url, "esco", "1.2.1")
            parents = pg(ref_url, "SELECT count(*) FROM ref.external_concept_version WHERE jsonb_array_length(content->'parents') > 0") if row and row["status"] == "active" else None
            print("A06", tag, "exit", r.returncode, "status", row and row["status"], "parents", parents, out(r)[-250:].replace("\n", " | "))
            if ok is True:
                assert r.returncode == 0
            if ok is False:
                assert r.returncode != 0


# ---------------------------------------------------------------- own attack 1: duplicate esco code


def test_A07_duplicate_esco_code_is_loud(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> None:
    codes = xlsx_codes()
    d = world(tmp_path)
    esco(d, {"en": [occ_row(1, codes[0]), occ_row(2, codes[0]), *[occ_row(i + 3, c) for i, c in enumerate(codes[1:])]]}, {"en": [skill_row(1)]})
    with fresh_stdref(refdb, work_db, tmp_path / "env", d) as (env, ref_url):
        load_first(env, ref_url, "isco08", "08-2021")
        load_first(env, ref_url, "esco", "1.2.1")
        r = load(env, "onet", "31.0")
        row = release_row(ref_url, "onet", "31.0")
        xw = pg(ref_url, "SELECT f.external_id, count(*) FROM ref.concept_crosswalk x JOIN ref.external_concept f ON f.concept_id=x.from_concept WHERE x.source_code='esco_onet' AND f.external_id IN (%s,%s) GROUP BY 1", [f"{OCC}rt-00001", f"{OCC}rt-00002"])
        print("A07 onet errors", str(counts_of(ref_url, "onet", "31.0"))[:1200], out(r)[-600:])
        print("A07 onet exit", r.returncode, "status", row and row["status"], "crosswalk rows for the two concepts sharing", codes[0], ":", xw)
        assert r.returncode != 0 or len(xw) == 2, "silent: one of two concepts with the same code got the crosswalk, the other none"


# ---------------------------------------------------------------- own attack 2: hostile labels


@pytest.mark.parametrize("label", ["a\x00b", "​", "  ", "x\r\ny\r\n", "q\"';DROP TABLE ref.external_concept;--", "‮﻿z", "𝕳𝖊𝖑𝖑𝖔", pytest.param("a" * 1_000_000, id="1MB")])
def test_A08_hostile_labels(refdb: PgServer, work_db: WorkDb, tmp_path: Path, label: str) -> None:
    d = world(tmp_path)
    esco(d, {"en": [occ_row(1, "2512.1", altLabels=label, hiddenLabels=label)]}, {"en": [skill_row(1, altLabels=label)]})
    with fresh_stdref(refdb, work_db, tmp_path / "env", d) as (env, ref_url):
        load_first(env, ref_url, "isco08", "08-2021")
        r = load(env, "esco", "1.2.1")
        row = release_row(ref_url, "esco", "1.2.1")
        trace = "Traceback" in out(r)
        names = pg(ref_url, "SELECT n->>'kind', length(n->>'text') FROM ref.external_concept_version v CROSS JOIN LATERAL jsonb_array_elements(v.content->'names') n WHERE v.release_id=%s", [row["release_id"]]) if row else []
        print("A08", repr(label[:20]), "len", len(label), "exit", r.returncode, "status", row and row["status"], "traceback", trace, "names", sorted(set(names))[:6], out(r)[-200:].replace("\n", " | "))
        assert not trace, out(r)[-1500:]
        assert n_concepts(ref_url) == 0 or r.returncode == 0


# ---------------------------------------------------------------- own attack 3: order independence


def _crosswalk(ref_url: str) -> list:
    return pg(ref_url, "SELECT x.source_code, f.external_id, t.external_id FROM ref.concept_crosswalk x JOIN ref.external_concept f ON f.concept_id=x.from_concept JOIN ref.external_concept t ON t.concept_id=x.to_concept WHERE x.source_code IN ('esco_onet','isco08_onet') ORDER BY 1,2,3")


def test_A09_order_independent(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> None:
    codes = xlsx_codes()
    results = {}
    for order in ("esco-first", "onet-first"):
        d = world(tmp_path / order)
        esco(d, {"en": [occ_row(i, c) for i, c in enumerate(codes)]}, {"en": [skill_row(1)]})
        with fresh_stdref(refdb, work_db, tmp_path / ("env" + order), d) as (env, ref_url):
            load_first(env, ref_url, "isco08", "08-2021")
            seq = ("esco", "onet") if order == "esco-first" else ("onet", "esco")
            for s in seq:
                v = "1.2.1" if s == "esco" else "31.0"
                load_first(env, ref_url, s, v)
            results[order] = _crosswalk(ref_url)
            c = counts_of(ref_url, "onet", "31.0")
            print("A09", order, "onet counts", {k: c.get(k) for k in ("crosswalk_rows", "deferred", "reloaded", "unresolved", "unresolved_empty_code")}, "rows in db", len(results[order]))
    assert results["esco-first"] == results["onet-first"]
    kinds = {}
    for k, *_ in results["esco-first"]:
        kinds[k] = kinds.get(k, 0) + 1
    print("A09 per source_code", kinds)


# ---------------------------------------------------------------- own attack 4: concurrent loads


def test_A10_concurrent_loads_of_one_release(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> None:
    d = world(tmp_path)
    with fresh_stdref(refdb, work_db, tmp_path / "env", d) as (env, ref_url):
        load_first(env, ref_url, "isco08", "08-2021")
        res: list = []
        ts = [threading.Thread(target=lambda: res.append(load(env, "onet", "31.0"))) for _ in range(2)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        rows = pg(ref_url, "SELECT r.release_id, r.status::text FROM ref.authority_release r JOIN ref.authority a USING (authority_id) WHERE a.code='onet'")
        nconc = pg(ref_url, "SELECT count(*) FROM ref.external_concept c JOIN ref.authority a USING (authority_id) WHERE a.code='onet'")[0][0]
        nx = pg(ref_url, "SELECT count(*) FROM ref.concept_crosswalk WHERE source_code='isco08_onet'")[0][0]
        print("A10 exits", [r.returncode for r in res], "release rows", rows, "onet concepts", nconc, "isco08_onet rows", nx)
        for r in res:
            print("A10 out", out(r)[-200:].replace("\n", " | "))
        assert len(rows) == 1 and rows[0][1] == "active"
        assert nconc == 9769


# ---------------------------------------------------------------- dangling ISCO parent (open point 4)


def test_A11_dangling_isco_parent(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> None:
    d = world(tmp_path)
    esco(d, {"en": [occ_row(1, "9999.1", isco="9999")]}, {"en": [skill_row(1)]})
    with fresh_stdref(refdb, work_db, tmp_path / "env", d) as (env, ref_url):
        load_first(env, ref_url, "isco08", "08-2021")
        r = load(env, "esco", "1.2.1")
        row = release_row(ref_url, "esco", "1.2.1")
        has = pg(ref_url, "SELECT count(*) FROM ref.external_concept c JOIN ref.authority a USING (authority_id) WHERE a.code='isco08' AND c.external_id='9999'")[0][0]
        print("A11 esco exit", r.returncode, "status", row and row["status"], "isco08 9999 exists:", has)


# ---------------------------------------------------------------- onet hostile releases


def _onet_zip(path: Path, occ, jt, rt, sw) -> None:
    def csvb(header, rows):
        b = io.StringIO(newline="")
        w = csv.writer(b, lineterminator="\n")
        w.writerow(header)
        w.writerows(rows)
        return b.getvalue()

    with zipfile.ZipFile(path, "w") as z:
        z.writestr("db_31_0_csv/occupation_data.csv", csvb(["O*NET-SOC Code", "Title", "Description"], occ))
        z.writestr("db_31_0_csv/job_titles.csv", csvb(["O*NET-SOC Code", "Title", "Job Title", "Short Title", "Source(s)"], jt))
        z.writestr("db_31_0_csv/sample_of_reported_titles.csv", csvb(["O*NET-SOC Code", "Title", "Reported Job Title", "Shown in My Next Move"], rt))
        z.writestr("db_31_0_csv/software_skills.csv", csvb(["O*NET-SOC Code", "Title", "Workplace Example", "Element ID", "Element Name", "Hot Technology", "In Demand"], sw))


def _xw(path: Path, rows) -> None:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["title"])
    ws.append(["title"])
    ws.append([])
    ws.append(["ESCO/ISCO Code", "ESCO/ISCO Title", "O*NET-SOC 2019 Code", "O*NET-SOC 2019 Title"])
    for r in rows:
        ws.append(r)
    wb.save(path)


def mini_onet(d: Path, occ, jt, rt, sw, xw) -> None:
    f = d / "releases" / "onet" / "31.0"
    f.mkdir(parents=True)
    _onet_zip(f / "db_31_0_csv.zip", occ, jt, rt, sw)
    _xw(f / "ESCO_to_ONET-SOC.xlsx", xw)
    write_sums_and_manifest(f, "onet", "31.0")


ONET_CASES = {
    "software-case-collision": dict(sw=[["11-1011.00", "t", "Python", "1", "e", "Y", "N"], ["11-1011.00", "t", "python", "1", "e", "Y", "N"]]),
    "software-ws-variant": dict(sw=[["11-1011.00", "t", "Git", "1", "e", "Y", "N"], ["11-1011.00", "t", "  Git ", "2", "f", "Y", "N"]]),
    "software-empty-example": dict(sw=[["11-1011.00", "t", "", "1", "e", "Y", "N"]]),
    "dup-occupation-code": dict(occ=[["11-1011.00", "A", "d"], ["11-1011.00", "B", "d"]]),
    "jobtitle-unknown-code": dict(jt=[["99-9999.00", "t", "Ghost", "", "x"]]),
    "empty-job-title": dict(jt=[["11-1011.00", "t", "  ", "", "x"]]),
    "crosswalk-unknown-onet": dict(xw=[["1111", "x", "99-9999.00", "y"]]),
    "crosswalk-empty-esco-with-onet": dict(xw=[["", "x", "11-1011.00", "y"], [None, "note", None, None]]),
    "crosswalk-empty-onet-with-isco": dict(xw=[["1111", "x", None, "y"]]),
}


@pytest.mark.parametrize("case", sorted(ONET_CASES))
def test_A12_onet_hostile(refdb: PgServer, work_db: WorkDb, tmp_path: Path, case: str) -> None:
    base = dict(
        occ=[["11-1011.00", "Chief Executives", "d"]],
        jt=[["11-1011.00", "Chief Executives", "Boss", "", "x"]],
        rt=[["11-1011.00", "Chief Executives", "Big Boss", "N"]],
        sw=[["11-1011.00", "t", "Excel", "1", "e", "Y", "N"]],
        xw=[[None, "note", None, None]],
    )
    base.update(ONET_CASES[case])
    d = world(tmp_path, onet=False)
    mini_onet(d, **base)
    with fresh_stdref(refdb, work_db, tmp_path / "env", d) as (env, ref_url):
        load_first(env, ref_url, "isco08", "08-2021")
        r = load(env, "onet", "31.0")
        row = release_row(ref_url, "onet", "31.0")
        n = pg(ref_url, "SELECT count(*) FROM ref.external_concept c JOIN ref.authority a USING (authority_id) WHERE a.code='onet'")[0][0]
        c = row["counts"] if row else {}
        print("A12", case, "exit", r.returncode, "status", row and row["status"], "concepts", n, "errors", str(c.get("errors"))[:300], "empty", c.get("unresolved_empty_code"), "traceback", "Traceback" in out(r))
        assert "Traceback" not in out(r)


# ---------------------------------------------------------------- D1: own SQL on a real O*NET load


def test_A13_sql_claims_real_onet(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> None:
    d = world(tmp_path)
    with fresh_stdref(refdb, work_db, tmp_path / "env", d) as (env, ref_url):
        load_first(env, ref_url, "isco08", "08-2021")
        rid = load_first(env, ref_url, "onet", "31.0")
        print("A13 concepts per type", pg(ref_url, "SELECT concept_type, count(*) FROM ref.external_concept c JOIN ref.authority a USING (authority_id) WHERE a.code='onet' GROUP BY 1 ORDER BY 1"))
        print("A13 names per kind", pg(ref_url, "SELECT n->>'kind', count(*) FROM ref.external_concept_version v CROSS JOIN LATERAL jsonb_array_elements(v.content->'names') n WHERE v.release_id=%s GROUP BY 1 ORDER BY 1", [rid]))
        print("A13 15-1252.00 names", pg(ref_url, "SELECT n->>'kind', n->>'text' FROM ref.external_concept c JOIN ref.external_concept_version v USING (concept_id) CROSS JOIN LATERAL jsonb_array_elements(v.content->'names') n WHERE c.external_id='15-1252.00' AND n->>'text' IN ('Software Developers','Software Engineer')"))
        print("A13 software with >1 pair", pg(ref_url, "SELECT count(*) FROM ref.external_concept_version v JOIN ref.external_concept c USING (concept_id) WHERE c.concept_type='onet_software' AND v.release_id=%s AND jsonb_array_length(v.content->'attributes'->'element_ids') > 1", [rid]))
        print("A13 software sample", pg(ref_url, "SELECT c.external_id, v.content->'names', v.content->'attributes' FROM ref.external_concept_version v JOIN ref.external_concept c USING (concept_id) WHERE c.concept_type='onet_software' AND v.release_id=%s AND jsonb_array_length(v.content->'attributes'->'element_ids') > 1 LIMIT 1", [rid]))
        print("A13 status/counts", pg(ref_url, "SELECT status::text, counts->'unresolved_empty_code', counts->'deferred', counts->'crosswalk_rows' FROM ref.authority_release WHERE release_id=%s", [rid]))
        print("A13 crosswalk by source", pg(ref_url, "SELECT source_code, count(*), count(match_type) FROM ref.concept_crosswalk GROUP BY 1 ORDER BY 1"))
        print("A13 isco08_onet sample", pg(ref_url, "SELECT f.external_id, t.external_id FROM ref.concept_crosswalk x JOIN ref.external_concept f ON f.concept_id=x.from_concept JOIN ref.external_concept t ON t.concept_id=x.to_concept WHERE x.source_code='isco08_onet' ORDER BY 1,2 LIMIT 3"))
