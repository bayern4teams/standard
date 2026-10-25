"""Shared helpers of the P0-S07 contract tests (10-phase-0.md P0-S07).

Every test drives `std refdata load --source S --version V` in a subprocess (03 §1.1) against its
own, freshly migrated stdref database (`fresh_stdref`): a first load makes a release `active`, and
the step's rules differ for a first load and a later one (Staging flow steps 4 and 5), so tests that
shared the session's `stdref` would change each other's outcome. The work state is the per-test
`work_db` of 03 §3. Outcomes are read with the test's own SQL as `std_admin` (D1).

Real releases come from `STD_DATA_DIR/releases/<source>/<version>/` through the locked
`support.containers.release_dir` (03 §9), which fails with `release <source>/<version> missing` when
a release is absent. Source folder names are the authority codes, as the P0-S06 registry writes
them (owner question 38). Generated releases (edge cases, 03 §9) are written by the test into a
temporary `STD_DATA_DIR`, in the source's real format, with `SHA256SUMS` in `sha256sum` format and
`MANIFEST.json` in the P0-S06 format.

Nothing here imports `standard.*`. Expected values come from the plan text, the standards and the
release files themselves, read with the test's own minimal parsers (L2).
"""

from __future__ import annotations

import contextlib
import csv
import hashlib
import io
import json
import shutil
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from random import Random
from subprocess import CompletedProcess
from typing import Any

import psycopg
from psycopg import sql
from support.cli import run_std
from support.containers import PgServer, WorkDb, write_env
from support.gen import rand_name

# The version folder of each source: the `dl <name> <version>` lines of reference-data-setup.md §4.3
# to §4.5 (the P0-S06 registry uses the same versions).
VERSIONS = {
    "isco08": "08-2021",
    "isic5": "5",
    "isic4": "4",
    "naics2022": "2022",
    "cip2020": "2020",
    "iscedf2013": "2013-v2.3",
    "isced2011": "2011",
}

# 10-phase-0.md P0-S07, Staging flow step 5.
PHASE3_MESSAGE = "diff/apply arrives in Phase 3; only first loads are supported now"

# --------------------------------------------------------------------------- output and SQL


def out(r: CompletedProcess[str]) -> str:
    return (r.stdout or "") + (r.stderr or "")


def load(env: Path, source: str, version: str) -> CompletedProcess[str]:
    return run_std(["refdata", "load", "--source", source, "--version", version], env)


def release_row(ref_url: str, source: str, version: str) -> dict[str, Any] | None:
    """The `ref.authority_release` row of authority `source` and `version`, or None."""
    query = (
        "SELECT r.release_id, r.status::text, r.counts FROM ref.authority_release r "
        "JOIN ref.authority a ON a.authority_id = r.authority_id "
        "WHERE a.code = %s AND r.version = %s"
    )
    with psycopg.connect(ref_url, autocommit=True) as conn:
        row = conn.execute(query, [source, version]).fetchone()
    if row is None:
        return None
    return {"release_id": row[0], "status": row[1], "counts": row[2]}


def active_release(ref_url: str, source: str) -> int | None:
    query = (
        "SELECT r.release_id FROM ref.authority_release r "
        "JOIN ref.authority a ON a.authority_id = r.authority_id "
        "WHERE a.code = %s AND r.status = 'active'"
    )
    with psycopg.connect(ref_url, autocommit=True) as conn:
        rows = conn.execute(query, [source]).fetchall()
    assert len(rows) <= 1, f"{len(rows)} active releases of {source} (P0-S04 T06 forbids it)"
    return rows[0][0] if rows else None


def load_first(env: Path, ref_url: str, source: str, version: str) -> int:
    """`std refdata load` of a first release of `source`: exits 0 and leaves it `active`
    (Staging flow step 4). Returns its release_id."""
    r = load(env, source, version)
    assert r.returncode == 0, (
        f"`std refdata load --source {source} --version {version}` exited {r.returncode}:\n"
        f"{out(r)[-3000:]}"
    )
    row = release_row(ref_url, source, version)
    assert row is not None, f"no ref.authority_release row for {source} {version} after load"
    assert row["status"] == "active", (
        f"{source} {version} ended with status {row['status']!r}, not 'active' (first load, "
        f"Staging flow step 4); counts: {json.dumps(row['counts'])[:2000]}"
    )
    return int(row["release_id"])


