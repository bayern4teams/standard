"""P0-S09 contract tests T01-T05: the GLEIF, ELF and ROR loaders (10-phase-0.md P0-S09; 03 §9).

All tests read real releases (`refdata`, #116). T01 checks the files only. T02-T05 load with
`std refdata load` into a fresh stdref (`p0_s07_refdata.fresh_stdref`) and compare the outcome,
read with the test's own SQL, with what the test reads from the same files. Facts named by the plan
are checked against the file first, so the oracle itself is proven (L2).

GLEIF parts run before ROR parts: ROR may be missing in the cloud (`release ror/2.14 missing`,
deferred class of 60-cloud-run.md §5), and the GLEIF checks still run first.
"""

from __future__ import annotations

import os
import re
import subprocess
from collections import Counter
from pathlib import Path

import psycopg
import pytest
from contract.p0_s07.p0_s07_refdata import fresh_stdref, load, load_first, out, release_row
from p0_s09_refdata import (
    COUNT_SQL,
    ELF_HEADER,
    GLEIF_COLUMNS,
    GLEIF_TYPE,
    OTHER_NAME,
    ROR_KEYS,
    ROR_TYPE,
    RR_NODES,
    RR_PARENT_TYPE,
    RR_TYPE,
    TRANSLIT_NAME,
    VERSIONS,
    concept_count,
    concepts,
    elf_csv,
    gleif_release,
    gleif_rows,
    gleif_zip,
    ror_records,
)
from support.cli import REPO, TIMEOUT_S, child_env
from support.containers import PgServer, WorkDb, release_dir
from support.evidence import save_json, save_sql

# ground-truth-guide.md §6.3 (verified 2026-10-19).
MSFT_LEI = "INR2EJN1ERAN0W5ZP974"
MSFT_NAME = "MICROSOFT CORPORATION"
MSFT_INDIA_LEI = "8945006U6W5TYUM16C74"

# T04: "below 2 GB", read as decimal gigabytes (the stricter of GB and GiB).
RSS_LIMIT_BYTES = 2_000_000_000
GNU_TIME = Path("/usr/bin/time")
MAX_RSS = re.compile(r"Maximum resident set size \(kbytes\):\s*(\d+)")


def _numbered(header: list[str], pattern: re.Pattern[str]) -> list[int]:
    return sorted(int(m.group(1)) for c in header if (m := pattern.match(c)))


# --------------------------------------------------------------------------- T01


