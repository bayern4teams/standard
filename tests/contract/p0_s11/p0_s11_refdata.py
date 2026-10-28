"""Shared helpers of the P0-S11 contract tests (10-phase-0.md P0-S11: CPE, linguist, ISO 639-3,
PSL).

The staging-flow helpers of P0-S07 are reused, not copied (F5): a fresh migrated stdref per test,
`std refdata load` in a subprocess, the test's own SQL on `ref.*`
(`tests/contract/p0_s07/p0_s07_refdata.py`). This module adds the test's own readers of the four
release files: `nvdcpe-2.0.tar.gz`, `languages.yml`, `iso-639-3.tab` and `public_suffix_list.dat`.

Real releases come from `STD_DATA_DIR/releases/<source>/<version>/` through the locked
`support.containers.release_dir` (03 §9), which fails with `release <source>/<version> missing`.
CPE, linguist and PSL are versioned by the fetch date (reference-data-setup §4.9 and §4.10,
`$(date +%F)`), so the tests use the newest folder of the source with a `MANIFEST.json` (ISO dates
sort as text). ISO 639-3 has the fixed version `2026-07-22` (§4.10).

Nothing here imports `standard.*`. Expected values come from the plan text, the standards and the
release files, read with the test's own minimal parsers (`tarfile` + `json`, `yaml.safe_load`,
`str.split`) (L2).
"""

from __future__ import annotations

import json
import tarfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import psycopg
from support.containers import release_dir, std_data_dir

# reference-data-setup.md §4.9 and §4.10: the file names (the `dl` lines keep the URL basename).
CPE_FILE = "nvdcpe-2.0.tar.gz"
LINGUIST_FILE = "languages.yml"
ISO639_FILE = "iso-639-3.tab"
PSL_FILE = "public_suffix_list.dat"

# reference-data-setup.md §4.10: `dl iso639_3 2026-07-22 ...`.
ISO639_VERSION = "2026-07-22"

# 10-phase-0.md P0-S11: the concept types and name kinds.
CPE_TYPE = "cpe_product"
LINGUIST_TYPE = "linguist_language"
ISO639_TYPE = "iso639_3_language"
LINGUIST_NAME = "linguist_name"
LINGUIST_ALIAS = "linguist_alias"
ISO639_REF_NAME = "iso639_ref_name"
ISO639_CODE = "iso639_code"

# 10-phase-0.md P0-S11, ISO 639-3: the columns the rules name (the header is verified there).
ISO639_COLUMNS = ("Id", "Part2b", "Part2t", "Part1", "Ref_Name")
ISO639_CODE_COLUMNS = ("Id", "Part2b", "Part2t", "Part1")

# CPE 2.3 formatted string binding (NISTIR 7695 §6.2): `cpe:2.3:` and 11 attribute values
# (part, vendor, product, version, update, edition, language, sw_edition, target_sw, target_hw,
# other), separated by unquoted colons.
CPE_FS_FIELDS = 13
CPE_VENDOR, CPE_PRODUCT = 3, 4


def newest_version(source: str) -> str:
    """The newest version folder of `source` with a MANIFEST.json, or the placeholder `<date>`
    (then `release_dir` fails with `release <source>/<date> missing`)."""
    data_dir = std_data_dir()
    base = data_dir / "releases" / source if data_dir else None
    found = (
        sorted(p.name for p in base.iterdir() if (p / "MANIFEST.json").is_file())
        if base is not None and base.is_dir()
        else []
    )
    return found[-1] if found else "<date>"


def release(source: str, version: str | None = None) -> tuple[Path, str]:
    """(folder, version) of a release, through the locked release_dir (03 §9). Without `version`,
    the newest dated folder."""
    version = version or newest_version(source)
    return release_dir(source, version), version


# --------------------------------------------------------------------------- CPE