RECORDS_SQL = (
    "SELECT ec.external_id, ec.concept_type, ec.status, v.content "
    "FROM ref.external_concept ec "
    "JOIN ref.authority a ON a.authority_id = ec.authority_id "
    "JOIN ref.external_concept_version v ON v.concept_id = ec.concept_id "
    "WHERE a.code = %s AND v.release_id = %s"
)


def records(ref_url: str, source: str, release_id: int) -> dict[str, dict[str, Any]]:
    """external_id -> {concept_type, status, content (the stored ConceptRecord)} of a release."""
    with psycopg.connect(ref_url, autocommit=True) as conn:
        rows = conn.execute(RECORDS_SQL, [source, release_id]).fetchall()
    found: dict[str, dict[str, Any]] = {}
    for external_id, concept_type, status, content in rows:
        assert isinstance(content, dict), (
            f"external_concept_version.content of {external_id!r} is not a JSON object "
            f"(a ConceptRecord, P0-S07)"
        )
        found[external_id] = {"concept_type": concept_type, "status": status, "content": content}
    return found


def names(record: dict[str, Any]) -> list[tuple[str, str]]:
    """(text, kind) of every name of a stored ConceptRecord."""
    content = record["content"]
    assert isinstance(content.get("names"), list), f"ConceptRecord without names: {content}"
    return [(n.get("text"), n.get("kind")) for n in content["names"]]


def parents(record: dict[str, Any]) -> list[str]:
    content = record["content"]
    assert isinstance(content.get("parents"), list), f"ConceptRecord without parents: {content}"
    return list(content["parents"])


def stage_tables(ref_url: str) -> list[str]:
    """The staging tables `ref.stage_<release_id>` that exist (Staging flow step 2)."""
    query = "SELECT tablename FROM pg_tables WHERE schemaname = 'ref' AND tablename LIKE 'stage%%'"
    with psycopg.connect(ref_url, autocommit=True) as conn:
        return sorted(r[0] for r in conn.execute(query).fetchall())


def concept_snapshot(ref_url: str) -> dict[str, list[tuple[Any, ...]]]:
    """Every row of the concept tables a load writes (Staging flow step 4)."""
    queries = {
        "external_concept": "SELECT concept_id, authority_id, external_id, concept_type, status, "
        "replaced_by FROM ref.external_concept ORDER BY concept_id",
        "external_concept_version": "SELECT concept_id, release_id, content_hash "
        "FROM ref.external_concept_version ORDER BY concept_id, release_id",
        "concept_crosswalk": "SELECT crosswalk_id, source_code, from_concept, to_concept, "
        "match_type, source_release_id FROM ref.concept_crosswalk ORDER BY crosswalk_id",
    }
    with psycopg.connect(ref_url, autocommit=True) as conn:
        return {name: conn.execute(q).fetchall() for name, q in queries.items()}


# --------------------------------------------------------------------------- per-test stdref


@contextlib.contextmanager
def fresh_stdref(
    refdb: PgServer, work_db: WorkDb, folder: Path, data_dir: Path
) -> Iterator[tuple[Path, str]]:
    """A new database `stdref_t<hex>` on refdb, with the database rules and extensions that
    docker/refdb/init gives `stdref` (P0-S02), migrated by `std db migrate --target stdref`, and a
    `.env` whose STD_REF_URL points at it, STD_WORK_URL at the test's work_db and STD_DATA_DIR at
    `data_dir`. Yields (.env path, admin URL of the new database). Dropped afterwards."""
    name = f"stdref_t{uuid.uuid4().hex[:12]}"
    ident = sql.Identifier(name)
    with psycopg.connect(refdb.admin_url("postgres"), autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE DATABASE {} OWNER std_admin").format(ident))
    try:
        with psycopg.connect(refdb.admin_url("postgres"), autocommit=True) as conn:
            conn.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(ident))
            conn.execute(
                sql.SQL("GRANT CONNECT, TEMPORARY ON DATABASE {} TO std_app").format(ident)
            )
            conn.execute(sql.SQL("GRANT CONNECT ON DATABASE {} TO stdref_reader").format(ident))
        with psycopg.connect(refdb.admin_url(name), autocommit=True) as conn:
            for ext in ("vector", "pg_trgm", "unaccent", "btree_gist"):
                conn.execute(
                    sql.SQL("CREATE EXTENSION IF NOT EXISTS {}").format(sql.Identifier(ext))
                )
        env = write_env(folder, refdb=refdb, work_db=work_db.name)
        lines = []
        for ln in env.read_text(encoding="utf-8").splitlines():
            if ln.startswith("STD_DATA_DIR="):
                ln = f"STD_DATA_DIR={data_dir}"
            elif ln.startswith("STD_REF_URL="):
                ln = f"STD_REF_URL={refdb.app_url(name)}"
            lines.append(ln)
        env.write_text("\n".join(lines) + "\n", encoding="utf-8")
        env.chmod(0o600)
        r = run_std(["db", "migrate", "--target", "stdref"], env)
        assert r.returncode == 0, f"`std db migrate --target stdref` on {name}:\n{out(r)[-2000:]}"
        yield env, refdb.admin_url(name)
    finally:
        with psycopg.connect(refdb.admin_url("postgres"), autocommit=True) as conn:
            conn.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(ident))