@pytest.mark.refdata
def test_P0_S09_T01_columns_keys_relationship_and_name_types() -> None:
    problems: list[str] = []
    evidence: dict[str, object] = {}

    # GLEIF lei2: the columns the loader uses (10-phase-0.md P0-S09, "Any of these missing").
    folder, version = gleif_release()
    header, rows = gleif_rows(gleif_zip(folder, "lei2"))
    columns = set(header)
    missing = [c for c in GLEIF_COLUMNS if c not in columns]
    other_n = _numbered(header, OTHER_NAME)
    translit_n = _numbered(header, TRANSLIT_NAME)
    if not other_n:
        missing.append("Entity.OtherEntityNames.OtherEntityName.<n>")
    if not translit_n:
        missing.append("Entity.TransliteratedOtherEntityNames.TransliteratedOtherEntityName.<n>")
    other_base = "Entity.OtherEntityNames.OtherEntityName"
    translit_base = "Entity.TransliteratedOtherEntityNames.TransliteratedOtherEntityName"
    for n in other_n:
        missing += [
            c for c in (f"{other_base}.{n}.type", f"{other_base}.{n}.xmllang") if c not in columns
        ]
    for n in translit_n:
        if f"{translit_base}.{n}.type" not in columns:
            missing.append(f"{translit_base}.{n}.type")
    if missing:
        problems.append(f"GLEIF lei2 columns missing: {missing}")

    # Distinct other-name and transliterated-name types (the name kinds gleif_<type> and
    # gleif_translit_<type>), counted over the whole file.
    other_types: Counter[str] = Counter()
    translit_types: Counter[str] = Counter()
    index = {c: i for i, c in enumerate(header)}
    other_ix = [
        index[f"{other_base}.{n}.type"] for n in other_n if f"{other_base}.{n}.type" in index
    ]
    translit_ix = [
        index[f"{translit_base}.{n}.type"]
        for n in translit_n
        if f"{translit_base}.{n}.type" in index
    ]
    data_rows = 0
    for row in rows:
        data_rows += 1
        for i in other_ix:
            if row[i]:
                other_types[row[i]] += 1
        for i in translit_ix:
            if row[i]:
                translit_types[row[i]] += 1
    evidence["gleif"] = {
        "version": version,
        "data_rows": data_rows,
        "other_name_columns": len(other_n),
        "translit_name_columns": len(translit_n),
        "other_name_types": dict(other_types),
        "translit_name_types": dict(translit_types),
    }

    # GLEIF rr: the distinct relationship types; the parent rule needs IS_DIRECTLY_CONSOLIDATED_BY
    # and the start (child) and end (parent) node columns.
    rr_header, rr_rows = gleif_rows(gleif_zip(folder, "rr"))
    rr_missing = [c for c in (RR_TYPE, *RR_NODES) if c not in rr_header]
    rr_types: Counter[str] = Counter()
    if rr_missing:
        problems.append(f"GLEIF rr columns missing: {rr_missing}; columns are {rr_header}")
    else:
        i = rr_header.index(RR_TYPE)
        for row in rr_rows:
            rr_types[row[i]] += 1
        if RR_PARENT_TYPE not in rr_types:
            problems.append(f"GLEIF rr has no {RR_PARENT_TYPE} rows; types: {sorted(rr_types)}")
    evidence["gleif_rr"] = {"relationship_types": dict(rr_types), "rows": sum(rr_types.values())}

    # ELF: the header verified 2026-10-20.
    elf_header, elf_rows = elf_csv(release_dir("gleif_elf", VERSIONS["gleif_elf"]))
    if elf_header != ELF_HEADER:
        problems.append(f"ELF header {elf_header} != the plan's {ELF_HEADER}")
    evidence["elf"] = {"data_rows": len(elf_rows), "header_as_plan": elf_header == ELF_HEADER}
    save_json("t01_formats", evidence)  # written again with ROR below, when ROR is present

    # ROR: the JSON keys of every record.
    records = ror_records(release_dir("ror", VERSIONS["ror"]))
    key_missing = Counter(k for rec in records for k in ROR_KEYS if k not in rec)
    if key_missing:
        problems.append(f"ROR records missing keys (count per key): {dict(key_missing)}")
    evidence["ror"] = {
        "records": len(records),
        "records_missing_key": dict(key_missing),
        "relationship_types": dict(
            Counter(r.get("type") for rec in records for r in rec.get("relationships") or [])
        ),
        "name_types": dict(
            Counter(
                t for rec in records for n in rec.get("names") or [] for t in n.get("types") or []
            )
        ),
        "status": dict(Counter(rec.get("status") for rec in records)),
    }

    save_json("t01_formats", evidence)  # codes and counts only (B6)
    assert not problems, (
        "The GLEIF, ELF or ROR release differs from 10-phase-0.md P0-S09: stop and ask the owner; "
        "the loader is never adapted by guessing.\n" + "\n".join(f"- {p}" for p in problems)
    )


# --------------------------------------------------------------------------- T02


