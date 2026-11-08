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

Generated releases (T05, T06; 03 §9 edge cases) are written by the test in each source's real
format into a temporary `STD_DATA_DIR`, with `SHA256SUMS` and `MANIFEST.json` in the P0-S06 format
(`p0_s07_refdata.write_sums_and_manifest`). Their values are drawn from the run seed; nothing is
copied from a real release.

Nothing here imports `standard.*`. Expected values come from the plan text, the standards and the
release files, read with the test's own minimal parsers (`tarfile` + `json`, `yaml.safe_load`,
`str.split`) (L2).
"""

from __future__ import annotations

import io
import json
import string
import tarfile
import uuid
from collections.abc import Iterator
from pathlib import Path
from random import Random
from typing import Any

import psycopg
from contract.p0_s07.p0_s07_refdata import write_sums_and_manifest
from support.containers import release_dir, std_data_dir
from support.gen import rand_name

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
CPE_DERIVED_TITLE = "cpe_derived_title"
CPE_DERIVED_KEY = "cpe_derived_key"

# 10-phase-0.md P0-S11, linguist: the attribute `type` and its four values.
LINGUIST_TYPES = ("programming", "markup", "data", "prose")

# 10-phase-0.md P0-S11, PSL: the marker the PSL load validates; the end marker and the private
# section are the file's own layout (publicsuffix.org list format).
ICANN_BEGIN = "// ===BEGIN ICANN DOMAINS==="
ICANN_END = "// ===END ICANN DOMAINS==="
PRIVATE_BEGIN = "// ===BEGIN PRIVATE DOMAINS==="
PRIVATE_END = "// ===END PRIVATE DOMAINS==="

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


# --------------------------------------------------------------------------- generated releases


def _word(r: Random, low: int = 3, high: int = 8) -> str:
    """A lowercase ASCII word: valid unquoted in a CPE formatted string (NISTIR 7695 §6.2)."""
    return "".join(r.choice(string.ascii_lowercase) for _ in range(r.randint(low, high)))


def quote_cpe(value: str) -> str:
    """A value as the CPE 2.3 formatted string writes it (NISTIR 7695 §6.2): a backslash before
    every character that is not a letter, digit or `_`."""
    return "".join(c if c.isascii() and (c.isalnum() or c == "_") else "\\" + c for c in value)


def cpe_fs(part: str, vendor: str, product: str, version: str) -> str:
    """A CPE 2.3 formatted string with `*` (ANY) in the seven attributes after `version`. `vendor`
    and `product` are the unquoted values; they are written quoted."""
    return f"cpe:2.3:{part}:{quote_cpe(vendor)}:{quote_cpe(product)}:{version}:*:*:*:*:*:*:*"


def write_cpe_release(data_dir: Path, version: str, r: Random) -> dict[tuple[str, str], Any]:
    """A generated `cpe` release: `nvdcpe-2.0.tar.gz` with two JSON chunks in the NVD CPE 2.0 feed
    layout (`products[].cpe` with `cpeName`, `cpeNameId`, `created`, `lastModified`, `titles`,
    `deprecated`, `deprecatedBy`).

    Values are ASCII words, plus two pairs with quoted values (#263): a vendor with `@` and `:`
    and a product ending in `++`, written with NISTIR 7695 backslashes in `cpeName` and returned
    unquoted in the keys. Every title is `<base words> <version>` (or `<base words>` for version
    `-`, NA): the version token is the last whitespace-separated token, so removing it leaves the
    base words. The base words are seed-drawn Unicode letters (`rand_name`, no digits), never
    equal to a version.

    Returns, per (vendor, product): the derived titles and key the plan's rules give, the status
    ("deprecated only if all of the product's CPE names are deprecated"), and the name counts."""
    vendors = sorted({_word(r) for _ in range(r.randint(3, 5))})
    pairs: list[tuple[str, str]] = []
    for vendor in vendors:
        for _ in range(r.randint(1, 3)):
            product = "_".join(_word(r) for _ in range(r.randint(1, 3)))
            pairs.append((vendor, product))
    # One product string under two vendors: two concepts (the pair is the identity, #125).
    shared = "_".join(_word(r) for _ in range(2))
    pairs += [(vendors[0], shared), (vendors[-1], shared)]
    # Quoted values (#263): the vendor `a@b:c` is written `a\@b\:c`; the pair is keyed unquoted.
    quoted_product = _word(r) + "++"
    pairs += [(f"{_word(r)}@{_word(r)}:{_word(r)}", quoted_product), (vendors[0], quoted_product)]
    pairs = sorted(set(pairs))
    # Every status rule case at least once: all names deprecated, some, none.
    cases = ["all", "some", "none"] + [r.choice(["all", "some", "none"]) for _ in pairs[3:]]
    r.shuffle(cases)

    products: list[dict[str, Any]] = []
    expected: dict[tuple[str, str], Any] = {}
    for (vendor, product), case in zip(pairs, cases, strict=True):
        n = r.randint(2, 4) if case == "some" else r.randint(1, 4)
        versions = sorted({f"{r.randint(0, 30)}.{r.randint(0, 99)}" for _ in range(n * 2)})[:n]
        if r.random() < 0.3:
            versions[0] = "-"
        flags = (
            [True] * len(versions)
            if case == "all"
            else [False] * len(versions)
            if case == "none"
            else [i % 2 == 0 for i in range(len(versions))]
        )
        bases = [rand_name(r)]
        titles_seen: set[str] = set()
        names_of_pair: list[str] = []
        for ver, deprecated in zip(versions, flags, strict=True):
            part = r.choice("aoh")
            if r.random() < 0.25:
                bases.append(rand_name(r))
            base = r.choice(bases)
            titles = [{"title": base if ver == "-" else f"{base} {ver}", "lang": "en"}]
            titles_seen.add(base)
            if r.random() < 0.2:  # the feed has some second titles in Japanese
                other = rand_name(r)
                titles.append({"title": other if ver == "-" else f"{other} {ver}", "lang": "ja"})
                titles_seen.add(other)
            name = cpe_fs(part, vendor, product, ver)
            names_of_pair.append(name)
            item: dict[str, Any] = {
                "deprecated": deprecated,
                "cpeName": name,
                "cpeNameId": str(uuid.UUID(int=r.getrandbits(128))).upper(),
                "lastModified": "2026-01-02T03:04:05.678",
                "created": "2007-08-23T21:05:57.937",
                "titles": titles,
            }
            products.append({"cpe": item})
        expected[(vendor, product)] = {
            "titles": titles_seen,
            "key": product.replace("_", " "),
            "status": "deprecated" if case == "all" else "active",
            "cpe_names": len(names_of_pair),
            "deprecated_names": sum(flags),
        }
    # A deprecated name points at other names of the release (`deprecatedBy`, as in the feed).
    for item in products:
        cpe = item["cpe"]
        if cpe["deprecated"]:
            other = r.choice([p["cpe"] for p in products if p["cpe"] is not cpe])
            cpe["deprecatedBy"] = [{"cpeName": other["cpeName"], "cpeNameId": other["cpeNameId"]}]
    r.shuffle(products)

    folder = data_dir / "releases" / "cpe" / version
    folder.mkdir(parents=True)
    half = len(products) // 2
    with tarfile.open(folder / CPE_FILE, "w:gz") as tf:
        for i, chunk in enumerate((products[:half], products[half:]), 1):
            body = {
                "resultsPerPage": len(chunk),
                "startIndex": 1 if i == 1 else half,
                "totalResults": len(products),
                "format": "NVD_CPE",
                "version": "2.0",
                "timestamp": "2026-01-02T03:04:05.6789012",
                "products": chunk,
            }
            data = json.dumps(body, ensure_ascii=False, indent=2).encode("utf-8")
            info = tarfile.TarInfo(f"nvdcpe-2.0-chunks/nvdcpe-2.0-chunk-{i:05d}.json")
            info.size = len(data)
            tf.addfile(info, io.BytesIO(data))
    write_sums_and_manifest(folder, "cpe", version)
    return expected


def write_linguist_release(data_dir: Path, version: str, r: Random) -> dict[str, str]:
    """A generated `linguist` release: `languages.yml` in linguist's layout (top-level language
    name -> mapping with `type`, `color`, `extensions`, `aliases`, `tm_scope`, `ace_mode`,
    `language_id`). Returns language name -> its `type`; every type of LINGUIST_TYPES occurs."""
    import yaml

    langs: list[str] = []
    wanted = r.randint(len(LINGUIST_TYPES) + 2, 12)
    while len(langs) < wanted:
        name = rand_name(r)
        if name not in langs:
            langs.append(name)
    types = list(LINGUIST_TYPES) + [r.choice(LINGUIST_TYPES) for _ in langs[len(LINGUIST_TYPES) :]]
    r.shuffle(types)
    data: dict[str, dict[str, Any]] = {}
    for n, (name, kind) in enumerate(zip(langs, types, strict=True)):
        entry: dict[str, Any] = {
            "type": kind,
            "color": f"#{r.randrange(16**6):06x}",
            "extensions": [f".{_word(r, 1, 5)}" for _ in range(r.randint(1, 3))],
        }
        if r.random() < 0.6:
            entry["aliases"] = sorted({_word(r) for _ in range(r.randint(1, 3))})
        entry.update(tm_scope=f"source.{_word(r)}", ace_mode=_word(r), language_id=1000 + n)
        data[name] = entry
    folder = data_dir / "releases" / "linguist" / version
    folder.mkdir(parents=True)
    text = "# Generated by tests/contract/p0_s11 (linguist languages.yml layout).\n---\n"
    text += yaml.safe_dump(data, allow_unicode=True, sort_keys=False)
    (folder / LINGUIST_FILE).write_text(text, encoding="utf-8")
    write_sums_and_manifest(folder, "linguist", version)
    return dict(zip(langs, types, strict=True))


def psl_text(r: Random, *, co_uk: bool, icann_marker: bool = True) -> tuple[str, dict[str, int]]:
    """A generated public suffix list in publicsuffix.org's layout: an ICANN section between
    ICANN_BEGIN and ICANN_END and a private section, one rule per line, `//` comments.

    The ICANN section always has the rule `uk` and has `co.uk` only when `co_uk`; no other rule ends
    in `.uk` and no wildcard or exception rule touches `uk`, so the registered domain of
    `www.example.co.uk` is `example.co.uk` with `co.uk` and `co.uk` without it (PSL algorithm).
    `icann_marker=False` leaves out the ICANN_BEGIN line only. Returns (text, rule counts per
    section)."""
    reserved = {"uk", "co", "example", "www"}
    tlds = sorted({_word(r, 2, 6) for _ in range(r.randint(4, 8))} - reserved)
    icann = ["uk"] + (["co.uk"] if co_uk else [])
    for tld in tlds:
        icann.append(tld)
        icann += sorted({f"{_word(r, 2, 5)}.{tld}" for _ in range(r.randint(0, 3))} - {tld})
        if r.random() < 0.2:
            icann += [f"*.{tld}", f"!{_word(r)}.{tld}"]
    private = sorted({f"{_word(r)}.{r.choice(tlds)}" for _ in range(r.randint(2, 6))})
    lines = [
        "// Generated by tests/contract/p0_s11 (public suffix list layout).",
        "",
        *([ICANN_BEGIN] if icann_marker else []),
        "",
        "// uk : generated",
    ]
    lines += icann + ["", ICANN_END, "", PRIVATE_BEGIN, "// generated", *private, PRIVATE_END, ""]
    return "\n".join(lines), {"icann_rules": len(icann), "private_rules": len(private)}


def write_psl_release(data_dir: Path, version: str, text: str, *, manifest: bool = True) -> Path:
    """A generated `psl` release folder with `public_suffix_list.dat` and `SHA256SUMS`, and
    `MANIFEST.json` unless `manifest=False` (a folder a fetch left incomplete)."""
    folder = data_dir / "releases" / "psl" / version
    folder.mkdir(parents=True)
    (folder / PSL_FILE).write_text(text, encoding="utf-8")
    write_sums_and_manifest(folder, "psl", version)
    if not manifest:
        (folder / "MANIFEST.json").unlink()
    return folder


def psl_rules(text: str) -> tuple[set[str], set[str]]:
    """(ICANN rules, private rules) of a PSL text, read by the test: one rule per line between the
    section markers, `//` comments and blank lines skipped. A missing ICANN_BEGIN gives no
    ICANN rules."""
    lines = [ln.strip() for ln in text.splitlines()]

    def section(begin: str, end: str) -> set[str]:
        if begin not in lines or end not in lines:
            return set()
        body = lines[lines.index(begin) + 1 : lines.index(end)]
        return {ln for ln in body if ln and not ln.startswith("//")}

    return section(ICANN_BEGIN, ICANN_END), section(PRIVATE_BEGIN, PRIVATE_END)
