"""P0-S08 contract tests T05-T06: the O*NET loader and the crosswalk `esco_onet`
(10-phase-0.md P0-S08; 03 §9, #116).

T05 loads the real O*NET 31.0 release alone. Its crosswalk rows then point to an authority with no
active release (`esco`), so they are deferred, not unresolved, and the release still activates
(P0-S07 Staging flow step 3, #192).

T06 loads `isco08`, `esco` and then `onet`, so the ESCO side of the crosswalk can resolve through
the `esco_code` attribute, and compares `ref.concept_crosswalk` with the pairs the test reads from
`ESCO_to_ONET-SOC.xlsx` with openpyxl, mapped to ESCO URIs through the `code` column of
`occupations_en.csv`. Its negative half adds one generated row with an ESCO code that no ESCO
occupation has (03 §9).
"""

from __future__ import annotations

import json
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
    concept_names,
    concept_type_counts,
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
# 10-phase-0.md P0-S08 crosswalk (verified 2026-10-20) and T06.
RESOLVABLE_ROWS = 8626
EMPTY_CODE_ROWS = 1


def _crosswalk(ref_url: str) -> list[tuple[str, str, str, str]]:
    with psycopg.connect(ref_url, autocommit=True) as conn:
        return [tuple(r) for r in conn.execute(CROSSWALK_SQL, ["esco_onet"]).fetchall()]


def _esco_codes(esco: Path) -> dict[str, str]:
    """ESCO occupation `code` -> conceptUri, from occupations_en.csv (the `esco_code` attribute)."""
    _, rows = read_csv(esco / "occupations_en.csv")
    found: dict[str, str] = {}
    dup: set[str] = set()
    for row in rows:
        code = row["code"].strip()
        if code in found:
            dup.add(code)
        found[code] = row["conceptUri"]
    assert not dup, f"occupations_en.csv: codes on more than one occupation {sorted(dup)[:20]}"
    return found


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
    onet_codes = {r[SOC] for r in onet_csv(onet, "occupation_data.csv")}
    pairs = onet_crosswalk(onet)
    empty = [p for p in pairs if not p[0]]
    coded = [p for p in pairs if p[0]]
    assert (len(coded), len(empty)) == (RESOLVABLE_ROWS, EMPTY_CODE_ROWS), (
        f"{ONET_XWALK_FILE}: {len(coded)} rows with an ESCO code and {len(empty)} without, not the "
        f"plan's {RESOLVABLE_ROWS} and {EMPTY_CODE_ROWS}: stop and ask"
    )
    no_esco = sorted({c for c, _ in coded if c not in code_to_uri})
    assert not no_esco, (
        f"{ONET_XWALK_FILE}: {len(no_esco)} ESCO codes that no ESCO occupation has (the plan "
        f"resolves them through esco_code), e.g. {no_esco[:20]}: stop and ask"
    )
    no_onet = sorted({o for _, o in coded if o not in onet_codes})
    assert not no_onet, f"{ONET_XWALK_FILE}: O*NET codes not in occupation_data.csv {no_onet[:20]}"
    want = Counter((code_to_uri[c], o) for c, o in coded)

    with fresh_stdref(refdb, work_db, tmp_path / "env", onet.parents[2]) as (env, ref_url):
        load_first(env, ref_url, "isco08", VERSIONS["isco08"])
        load_first(env, ref_url, "esco", VERSIONS["esco"])
        load_first(env, ref_url, "onet", VERSIONS["onet"])  # active: empty codes do not fail
        rows = _crosswalk(ref_url)
        row = release_row(ref_url, "onet", VERSIONS["onet"])

    assert len(rows) == RESOLVABLE_ROWS, f"{len(rows)} esco_onet rows != {RESOLVABLE_ROWS}"
    wrong_side = [r for r in rows if (r[1], r[3]) != ("esco", "onet")]
    assert not wrong_side, f"esco_onet rows not from esco to onet concepts: {wrong_side[:10]}"
    got = Counter((r[0], r[2]) for r in rows)
    assert got == want, (
        f"esco_onet pairs differ from the file: missing {sorted((want - got).elements())[:10]}, "
        f"unexpected {sorted((got - want).elements())[:10]}"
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

    # Negative half: any other unresolved code fails. One generated row whose ESCO code no ESCO
    # occupation has; the other releases are linked, only the onet folder is changed.
    bad = f"{rng.randrange(10000):04d}.{rng.randrange(1, 100)}"
    while bad in code_to_uri:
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
        r = load(env2, "onet", VERSIONS["onet"])
        row2 = release_row(ref2, "onet", VERSIONS["onet"])

    assert row2 is not None, f"no onet release row after the load:\n{out(r)[-2000:]}"
    assert row2["status"] == "rejected", (
        f"onet with the unresolved ESCO code {bad} ended {row2['status']!r}, not 'rejected':\n"
        f"{out(r)[-2000:]}"
    )
    unresolved = row2["counts"].get("unresolved") if isinstance(row2["counts"], dict) else None
    assert unresolved and bad in json.dumps(unresolved), (
        f"counts.unresolved does not list {bad}: {unresolved}"
    )
    assert bad in out(r), f"the load's message does not name the unresolved code {bad}:\n{out(r)}"
