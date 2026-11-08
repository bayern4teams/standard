"""P0-S09 contract tests T01-T06: the GLEIF, ELF and ROR loaders (10-phase-0.md P0-S09; 03 §9).

T01-T05 read real releases (`refdata`, #116). T01 first checks the files (stop on any difference
from the plan), then loads GLEIF and ROR and checks the status and name-kind rules against the
test's own counts from the same files (#203). T02-T05 load with `std refdata load` into a fresh
stdref (`p0_s07_refdata.fresh_stdref`) and compare the outcome, read with the test's own SQL, with
what the test reads from the same files. Facts named by the plan are checked against the file
first, so the oracle itself is proven (L2). T06 (M) loads generated small GLEIF and ROR releases
(03 §9).

GLEIF parts run before ROR parts: ROR may be missing in the cloud (`release ror/2.14 missing`,
deferred class of 60-cloud-run.md §5), and the GLEIF checks still run first.
"""

from __future__ import annotations

import re
import subprocess
import sys
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from random import Random
from typing import Any

import psycopg
import pytest
from contract.p0_s07.p0_s07_refdata import (
    fresh_stdref,
    load,
    load_first,
    names,
    out,
    records,
    release_row,
)
from p0_s09_refdata import (
    COUNT_SQL,
    ELF_HEADER,
    GLEIF_COLUMNS,
    GLEIF_TYPE,
    KINDS_SQL,
    OTHER_BASE,
    OTHER_NAME,
    ROR_KEYS,
    ROR_KINDS,
    ROR_STATUS,
    ROR_TYPE,
    RR_NODES,
    RR_PARENT_TYPE,
    RR_STATUS,
    RR_TYPE,
    STATUS_SQL,
    TRANSLIT_BASE,
    TRANSLIT_NAME,
    VERSIONS,
    concept_count,
    concepts,
    elf_csv,
    elf_records,
    gleif_names,
    gleif_parents,
    gleif_records,
    gleif_relationships,
    gleif_release,
    gleif_rows,
    gleif_status,
    gleif_zip,
    name_kinds,
    ror_names,
    ror_parents,
    ror_records,
    ror_records_generated,
    status_counts,
    write_elf_release,
    write_gleif_release,
    write_psl_release,
    write_ror_release,
)
from support.cli import REPO, TIMEOUT_S, child_env
from support.containers import PgServer, WorkDb, release_dir
from support.evidence import save_json, save_sql

# ground-truth-guide.md §6.3 (verified 2026-10-19).
MSFT_LEI = "INR2EJN1ERAN0W5ZP974"
MSFT_NAME = "MICROSOFT CORPORATION"
MSFT_INDIA_LEI = "8945006U6W5TYUM16C74"

# T04: "2 GB" = 2,000,000,000 bytes (#204).
RSS_LIMIT_BYTES = 2_000_000_000

# T04 measures the load's peak RSS with a wrapper process that runs the command and reports
# getrusage(RUSAGE_CHILDREN).ru_maxrss: KiB on Linux, the kernel's peak RSS of the largest waited
# descendant, the number GNU time prints as "Maximum resident set size (kbytes)" (#204).
RSS_WRAPPER = (
    "import resource, subprocess, sys\n"
    "rc = subprocess.run(sys.argv[1:]).returncode\n"
    "kb = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss\n"
    "print(f'MAXRSS_KB={kb}', file=sys.stderr)\n"
    "sys.exit(rc)\n"
)


def _numbered(header: list[str], pattern: re.Pattern[str]) -> list[int]:
    return sorted(int(m.group(1)) for c in header if (m := pattern.match(c)))


# --------------------------------------------------------------------------- T01


