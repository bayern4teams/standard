"""P0-S08 contract tests T05-T06: the O*NET loader and the crosswalks `esco_onet` and
`isco08_onet` (10-phase-0.md P0-S08; 03 §9, #116, #202, #260).

T05 loads the real O*NET 31.0 release alone. Its crosswalk rows then point to an authority with no
active release (`esco`), so they are deferred, not unresolved, and the release still activates
(P0-S07 Staging flow step 3, #192).

T06 loads `isco08`, `esco` and then `onet`, so the ESCO side of the crosswalk can resolve through
the `esco_code` attribute and the codes without a dot (ISCO-08, 1-4 digits) through the `isco08`
concepts (#202, #260), and
compares `ref.concept_crosswalk` with the pairs the test reads from `ESCO_to_ONET-SOC.xlsx` with
openpyxl: ESCO occupation codes mapped to ESCO URIs through the `code` column of
`occupations_en.csv` (`esco_onet`), codes without a dot checked against `ISCO-08 EN.csv`
(`isco08_onet`). ESCO codes that no ESCO v1.2.1 occupation has are counted in the onet
release counts like the empty code and the load succeeds (owner answer ESCO-3, 2026-11-07: "Count
them, load"; HANDOFF.md, Owner questions). Its generated halves (03 §9): one row with an ESCO code
that no ESCO occupation has is counted and loads (ESCO-3); one row with a code without a dot that
is not an ISCO-08 code of the active isco08 release fails ("any other unresolved code fails").
"""

from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path
from random import Random

import psycopg
import pytest
from contract.p0_s07.p0_s07_refdata import (
    copy_release,
    fresh_stdref,
    load,
    load_first,
    out,
    release_row,
    write_sums_and_manifest,
)
from p0_s08_refdata import (
    ONET_FILES,
    ONET_XWALK_FILE,
    VERSIONS,
    XWALK_ISCO_CODE,
    concept_names,
    concept_type_counts,
    isco08_codes,
    latest_rows,
    link_release,
    onet_crosswalk,
    onet_csv,
    read_csv,
    spec_norm,
)
from support.containers import PgServer, WorkDb, release_dir

SOC = "O*NET-SOC Code"
# ground-truth-guide.md §6.3 (verified 2026-10-19).
ONET_CODE = "15-1252.00"

# --------------------------------------------------------------------------- T05