@pytest.mark.refdata
def test_P0_S09_T02_microsoft_lei_and_india_subsidiary_are_different_concepts(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    folder, version = gleif_release()
    header, rows = gleif_rows(gleif_zip(folder, "lei2"))
    ix = {c: header.index(c) for c in ("LEI", "Entity.LegalName", "Entity.LegalAddress.Country")}
    in_file: dict[str, list[str]] = {}
    for row in rows:
        if row[ix["LEI"]] in (MSFT_LEI, MSFT_INDIA_LEI):
            in_file[row[ix["LEI"]]] = row
    assert set(in_file) == {MSFT_LEI, MSFT_INDIA_LEI}, f"LEIs in the file: {sorted(in_file)}"
    assert in_file[MSFT_LEI][ix["Entity.LegalName"]] == MSFT_NAME
    assert in_file[MSFT_LEI][ix["Entity.LegalAddress.Country"]] == "US"
    india_name = in_file[MSFT_INDIA_LEI][ix["Entity.LegalName"]]
    assert india_name.casefold() == "microsoft india corporation", india_name

    with fresh_stdref(refdb, work_db, tmp_path / "env", folder.parents[2]) as (env, ref_url):
        release_id = load_first(env, ref_url, "gleif", version)
        found = concepts(ref_url, "gleif", release_id, [MSFT_LEI, MSFT_INDIA_LEI])

    assert set(found) == {MSFT_LEI, MSFT_INDIA_LEI}, f"loaded LEIs: {sorted(found)}"
    msft, india = found[MSFT_LEI], found[MSFT_INDIA_LEI]
    assert msft["concept_type"] == india["concept_type"] == GLEIF_TYPE, (
        msft["concept_type"],
        india["concept_type"],
    )
    names = {(n.get("text"), n.get("kind")) for n in msft["content"].get("names") or []}
    assert (MSFT_NAME, "gleif_legal") in names, f"names of {MSFT_LEI}: {sorted(names)}"
    assert (msft["content"].get("attributes") or {}).get("country") == "US", msft["content"]
    india_names = {(n.get("text"), n.get("kind")) for n in india["content"].get("names") or []}
    assert (india_name, "gleif_legal") in india_names, f"names of {MSFT_INDIA_LEI}: {india_names}"
    assert msft["concept_id"] != india["concept_id"], "the subsidiary is not a different concept"


# --------------------------------------------------------------------------- T03


@pytest.mark.refdata
def test_P0_S09_T03_gleif_and_ror_concept_counts_equal_the_files(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    folder, version = gleif_release()
    _, rows = gleif_rows(gleif_zip(folder, "lei2"))
    gleif_rows_n = sum(1 for _ in rows)
    data_dir = folder.parents[2]

    with fresh_stdref(refdb, work_db, tmp_path / "env", data_dir) as (env, ref_url):
        gleif_id = load_first(env, ref_url, "gleif", version)
        gleif_n = concept_count(ref_url, "gleif", gleif_id, GLEIF_TYPE)
        save_sql("t03_gleif_count", COUNT_SQL, [(gleif_n, gleif_rows_n)])
        assert gleif_n == gleif_rows_n, (
            f"{gleif_n} {GLEIF_TYPE} concepts, the lei2 file has {gleif_rows_n} data rows"
        )

        ror_folder = release_dir("ror", VERSIONS["ror"])
        ror_n_file = len(ror_records(ror_folder))
        ror_id = load_first(env, ref_url, "ror", VERSIONS["ror"])
        ror_n = concept_count(ref_url, "ror", ror_id, ROR_TYPE)
        save_sql("t03_ror_count", COUNT_SQL, [(ror_n, ror_n_file)])
        assert ror_n == ror_n_file, f"{ror_n} {ROR_TYPE} concepts, the JSON array has {ror_n_file}"


# --------------------------------------------------------------------------- T04


@pytest.mark.refdata
def test_P0_S09_T04_gleif_load_peak_rss_below_2_gb(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    folder, version = gleif_release()
    assert GNU_TIME.is_file() and os.access(GNU_TIME, os.X_OK), (
        f"{GNU_TIME} (GNU time) is not installed: T04 measures the peak RSS with "
        "`/usr/bin/time -v` (10-phase-0.md P0-S09). Fix: install the `time` package on the "
        "test host"
    )
    with fresh_stdref(refdb, work_db, tmp_path / "env", folder.parents[2]) as (env, ref_url):
        # The same command as support.cli.run_std, wrapped in GNU time (03 §1.1, the subprocess).
        cmd = [str(GNU_TIME), "-v", "uv", "run", "--frozen", "--project", str(REPO), "std"]
        cmd += ["refdata", "load", "--source", "gleif", "--version", version]
        r = subprocess.run(
            cmd,
            cwd=env.parent,
            env=child_env(),
            capture_output=True,
            text=True,
            timeout=TIMEOUT_S,
            check=False,
        )
        m = MAX_RSS.search(r.stderr or "")
        assert m, f"no 'Maximum resident set size' in the GNU time output:\n{out(r)[-3000:]}"
        rss_bytes = int(m.group(1)) * 1024
        save_json(
            "t04_gleif_load_rss",
            {
                "max_rss_kbytes": int(m.group(1)),
                "limit_bytes": RSS_LIMIT_BYTES,
                "exit": r.returncode,
            },
        )
        assert r.returncode == 0, (
            f"`std refdata load --source gleif` exited {r.returncode}:\n{out(r)[-3000:]}"
        )
        row = release_row(ref_url, "gleif", version)
        assert row is not None and row["status"] == "active", f"gleif release after load: {row}"

    assert rss_bytes < RSS_LIMIT_BYTES, (
        f"peak RSS of `std refdata load --source gleif` is {rss_bytes} bytes, not below "
        f"{RSS_LIMIT_BYTES} (D12: stream the file, batches of 50,000 to COPY)"
    )


# --------------------------------------------------------------------------- T05


@pytest.mark.refdata
def test_P0_S09_T05_legal_form_rows_equal_elf_data_rows(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    folder = release_dir("gleif_elf", VERSIONS["gleif_elf"])
    header, rows = elf_csv(folder)
    assert header == ELF_HEADER, f"ELF header {header}"

    query = "SELECT count(*) FROM ref.legal_form"
    with fresh_stdref(refdb, work_db, tmp_path / "env", folder.parents[2]) as (env, ref_url):
        r = load(env, "gleif_elf", VERSIONS["gleif_elf"])
        assert r.returncode == 0, (
            f"`std refdata load --source gleif_elf --version {VERSIONS['gleif_elf']}` exited "
            f"{r.returncode}:\n{out(r)[-3000:]}"
        )
        with psycopg.connect(ref_url, autocommit=True) as conn:
            count_row = conn.execute(query).fetchone()
    assert count_row is not None
    save_sql("t05_legal_form_count", query, [(count_row[0], len(rows))])
    assert count_row[0] == len(rows), (
        f"ref.legal_form has {count_row[0]} rows, the ELF file has {len(rows)} data rows"
    )