def split_cpe_fs(name: str) -> list[str]:
    """The fields of a CPE 2.3 formatted string, split at colons not quoted by a backslash
    (NISTIR 7695 §6.2: a backslash quotes the character after it). Quoting is kept in the values."""
    fields: list[str] = []
    cur: list[str] = []
    i = 0
    while i < len(name):
        c = name[i]
        if c == "\\" and i + 1 < len(name):
            cur.append(name[i : i + 2])
            i += 2
            continue
        if c == ":":
            fields.append("".join(cur))
            cur = []
        else:
            cur.append(c)
        i += 1
    fields.append("".join(cur))
    return fields


def unquote_cpe(value: str) -> str:
    """A formatted-string value without its quoting backslashes (NISTIR 7695 §6.2.3 unbinding):
    the attribute value two names share when they name the same vendor or product."""
    out: list[str] = []
    i = 0
    while i < len(value):
        if value[i] == "\\" and i + 1 < len(value):
            out.append(value[i + 1])
            i += 2
        else:
            out.append(value[i])
            i += 1
    return "".join(out)


def cpe_chunks(path: Path) -> Iterator[tuple[str, dict[str, Any]]]:
    """(member name, parsed JSON) of every file member of the CPE tar.gz, streamed one at a time."""
    with tarfile.open(path, "r:gz") as tf:
        for member in tf:
            if not member.isfile():
                continue
            f = tf.extractfile(member)
            assert f is not None, f"{path.name}: cannot read member {member.name!r}"
            data = json.load(f)
            assert isinstance(data, dict), f"{path.name}: {member.name} is not a JSON object"
            yield member.name, data


# --------------------------------------------------------------------------- linguist


def linguist_languages(path: Path) -> dict[str, dict[str, Any]]:
    """languages.yml: top-level key -> its mapping (yaml.safe_load, the plan's pyyaml, 02 §1.1)."""
    import yaml

    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert isinstance(data, dict) and data, f"{path.name} is not a non-empty mapping"
    for key, value in data.items():
        assert isinstance(key, str) and isinstance(value, dict), (
            f"{path.name}: top-level entry {key!r} is not `name: mapping`"
        )
    return data


# --------------------------------------------------------------------------- ISO 639-3


def iso639_rows(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    """(header, rows) of iso-639-3.tab: tab-delimited UTF-8 with a header line, no quoting (SIL's
    code-table format). Every row has the header's field count."""
    text = path.read_bytes().decode("utf-8-sig")
    lines = [ln.rstrip("\r") for ln in text.split("\n")]
    header = lines[0].split("\t")
    missing = [c for c in ISO639_COLUMNS if c not in header]
    assert not missing, f"{path.name} header {header} lacks {missing} (10-phase-0.md P0-S11)"
    rows: list[dict[str, str]] = []
    for n, ln in enumerate(lines[1:], 2):
        if not ln:
            continue
        values = ln.split("\t")
        assert len(values) == len(header), (
            f"{path.name}:{n}: {len(values)} fields, the header has {len(header)}"
        )
        rows.append(dict(zip(header, values, strict=True)))
    return header, rows


def iso639_codes(row: dict[str, str]) -> set[str]:
    """The non-empty codes of a row (10-phase-0.md P0-S11: Id, Part2b, Part2t, Part1)."""
    return {row[c] for c in ISO639_CODE_COLUMNS if row[c].strip()}


# --------------------------------------------------------------------------- SQL

TYPE_COUNT_SQL = (
    "SELECT ec.concept_type, count(*) "
    "FROM ref.external_concept ec "
    "JOIN ref.authority a ON a.authority_id = ec.authority_id "
    "JOIN ref.external_concept_version v ON v.concept_id = ec.concept_id "
    "WHERE a.code = %s AND v.release_id = %s "
    "GROUP BY 1 ORDER BY 1"
)


def type_counts(ref_url: str, source: str, release_id: int) -> dict[str, int]:
    """concept_type -> number of concepts of the release."""
    with psycopg.connect(ref_url, autocommit=True) as conn:
        rows = conn.execute(TYPE_COUNT_SQL, [source, release_id]).fetchall()
    return {str(t): int(n) for t, n in rows}