@pytest.mark.refdata
def test_P0_S09_T01_columns_keys_relationship_and_name_types(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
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
        missing.append(f"{OTHER_BASE}.<n>")
    if not translit_n:
        missing.append(f"{TRANSLIT_BASE}.<n>")
    for n in other_n:
        missing += [
            c for c in (f"{OTHER_BASE}.{n}.type", f"{OTHER_BASE}.{n}.xmllang") if c not in columns
        ]
    for n in translit_n:
        if f"{TRANSLIT_BASE}.{n}.type" not in columns:
            missing.append(f"{TRANSLIT_BASE}.{n}.type")
    if missing:
        problems.append(f"GLEIF lei2 columns missing: {missing}")

    # Distinct other-name and transliterated-name types, counted over the whole file; with them
    # the name kinds and statuses the plan's rules give (the oracle of the load below).
    other_types: Counter[str] = Counter()
    translit_types: Counter[str] = Counter()
    registration: Counter[str] = Counter()
    kinds: set[str] = set()
    index = {c: i for i, c in enumerate(header)}
    other_ix = [
        (index[f"{OTHER_BASE}.{n}"], index[f"{OTHER_BASE}.{n}.type"])
        for n in other_n
        if f"{OTHER_BASE}.{n}.type" in index
    ]
    translit_ix = [
        (index[f"{TRANSLIT_BASE}.{n}"], index[f"{TRANSLIT_BASE}.{n}.type"])
        for n in translit_n
        if f"{TRANSLIT_BASE}.{n}.type" in index
    ]
    legal_i = index.get("Entity.LegalName")
    status_i = index.get("Registration.RegistrationStatus")
    data_rows = 0
    for row in rows:
        data_rows += 1
        for v, t in other_ix:
            if row[t]:
                other_types[row[t]] += 1
                if row[v]:
                    kinds.add(f"gleif_{row[t]}")
        for v, t in translit_ix:
            if row[t]:
                translit_types[row[t]] += 1
                if row[v]:
                    kinds.add(f"gleif_translit_{row[t]}")
        if legal_i is not None and row[legal_i]:
            kinds.add("gleif_legal")
        if status_i is not None:
            registration[row[status_i]] += 1
    expected_status: Counter[str] = Counter()
    for value, count in registration.items():
        expected_status[gleif_status(value)] += count
    evidence["gleif"] = {
        "version": version,
        "data_rows": data_rows,
        "other_name_columns": len(other_n),
        "translit_name_columns": len(translit_n),
        "other_name_types": dict(other_types),
        "translit_name_types": dict(translit_types),
        "registration_status": dict(registration),
    }

    # GLEIF rr: the columns found (#206) and the distinct relationship types; the parent rule needs
    # IS_DIRECTLY_CONSOLIDATED_BY and the start (child) and end (parent) node columns.
    rr_header, rr_rows = gleif_rows(gleif_zip(folder, "rr"))
    rr_missing = [c for c in (RR_TYPE, RR_STATUS, *RR_NODES) if c not in rr_header]
    rr_types: Counter[str] = Counter()
    rr_status: Counter[str] = Counter()
    if rr_missing:
        problems.append(f"GLEIF rr columns missing: {rr_missing}; columns are {rr_header}")
    else:
        i, j = rr_header.index(RR_TYPE), rr_header.index(RR_STATUS)
        for row in rr_rows:
            rr_types[row[i]] += 1
            rr_status[f"{row[i]}/{row[j]}"] += 1
        if RR_PARENT_TYPE not in rr_types:
            problems.append(f"GLEIF rr has no {RR_PARENT_TYPE} rows; types: {sorted(rr_types)}")
    evidence["gleif_rr"] = {
        "columns": rr_header,
        "relationship_types": dict(rr_types),
        "type_and_status": dict(rr_status),
        "rows": sum(rr_types.values()),
    }

    # ELF: the header verified 2026-10-20.
    elf_header, elf_rows = elf_csv(release_dir("gleif_elf", VERSIONS["gleif_elf"]))
    if elf_header != ELF_HEADER:
        problems.append(f"ELF header {elf_header} != the plan's {ELF_HEADER}")
    evidence["elf"] = {"data_rows": len(elf_rows), "header_as_plan": elf_header == ELF_HEADER}
    save_json("t01_formats", evidence)  # written again with ROR below; codes and counts only (B6)
    assert not problems, _stop(problems)

    with fresh_stdref(refdb, work_db, tmp_path / "env", folder.parents[2]) as (env, ref_url):
        # Then the rule-derived outcome (#203): the GLEIF status rule and name-kind rules.
        gleif_id = load_first(env, ref_url, "gleif", version)
        got_status = status_counts(ref_url, "gleif", gleif_id, GLEIF_TYPE)
        got_kinds = name_kinds(ref_url, "gleif", gleif_id)
        save_sql("t01_gleif_status", STATUS_SQL, sorted(got_status.items()))
        save_sql("t01_gleif_kinds", KINDS_SQL, [[len(got_kinds), len(kinds)]])
        assert got_status == dict(expected_status), (
            f"{GLEIF_TYPE} concepts per status {got_status}; the status rule over the file's "
            f"RegistrationStatus gives {dict(expected_status)}"
        )
        assert got_kinds == kinds, (
            f"stored GLEIF name kinds {sorted(got_kinds, key=str)}; the name rules over the file "
            f"give {sorted(kinds)}"
        )

        # ROR: the JSON keys of every record.
        ror_folder = release_dir("ror", VERSIONS["ror"])
        ror = ror_records(ror_folder)
        key_missing = Counter(k for rec in ror for k in ROR_KEYS if k not in rec)
        if key_missing:
            problems.append(f"ROR records missing keys (count per key): {dict(key_missing)}")
        ror_status = Counter(rec.get("status") for rec in ror)
        unknown_status = sorted(str(v) for v in ror_status if v not in ROR_STATUS)
        if unknown_status:
            problems.append(f"ROR status values outside the plan's rule: {unknown_status}")
        ror_types = Counter(
            t for rec in ror for n in rec.get("names") or [] for t in n.get("types") or []
        )
        unknown_types = sorted(str(t) for t in ror_types if t not in ROR_KINDS)
        if unknown_types:
            problems.append(f"ROR name types outside the plan's rule: {unknown_types}")
        evidence["ror"] = {
            "records": len(ror),
            "records_missing_key": dict(key_missing),
            "relationship_types": dict(
                Counter(r.get("type") for rec in ror for r in rec.get("relationships") or [])
            ),
            "name_types": dict(ror_types),
            "status": dict(ror_status),
        }
        save_json("t01_formats", evidence)
        assert not problems, _stop(problems)

        # The ROR status and name-kind rules.
        ror_expected: Counter[str] = Counter()
        for ror_value, count in ror_status.items():
            ror_expected[ROR_STATUS[str(ror_value)]] += count
        ror_kinds = {ROR_KINDS[t] for t in ror_types}
        ror_id = load_first(env, ref_url, "ror", VERSIONS["ror"])
        got_ror_status = status_counts(ref_url, "ror", ror_id, ROR_TYPE)
        got_ror_kinds = name_kinds(ref_url, "ror", ror_id)
        save_sql("t01_ror_status", STATUS_SQL, sorted(got_ror_status.items()))
        assert got_ror_status == dict(ror_expected), (
            f"{ROR_TYPE} concepts per status {got_ror_status}; the status rule over the file "
            f"gives {dict(ror_expected)}"
        )
        assert got_ror_kinds == ror_kinds, (
            f"stored ROR name kinds {sorted(got_ror_kinds, key=str)}; the name rules over the file "
            f"give {sorted(ror_kinds)}"
        )


def _stop(problems: list[str]) -> str:
    return (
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
    with fresh_stdref(refdb, work_db, tmp_path / "env", folder.parents[2]) as (env, ref_url):
        # The same command as support.cli.run_std (03 §1.1, the subprocess), under the wrapper.
        cmd = [sys.executable, "-I", "-c", RSS_WRAPPER]
        cmd += ["uv", "run", "--frozen", "--project", str(REPO), "std"]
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
        lines = [ln for ln in (r.stderr or "").splitlines() if ln.startswith("MAXRSS_KB=")]
        assert lines, f"the RSS wrapper printed no MAXRSS_KB line:\n{out(r)[-3000:]}"
        rss_kb = int(lines[-1].split("=", 1)[1])
        rss_bytes = rss_kb * 1024
        save_json(
            "t04_gleif_load_rss",
            {"max_rss_kbytes": rss_kb, "limit_bytes": RSS_LIMIT_BYTES, "exit": r.returncode},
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


# --------------------------------------------------------------------------- T06 (M)

# The fields T06 reads of a stored ConceptRecord for the parent rule: `relations` entries
# `Rel(type='parent', target_authority, target_external_id)` (stage.py), stored in the content.
ELF_SQL = (
    "SELECT elf_code, country, lang, local_name, translit_name, abbreviations, status "
    "FROM ref.legal_form"
)
MIGRATION_SQL = "SELECT slug FROM public.schema_migrations WHERE version = 4"


def _parent_rels(got: dict[str, object]) -> list[tuple[str, str]]:
    """(target_authority, target_external_id) of the `parent` relations of a stored record."""
    content = got["content"]
    assert isinstance(content, dict)
    return sorted(
        (rel.get("target_authority"), rel.get("target_external_id"))
        for rel in content.get("relations") or []
        if rel.get("type") == "parent"
    )


def _attribute_text(got: dict[str, object]) -> str:
    """All attribute values of a stored record as one text (the plan names no attribute key for
    the relationships kept in attributes)."""
    content = got["content"]
    assert isinstance(content, dict)
    return "\n".join(
        v if isinstance(v, str) else "\n".join(map(str, v))
        for v in (content.get("attributes") or {}).values()
    )


def _is_bijection(pairs: set[tuple[Any, Any]]) -> bool:
    """True when (source, stored) pairs map each source to one stored value and back."""
    return len({a for a, _ in pairs}) == len({b for _, b in pairs}) == len(pairs)


def test_P0_S09_T06_generated_releases_status_and_name_kind_rules(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path, rng: Random
) -> None:
    data_dir = tmp_path / "data"
    gleif_version = (
        f"2026-{rng.randint(1, 12):02d}-{rng.randint(1, 28):02d} {rng.randint(0, 23):02d}:00:00"
    )
    ror_version = f"2.14-t{rng.getrandbits(32):08x}"
    elf_version = f"1.6-t{rng.getrandbits(32):08x}"
    gleif_gen = gleif_records(rng, 16)
    rels = gleif_relationships(rng, gleif_gen)
    ror_gen = ror_records_generated(rng, 9)
    elf_gen = elf_records(rng, 8)
    write_gleif_release(data_dir, gleif_version, gleif_gen, rels)
    write_ror_release(data_dir, ror_version, ror_gen)
    write_elf_release(data_dir, elf_version, elf_gen)
    # The ROR loader's offline tldextract reads the PSL file of a psl release (02 §1.1).
    write_psl_release(data_dir, datetime.now(UTC).date().isoformat())

    with fresh_stdref(refdb, work_db, tmp_path / "env", data_dir) as (env, ref_url):
        # `std db migrate` ran in fresh_stdref: the ELF table's migration is stdref/0004_legal_form
        # (0003 is taken by #179, #258).
        with psycopg.connect(ref_url, autocommit=True) as conn:
            migration = conn.execute(MIGRATION_SQL).fetchall()
        assert migration == [("legal_form",)], (
            f"public.schema_migrations version 4 in stdref: {migration}; the plan names "
            "src/standard/migrations/stdref/0004_legal_form.sql"
        )
        gleif_id = load_first(env, ref_url, "gleif", gleif_version)
        gleif_got = records(ref_url, "gleif", gleif_id)
        ror_id = load_first(env, ref_url, "ror", ror_version)
        ror_got = records(ref_url, "ror", ror_id)
        elf_load = load(env, "gleif_elf", elf_version)  # no release status asserted (#206)
        with psycopg.connect(ref_url, autocommit=True) as conn:
            elf_got = conn.execute(ELF_SQL).fetchall() if elf_load.returncode == 0 else []

    # GLEIF: external_id = LEI, concept gleif_lei, the status rule, the name-kind rules.
    want_leis = {rec["lei"] for rec in gleif_gen}
    assert set(gleif_got) == want_leis, (
        f"gleif external_ids {sorted(gleif_got)}, the generated LEIs {sorted(want_leis)}"
    )
    wrong: list[tuple[str, str, object, object]] = []
    for rec in gleif_gen:
        got = gleif_got[rec["lei"]]
        if got["concept_type"] != GLEIF_TYPE:
            wrong.append((rec["lei"], "concept_type", got["concept_type"], GLEIF_TYPE))
        want_status = gleif_status(rec["registration_status"])
        if got["status"] != want_status:
            wrong.append((rec["lei"], rec["registration_status"], got["status"], want_status))
        got_names, want_names = set(names(got)), gleif_names(rec)
        if got_names != want_names:
            wrong.append((rec["lei"], "names", sorted(got_names), sorted(want_names)))
    assert not wrong, (
        f"{len(wrong)} GLEIF records differ from the rules (LEI, what, stored, expected): {wrong}"
    )

    # GLEIF parents (#258): a Rel(type='parent') from the child to the parent for the rows with
    # type IS_DIRECTLY_CONSOLIDATED_BY and status ACTIVE only. INACTIVE rows and the other type
    # give no parent; they are kept in attributes (the plan names no key: the other LEI must
    # appear in the attributes of the child or of the parent).
    want_parents = gleif_parents(rels)
    wrong = []
    for rec in gleif_gen:
        want = sorted(("gleif", p) for p in want_parents.get(rec["lei"], []))
        got_rels = _parent_rels(gleif_got[rec["lei"]])
        if got_rels != want:
            wrong.append((rec["lei"], "parent relations", got_rels, want))
    for rel in rels:
        if rel["type"] == RR_PARENT_TYPE and rel["status"] == "ACTIVE":
            continue
        kept = _attribute_text(gleif_got[rel["child"]]) + _attribute_text(gleif_got[rel["parent"]])
        if rel["parent"] not in kept and rel["child"] not in kept:
            wrong.append((rel["child"], "relationship not in attributes", rel, "kept"))
    assert not wrong, (
        f"{len(wrong)} GLEIF relationships differ from the rules (LEI, what, stored, expected): "
        f"{wrong}"
    )

    # ROR: concept ror_org, external_id = the full ROR URL (#258), the status rule, the name-kind
    # rules (one name per type of a name, #258), the parent relations.
    want_ids = {rec["id"] for rec in ror_gen}
    assert all(i.startswith("https://ror.org/") for i in want_ids), want_ids
    assert set(ror_got) == want_ids, f"ror external_ids {sorted(ror_got)}, generated {want_ids}"
    wrong = []
    for rec in ror_gen:
        got = ror_got[rec["id"]]
        if got["concept_type"] != ROR_TYPE:
            wrong.append((rec["id"], "concept_type", got["concept_type"], ROR_TYPE))
        if got["status"] != ROR_STATUS[rec["status"]]:
            wrong.append((rec["id"], rec["status"], got["status"], ROR_STATUS[rec["status"]]))
        got_names, want_names = set(names(got)), ror_names(rec)
        if got_names != want_names:
            wrong.append((rec["id"], "names", sorted(got_names), sorted(want_names)))
        want_rels = [("ror", p) for p in ror_parents(rec)]
        if _parent_rels(got) != want_rels:
            wrong.append((rec["id"], "parent relations", _parent_rels(got), want_rels))
    assert not wrong, (
        f"{len(wrong)} ROR records differ from the rules (ID, what, stored, expected): {wrong}"
    )

    # ELF: every data row loads into ref.legal_form. The ELF code and the two names are the
    # columns the plan names; the plan does not say which source column fills country, lang,
    # abbreviations and status, so those are only checked to be filled one-to-one from their
    # source columns.
    assert elf_load.returncode == 0, (
        f"`std refdata load --source gleif_elf --version {elf_version}` exited "
        f"{elf_load.returncode}:\n{out(elf_load)[-3000:]}"
    )
    local, translit = "Entity Legal Form name Local name", ELF_HEADER[8]
    assert sorted((r[0], r[3], r[4]) for r in elf_got) == sorted(
        (row["ELF Code"], row[local], row[translit]) for row in elf_gen
    ), f"ref.legal_form (elf_code, local_name, translit_name): {sorted(elf_got)}"
    by_key = {(r[0], r[3]): r for r in elf_got}
    assert len(by_key) == len(elf_gen), f"ref.legal_form has {len(elf_got)} rows for {len(elf_gen)}"
    for column, header_name in ((1, "Country Code (ISO 3166-1)"), (2, "Language Code (ISO 639-1)")):
        pairs = {
            (row[header_name], by_key[(row["ELF Code"], row[local])][column]) for row in elf_gen
        }
        assert _is_bijection(pairs), f"ref.legal_form column {column} per {header_name}: {pairs}"
    status_pairs = {
        (row["ELF Status ACTV/INAC"], by_key[(row["ELF Code"], row[local])][6]) for row in elf_gen
    }
    assert _is_bijection(status_pairs), f"ref.legal_form status per ELF status: {status_pairs}"
    abbr_pairs = {
        (
            (row["Abbreviations Local language"], row["Abbreviations transliterated"]),
            tuple(by_key[(row["ELF Code"], row[local])][5] or ()),
        )
        for row in elf_gen
    }
    assert _is_bijection(abbr_pairs) and all(b for _, b in abbr_pairs), (
        f"ref.legal_form abbreviations per source abbreviations: {abbr_pairs}"
    )