@pytest.mark.refdata
def test_P0_S08_T05_onet_occupation_titles_and_concept_counts(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    version = VERSIONS["onet"]
    folder = release_dir("onet", version)
    files = {name: onet_csv(folder, name) for name in ONET_FILES}
    rows_per_file = {name: len(rows) for name, rows in files.items()}
    plan_rows = {name: n for name, (_, n) in ONET_FILES.items()}
    assert rows_per_file == plan_rows, (
        f"O*NET row counts {rows_per_file} != the plan's {plan_rows}: stop and ask"
    )
    occupations = {r[SOC]: r for r in files["occupation_data.csv"]}
    assert len(occupations) == 1016, f"{len(occupations)} distinct O*NET-SOC codes, not 1,016"
    assert occupations[ONET_CODE]["Title"] == "Software Developers", occupations[ONET_CODE]
    assert any(
        r[SOC] == ONET_CODE and r["Job Title"] == "Software Engineer"
        for r in files["job_titles.csv"]
    ), f"job_titles.csv has no 'Software Engineer' row for {ONET_CODE}"
    # One concept per distinct Workplace Example; its external_id is a hash of norm_value of the
    # example (P0-S08), so the count by raw text must equal the count by the spec's norm_value,
    # or the plan's rule is ambiguous for this file.
    examples = {r["Workplace Example"] for r in files["software_skills.csv"]}
    normalized = {spec_norm(e) for e in examples}
    assert len(normalized) == len(examples), (
        f"{len(examples)} distinct Workplace Example texts but {len(normalized)} after norm_value: "
        "the concept count is ambiguous, stop and ask"
    )

    with fresh_stdref(refdb, work_db, tmp_path / "env", folder.parents[2]) as (env, ref_url):
        release_id = load_first(env, ref_url, "onet", version)
        counts = concept_type_counts(ref_url, "onet", release_id)
        found = concept_names(ref_url, "onet", release_id, ONET_CODE)

    want_counts = {"onet_occupation": 1016, "onet_software": len(examples)}
    assert counts == want_counts, (
        f"O*NET concepts per type {counts} != {want_counts} (1,016 occupations, one onet_software "
        "per distinct Workplace Example of software_skills.csv)"
    )
    assert found, f"O*NET occupation {ONET_CODE} not loaded"
    assert {t for _, t, _, _, _ in found} == {"onet_occupation"}, found[:1]
    names = {(kind, text) for _, _, _, kind, text in found}
    for want in (("onet_title", "Software Developers"), ("onet_alt_title", "Software Engineer")):
        assert want in names, (
            f"{ONET_CODE} has no name (kind, text) = {want}; names of these kinds: "
            f"{sorted(n for n in names if n[0] in ('onet_title', 'onet_alt_title'))[:40]}"
        )


# --------------------------------------------------------------------------- T06

CROSSWALK_SQL = (
    "SELECT f.external_id, fa.code, t.external_id, ta.code "
    "FROM ref.concept_crosswalk x "
    "JOIN ref.external_concept f ON f.concept_id = x.from_concept "
    "JOIN ref.authority fa ON fa.authority_id = f.authority_id "
    "JOIN ref.external_concept t ON t.concept_id = x.to_concept "
    "JOIN ref.authority ta ON ta.authority_id = t.authority_id "
    "WHERE x.source_code = %s"
)
# 10-phase-0.md P0-S08 crosswalk (re-checked 2026-10-28, #202; split by the dot, #260) and T06.
CODED_ROWS = 8627  # rows with an ESCO/ISCO code
ESCO_ROWS = 7706  # rows with an ESCO occupation code (with a dot): crosswalk esco_onet (#260)
ISCO_ROWS = 921  # rows with an ISCO-08 code (no dot, 1-4 digits): crosswalk isco08_onet (#260)
ISCO4_ROWS = 913  # of those, rows with a 4-digit code (#202)
ISCO4_CODES = 344  # distinct 4-digit codes of those rows (#202)
EMPTY_CODE_ROWS = 1  # the trailer note, reported in counts.unresolved_empty_code
DISTINCT_CODES = 3349  # distinct ESCO/ISCO codes (3,350 with the empty cell)
DISTINCT_ONET = 958  # distinct O*NET codes (959 with the empty cell)
# ESCO-3 (HANDOFF.md, Owner questions): ESCO codes of the crosswalk (made with ESCO v1.1.0) that no
# v1.2.1 occupation has; counted like the empty code, the load succeeds (answer 2026-11-07).
UNMATCHED_ESCO_CODES = 38
UNMATCHED_ESCO_ROWS = 140


def _crosswalk(ref_url: str, source_code: str) -> list[tuple[str, str, str, str]]:
    with psycopg.connect(ref_url, autocommit=True) as conn:
        return [tuple(r) for r in conn.execute(CROSSWALK_SQL, [source_code]).fetchall()]


def _esco_codes(esco: Path) -> dict[str, str]:
    """ESCO occupation `code` -> conceptUri, from occupations_en.csv (the `esco_code` attribute),
    one row per occupation (`latest_rows`, ESCO-2)."""
    _, rows = read_csv(esco / "occupations_en.csv")
    found: dict[str, str] = {}
    dup: set[str] = set()
    for row in latest_rows(rows, "occupations_en.csv"):
        code = row["code"].strip()
        if code in found:
            dup.add(code)
        found[code] = row["conceptUri"]
    assert not dup, f"occupations_en.csv: codes on more than one occupation {sorted(dup)[:20]}"
    return found


def _names_code(text: str, code: str) -> bool:
    """`code` occurs in `text` as a whole code: `1120.2` is not found inside `1120.2.1` or
    `21120.2`."""
    return re.search(rf"(?<![\d.]){re.escape(code)}(?!\d|\.\d)", text) is not None


def _empty_code_count(value: object) -> int | None:
    """The number of rows that `counts.unresolved_empty_code` reports: the plan names the key, not
    its form, so a count and a list of the rows are both read."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, list):
        return len(value)
    return None


@pytest.mark.refdata
def test_P0_S08_T06_esco_onet_crosswalk_rows_and_empty_code(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path, rng: Random
) -> None:
    import openpyxl

    isco = release_dir("isco08", VERSIONS["isco08"])
    esco = release_dir("esco", VERSIONS["esco"])
    onet = release_dir("onet", VERSIONS["onet"])

    code_to_uri = _esco_codes(esco)
    isco_codes = isco08_codes(isco)
    onet_codes = {r[SOC] for r in onet_csv(onet, "occupation_data.csv")}
    pairs = onet_crosswalk(onet)
    empty = [p for p in pairs if not p[0]]
    coded = [p for p in pairs if p[0]]
    isco_rows = [p for p in coded if XWALK_ISCO_CODE.match(p[0])]
    esco_rows = [p for p in coded if not XWALK_ISCO_CODE.match(p[0])]
    isco4 = [c for c, _ in isco_rows if len(c) == 4]
    found = {
        "coded rows": len(coded),
        "ESCO code rows": len(esco_rows),
        "ESCO code rows without a dot": sum("." not in c for c, _ in esco_rows),
        "ISCO code rows": len(isco_rows),
        "4-digit ISCO code rows": len(isco4),
        "distinct 4-digit ISCO codes": len(set(isco4)),
        "empty code rows": len(empty),
        "distinct ESCO/ISCO codes": len({c for c, _ in coded}),
        "distinct O*NET codes": len({o for _, o in coded}),
    }
    plan = {
        "coded rows": CODED_ROWS,
        "ESCO code rows": ESCO_ROWS,
        "ESCO code rows without a dot": 0,  # #260: ESCO occupation codes always have a dot
        "ISCO code rows": ISCO_ROWS,
        "4-digit ISCO code rows": ISCO4_ROWS,
        "distinct 4-digit ISCO codes": ISCO4_CODES,
        "empty code rows": EMPTY_CODE_ROWS,
        "distinct ESCO/ISCO codes": DISTINCT_CODES,
        "distinct O*NET codes": DISTINCT_ONET,
    }
    assert found == plan, f"{ONET_XWALK_FILE}: {found}, not the plan's {plan}: stop and ask"
    unmatched = Counter(c for c, _ in esco_rows if c not in code_to_uri)
    found_unmatched = {"codes": len(unmatched), "rows": sum(unmatched.values())}
    plan_unmatched = {"codes": UNMATCHED_ESCO_CODES, "rows": UNMATCHED_ESCO_ROWS}
    assert found_unmatched == plan_unmatched, (
        f"{ONET_XWALK_FILE}: ESCO codes that no ESCO occupation has {found_unmatched}, not the "
        f"{plan_unmatched} of ESCO-3: stop and ask; codes {sorted(unmatched)[:20]}"
    )
    no_isco = sorted({c for c, _ in isco_rows if c not in isco_codes})
    assert not no_isco, (
        f"{ONET_XWALK_FILE}: codes without a dot that are not ISCO-08 codes of the isco08 release, "
        f"e.g. {no_isco[:20]}: stop and ask"
    )
    no_onet = sorted({o for _, o in coded if o not in onet_codes})
    assert not no_onet, f"{ONET_XWALK_FILE}: O*NET codes not in occupation_data.csv {no_onet[:20]}"
    want = {
        "esco_onet": Counter((code_to_uri[c], o) for c, o in esco_rows if c in code_to_uri),
        "isco08_onet": Counter(isco_rows),
    }
    sides = {"esco_onet": ("esco", "onet"), "isco08_onet": ("isco08", "onet")}
    plan_rows = {"esco_onet": ESCO_ROWS - UNMATCHED_ESCO_ROWS, "isco08_onet": ISCO_ROWS}

    with fresh_stdref(refdb, work_db, tmp_path / "env", onet.parents[2]) as (env, ref_url):
        load_first(env, ref_url, "isco08", VERSIONS["isco08"])
        load_first(env, ref_url, "esco", VERSIONS["esco"])
        # active: the empty code and the ESCO-3 codes are counted, they do not fail
        load_first(env, ref_url, "onet", VERSIONS["onet"])
        rows = {code: _crosswalk(ref_url, code) for code in sides}
        row = release_row(ref_url, "onet", VERSIONS["onet"])

    for code, side in sides.items():
        n = len(rows[code])
        assert n == plan_rows[code], f"{n} {code} rows != {plan_rows[code]}"
        wrong_side = [r for r in rows[code] if (r[1], r[3]) != side]
        assert not wrong_side, (
            f"{code} rows not from {side[0]} to {side[1]} concepts: {wrong_side[:10]}"
        )
        got = Counter((r[0], r[2]) for r in rows[code])
        assert got == want[code], (
            f"{code} pairs differ from the file: missing "
            f"{sorted((want[code] - got).elements())[:10]}, "
            f"unexpected {sorted((got - want[code]).elements())[:10]}"
        )
    assert row is not None
    counts = row["counts"]
    assert isinstance(counts, dict) and "unresolved_empty_code" in counts, (
        f"authority_release.counts of onet has no 'unresolved_empty_code': {counts}"
    )
    assert _empty_code_count(counts["unresolved_empty_code"]) == EMPTY_CODE_ROWS, (
        f"counts.unresolved_empty_code = {counts['unresolved_empty_code']!r}, not "
        f"{EMPTY_CODE_ROWS} row"
    )
    assert not counts.get("unresolved"), f"unresolved codes listed: {counts.get('unresolved')}"
    # ESCO-3: every ESCO code that no occupation has is named in the counts.
    named = json.dumps(counts, ensure_ascii=False)
    not_named = sorted(c for c in unmatched if not _names_code(named, c))
    assert not not_named, (
        f"{len(not_named)} of the {len(unmatched)} ESCO codes that no ESCO occupation has are not "
        f"named in authority_release.counts of onet (ESCO-3: counted like the empty code), e.g. "
        f"{not_named[:10]}; counts: {named[:2000]}"
    )

    # Generated half, ESCO-3: one more row whose ESCO code no ESCO occupation has; it is counted
    # and the load succeeds. The other releases are linked, only the onet folder is changed.
    bad = f"{rng.randrange(10000):04d}.{rng.randrange(1, 100)}"
    while bad in code_to_uri or bad in unmatched:
        bad = f"{rng.randrange(10000):04d}.{rng.randrange(1, 100)}"
    data2 = tmp_path / "data2"
    link_release(isco, data2, "isco08", VERSIONS["isco08"])
    link_release(esco, data2, "esco", VERSIONS["esco"])
    c = copy_release(onet, data2, "onet", VERSIONS["onet"])
    wb = openpyxl.load_workbook(c / ONET_XWALK_FILE)
    wb.worksheets[0].append([bad, "generated row", rng.choice(sorted(onet_codes)), "generated row"])
    wb.save(c / ONET_XWALK_FILE)
    write_sums_and_manifest(c, "onet", VERSIONS["onet"])

    with fresh_stdref(refdb, work_db, tmp_path / "env2", data2) as (env2, ref2):
        load_first(env2, ref2, "isco08", VERSIONS["isco08"])
        load_first(env2, ref2, "esco", VERSIONS["esco"])
        load_first(env2, ref2, "onet", VERSIONS["onet"])  # ESCO-3: counted, not failed
        row2 = release_row(ref2, "onet", VERSIONS["onet"])

    assert row2 is not None
    counts2 = row2["counts"] if isinstance(row2["counts"], dict) else {}
    assert _names_code(json.dumps(counts2, ensure_ascii=False), bad), (
        f"authority_release.counts of onet does not name the generated ESCO code {bad} that no "
        f"ESCO occupation has (ESCO-3): {json.dumps(counts2)[:2000]}"
    )
    assert not counts2.get("unresolved"), (
        f"unresolved codes listed although ESCO-3 counts them: {counts2.get('unresolved')}"
    )

    # Generated half, "any other unresolved code fails": one row with a code without a dot (an
    # ISCO-08 code, #260) that `ISCO-08 EN.csv` does not have, with isco08 active. esco is not
    # loaded, so the ESCO rows are deferred (#192) and only this code is unresolved.
    bad_isco = f"{rng.randrange(1000, 10000)}"
    while bad_isco in isco_codes:
        bad_isco = f"{rng.randrange(1000, 10000)}"
    data3 = tmp_path / "data3"
    link_release(isco, data3, "isco08", VERSIONS["isco08"])
    c = copy_release(onet, data3, "onet", VERSIONS["onet"])
    wb = openpyxl.load_workbook(c / ONET_XWALK_FILE)
    wb.worksheets[0].append(
        [bad_isco, "generated row", rng.choice(sorted(onet_codes)), "generated row"]
    )
    wb.save(c / ONET_XWALK_FILE)
    write_sums_and_manifest(c, "onet", VERSIONS["onet"])

    with fresh_stdref(refdb, work_db, tmp_path / "env3", data3) as (env3, ref3):
        load_first(env3, ref3, "isco08", VERSIONS["isco08"])
        r = load(env3, "onet", VERSIONS["onet"])
        row3 = release_row(ref3, "onet", VERSIONS["onet"])

    assert row3 is not None, f"no onet release row after the load:\n{out(r)[-2000:]}"
    assert row3["status"] == "rejected", (
        f"onet with the unresolved ISCO-08 code {bad_isco} ended {row3['status']!r}, not "
        f"'rejected':\n{out(r)[-2000:]}"
    )
    unresolved = row3["counts"].get("unresolved") if isinstance(row3["counts"], dict) else None
    assert unresolved and bad_isco in json.dumps(unresolved), (
        f"counts.unresolved does not list {bad_isco}: {unresolved}"
    )
    assert bad_isco in out(r), (
        f"the load's message does not name the unresolved code {bad_isco}:\n{out(r)[-3000:]}"
    )