def events(work_db: WorkDb, action: str) -> list[tuple[int, str, str]]:
    """(event_id, subject_kind, subject_id) of every `work.decision_event` with `action`."""
    query = (
        "SELECT event_id, subject_kind, subject_id FROM work.decision_event "
        "WHERE action = %s ORDER BY event_id"
    )
    with psycopg.connect(work_db.admin_url(), autocommit=True) as conn:
        return [(r[0], r[1], r[2]) for r in conn.execute(query, [action]).fetchall()]


# --------------------------------------------------------------------------- release folders


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_sums_and_manifest(folder: Path, source: str, version: str) -> None:
    """`SHA256SUMS` (sha256sum format, two spaces) and `MANIFEST.json` (P0-S06 Fetch step 3) over
    every data file of the folder, replacing old ones."""
    data_files = sorted(
        p for p in folder.iterdir() if p.is_file() and p.name not in ("SHA256SUMS", "MANIFEST.json")
    )
    entries = [
        {
            "name": p.name,
            "url": "test:generated by tests/contract/p0_s07",
            "bytes": p.stat().st_size,
            "sha256": sha256_file(p),
            "last_modified": None,
            "etag": None,
        }
        for p in data_files
    ]
    manifest = {
        "source": source,
        "version": version,
        "files": entries,
        "retrieved_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "license": "test data generated by tests/contract/p0_s07",
        "attribution": "none (generated test data)",
    }
    (folder / "MANIFEST.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    sums = "".join(f"{e['sha256']}  {e['name']}\n" for e in entries)
    (folder / "SHA256SUMS").write_text(sums, encoding="utf-8")


def copy_release(src: Path, data_dir: Path, source: str, version: str) -> Path:
    """Copy a release folder to data_dir/releases/<source>/<version>/."""
    dest = data_dir / "releases" / source / version
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(src, dest)
    return dest


# --------------------------------------------------------------------------- CIP 2020 (generated)

# 10-phase-0.md P0-S07 (header verified) and reference-data-setup.md §4.5.
CIP_HEADER = [
    "CIPFamily",
    "CIPCode",
    "Action",
    "TextChange",
    "CIPTitle",
    "CIPDefinition",
    "CrossReferences",
    "Examples",
]
CIP_FILE = "CIPCode2020.csv"
CIP_XWALK_FILE = "CIP2020_SOC2018_Crosswalk.xlsx"
# The sheets and header rows of CIP2020_SOC2018_Crosswalk.xlsx as retrieved on 2026-10-25.
_CIP_SOC = ("CIP2020Code", "CIP2020Title", "SOC2018Code", "SOC2018Title")
_SOC_CIP = ("SOC2018Code", "SOC2018Title", "CIP2020Code", "CIP2020Title")
CIP_XWALK_SHEETS: dict[str, tuple[str, ...]] = {
    "File Guide": ("File Name", "Description"),
    "CIP-SOC": _CIP_SOC,
    "SOC-CIP": _SOC_CIP,
    "New CIP": _CIP_SOC,
    "New SOC": _SOC_CIP,
    "Added Matches": _CIP_SOC,
    "Unmatched CIP Codes": _CIP_SOC,
    "Unmatched SOC Codes": _SOC_CIP,
}


def cip_title(r: Random) -> str:
    """A CIP title: words ending in a period, as CIP titles do (P0-S07 CIP rule)."""
    return rand_name(r) + "."


def cip_rows(r: Random) -> list[dict[str, str]]:
    """Random CIP rows in file order: family `NN`, series `NN.NN`, detailed `NN.NNNN`; every parent
    of a code is in the list (P0-S07: parents 2 -> 4 -> 6 digits)."""
    rows: list[dict[str, str]] = []
    for fam in sorted(r.sample(range(1, 61), r.randint(2, 4))):
        family = f"{fam:02d}"
        rows.append(_cip_row(r, family, family))
        for ser in sorted(r.sample(range(0, 100), r.randint(1, 3))):
            series = f"{family}.{ser:02d}"
            rows.append(_cip_row(r, family, series))
            for det in sorted(r.sample(range(1, 100), r.randint(1, 4))):
                rows.append(_cip_row(r, family, f"{series}{det:02d}"))
    return rows


def _cip_row(r: Random, family: str, code: str) -> dict[str, str]:
    return {
        "CIPFamily": family,
        "CIPCode": code,
        "Action": r.choice(["No substantive changes", "New"]),
        "TextChange": r.choice(["yes", "no"]),
        "CIPTitle": cip_title(r),
        "CIPDefinition": rand_name(r),
        "CrossReferences": "",
        "Examples": "",
    }


def write_cip_csv(path: Path, rows: list[dict[str, str]]) -> None:
    """CIPCode2020.csv in the real file's form: quoted header, codes written `="01.0101"`, text
    fields quoted, CRLF line ends, UTF-8."""

    def q(text: str) -> str:
        return '"' + text.replace('"', '""') + '"'

    lines = [",".join(q(h) for h in CIP_HEADER)]
    for row in rows:
        lines.append(
            ",".join(
                [
                    f'="{row["CIPFamily"]}"',
                    f'="{row["CIPCode"]}"',
                    q(row["Action"]),
                    row["TextChange"],
                    q(row["CIPTitle"]),
                    q(row["CIPDefinition"]),
                    q(row["CrossReferences"]),
                    q(row["Examples"]),
                ]
            )
        )
    path.write_bytes(("\r\n".join(lines) + "\r\n").encode("utf-8"))


def write_cip_crosswalk(path: Path) -> None:
    """CIP2020_SOC2018_Crosswalk.xlsx with the real sheets and header rows and no pairs (the SOC
    side would need O*NET, which P0-S08 loads)."""
    import openpyxl

    wb = openpyxl.Workbook()
    first = True
    for title, header in CIP_XWALK_SHEETS.items():
        ws = wb.active if first else wb.create_sheet()
        assert ws is not None
        first = False
        ws.title = title
        ws.append(list(header))
        if title == "File Guide":
            for other in list(CIP_XWALK_SHEETS)[1:]:
                ws.append([other, "generated by tests/contract/p0_s07 (no pairs)"])
    wb.save(path)


def write_cip_release(data_dir: Path, version: str, rows: list[dict[str, str]]) -> Path:
    """A complete generated cip2020 release: both registry files, SHA256SUMS, MANIFEST.json."""
    folder = data_dir / "releases" / "cip2020" / version
    folder.mkdir(parents=True)
    write_cip_csv(folder / CIP_FILE, rows)
    write_cip_crosswalk(folder / CIP_XWALK_FILE)
    write_sums_and_manifest(folder, "cip2020", version)
    return folder


def read_cip_csv(path: Path) -> list[dict[str, str]]:
    """The test's own reader of CIPCode2020.csv: `csv` over UTF-8 (a BOM is dropped), `="…"`
    stripped from every value (reference-data-setup §4.5)."""
    text = path.read_bytes().decode("utf-8-sig")
    reader = csv.reader(io.StringIO(text, newline=""))
    header = next(reader)
    assert header == CIP_HEADER, f"{path.name} header {header} != the verified {CIP_HEADER}"
    rows = []
    for raw in reader:
        if not raw:
            continue
        values = [v[2:-1] if v.startswith('="') and v.endswith('"') else v for v in raw]
        rows.append(dict(zip(header, values, strict=True)))
    return rows
