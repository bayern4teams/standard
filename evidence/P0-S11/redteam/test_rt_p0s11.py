# ruff: noqa: S101, F811  (probe asserts are the test; red team P0-S11 round 1, owner approval n/a: evidence file, review 2026-12-18)
"""Red-team probes of P0-S11 (round 1). Not a contract test. Run by path on the server:
`pytest -q -p no:randomly -n 0 evidence/P0-S11/redteam/test_rt_p0s11.py -s`. Every probe prints
`RT <id> ...` lines with what it observed and asserts the behaviour the plan (or the sibling
rule) expects; a failing probe is a finding."""

from __future__ import annotations

import contextlib
import io
import json
import os
import re
import resource
import sys
import tarfile
import time
from pathlib import Path
from typing import Any

import psycopg
import pytest

os.environ["TESTCONTAINERS_RYUK_DISABLED"] = "true"  # as tests/conftest.py (not loaded here)
HERE = Path(__file__).resolve()
REPO = HERE.parents[3]
TESTS = REPO / "tests"
sys.path[:0] = [str(TESTS), str(TESTS / "contract" / "p0_s11")]

from contract.p0_s07.p0_s07_refdata import (  # noqa: E402
    fresh_stdref,
    load,
    out,
    release_row,
    write_sums_and_manifest,
)
from p0_s11_refdata import (  # noqa: E402
    CPE_FILE,
    CPE_PRODUCT,
    CPE_VENDOR,
    cpe_chunks,
    iso639_codes,
    iso639_rows,
    linguist_languages,
    release,
    split_cpe_fs,
    unquote_cpe,
)
from support.containers import PgServer, WorkDb, refdb, work_db  # noqa: E402, F401

PSL_RULES = """// ===BEGIN ICANN DOMAINS===
uk
co.uk
com
de
io
ck
*.ck
!www.ck
// ===END ICANN DOMAINS===
// ===BEGIN PRIVATE DOMAINS===
github.io
blogspot.com
// ===END PRIVATE DOMAINS===
"""


def say(tag: str, text: str) -> None:
    print(f"RT {tag} {text}", flush=True)


def app_env(folder: Path, data: Path) -> Path:
    """folder/.env (mode 600): the app template with STD_DATA_DIR = data; folder is the cwd."""
    template = (REPO / ".env.example").read_text(encoding="utf-8").splitlines()
    lines = [f"STD_DATA_DIR={data}" if ln.startswith("STD_DATA_DIR=") else ln for ln in template]
    folder.mkdir(parents=True)
    env = folder / ".env"
    env.write_text("\n".join(lines) + "\n", encoding="utf-8")
    env.chmod(0o600)
    return folder


def psl_release(
    data: Path,
    version: str,
    text: str,
    *,
    manifest: bool = True,
    name: str = "public_suffix_list.dat",
) -> None:
    folder = data / "releases" / "psl" / version
    folder.mkdir(parents=True)
    if name:
        (folder / name).write_text(text, encoding="utf-8")
    if manifest:
        (folder / "MANIFEST.json").write_text("{}", encoding="utf-8")


def cpe_release(data: Path, version: str, items: list[tuple[str, bool, list[str]]]) -> Path:
    """A cpe release: items are (cpeName, deprecated, [titles]); one JSON member."""
    body = {
        "products": [
            {
                "cpe": {
                    "cpeName": n,
                    "deprecated": d,
                    "titles": [{"title": t, "lang": "en"} for t in ts],
                }
            }
            for n, d, ts in items
        ]
    }
    folder = data / "releases" / "cpe" / version
    folder.mkdir(parents=True)
    raw = json.dumps(body).encode()  # ensure_ascii: a lone surrogate or NUL becomes a \u escape
    with tarfile.open(folder / CPE_FILE, "w:gz") as tf:
        info = tarfile.TarInfo("chunks/one.json")
        info.size = len(raw)
        tf.addfile(info, io.BytesIO(raw))
    write_sums_and_manifest(folder, "cpe", version)
    return folder


def fs(vendor: str, product: str, version: str = "1.0") -> str:
    return f"cpe:2.3:a:{vendor}:{product}:{version}:*:*:*:*:*:*:*"


# ------------------------------------------------------------------ RT-S11-02: CPE title / version


def test_rt02_cpe_derived_title_with_more_than_the_version_after_the_name(tmp_path: Path) -> None:
    from standard.refdata.stage import parse_release

    folder = cpe_release(
        tmp_path,
        "2026-11-18",
        [
            (fs("acme", "tool", "1.2"), False, ["Acme Tool 1.2"]),
            ("cpe:2.3:a:acme:tool:1.2:update1:*:*:*:*:*:*", False, ["Acme Tool 1.2 Update 1"]),
            (fs("acme", "tool", "1.3-rc1"), False, ["Acme Tool 1.3-RC1"]),
            (fs("acme", "tool", "1.4"), False, ["Acme Tool v1.4"]),
        ],
    )
    parsed = parse_release("cpe", folder)
    titles = sorted(n.text for n in parsed.records[0].names if n.kind == "cpe_derived_title")
    say("02.titles", repr(titles))
    assert titles == ["Acme Tool"], f"one product name expected, got {titles}"


# ------------------------------------------------------------------ RT-S11-03: hostile CPE values


def test_rt03_cpe_colliding_and_hostile_pairs_stay_distinct(tmp_path: Path) -> None:
    from standard.refdata.stage import check_records, parse_release

    pairs = [
        ("a", r"b\:c"),  # vendor a, product b:c
        (r"a\:b", "c"),  # vendor a:b, product c
        (r"a\\", "x"),  # vendor `a\` (escaped backslash)
        ("a", r"\\x"),  # product `\x`
        ("-", "-"),
        ("ünï", "prödükt"),
    ]
    folder = cpe_release(
        tmp_path, "2026-11-18", [(fs(v, p), False, [f"T {i}"]) for i, (v, p) in enumerate(pairs)]
    )
    parsed = parse_release("cpe", folder)
    ids = [r.external_id for r in parsed.records]
    say("03.ids", repr(ids))
    assert len(ids) == len(pairs) == len(set(ids)), ids
    errors = check_records(parsed)
    say("03.errors", repr(errors))
    assert errors == []


def test_rt03_cpe_product_of_only_underscores_does_not_reject_the_release(tmp_path: Path) -> None:
    from standard.refdata.stage import check_records, parse_release

    folder = cpe_release(
        tmp_path,
        "2026-11-18",
        [(fs("acme", "_"), False, ["Underscore 1.0"]), (fs("acme", "ok"), False, ["Ok 1.0"])],
    )
    errors = check_records(parse_release("cpe", folder))
    say("03.underscore", repr(errors))
    assert errors == [], "one product `_` makes the whole release invalid (blank derived key name)"


@pytest.mark.parametrize("tag, title", [("nul", "a\x00b 1.0"), ("surrogate", "a\ud800b 1.0")])
def test_rt03_cpe_hostile_title_in_a_db_load_fails_cleanly(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path, tag: str, title: str
) -> None:
    data = tmp_path / "data"
    cpe_release(
        data,
        "2026-11-18",
        [(fs("acme", "ok"), False, ["Ok 1.0"]), (fs("acme", "bad"), False, [title])],
    )
    with fresh_stdref(refdb, work_db, tmp_path / "env", data) as (env, ref_url):
        r = load(env, "cpe", "2026-11-18")
        row = release_row(ref_url, "cpe", "2026-11-18")
        say(f"03.{tag}", f"exit={r.returncode} row={row and row['status']} out={out(r)[-300:]!r}")
        assert r.returncode == 0 or (
            row is not None and row["status"] != "active" and "Traceback" not in out(r)
        ), f"exit {r.returncode}, row {row}, {out(r)[-600:]}"


# ------------------------------------------------------------------ RT-S11-04: PSL hostile URLs

HOSTILE = [
    ("https://www.example.co.uk/x", "example.co.uk"),
    ("example.co.uk", "example.co.uk"),
    ("co.uk", ""),
    ("http://user:pw@www.example.co.uk:8080/p?q#f", "example.co.uk"),
    ("https://example.co.uk@evil.com/", "evil.com"),
    ("https://evil.com#@www.example.co.uk/", "evil.com"),
    ("https://evil.com?@www.example.co.uk/", "evil.com"),
    ("https://evil.com/@www.example.co.uk", "evil.com"),
    ("https://evil.com\\@www.example.co.uk/", "evil.com"),
    ("http://192.168.0.1/", ""),
    ("http://[::1]/", ""),
    ("localhost", ""),
    ("", ""),
    ("  https://example.com  ", "example.com"),
    ("https://WWW.Example.CO.UK/", "example.co.uk"),
    ("https://www.example.co.uk./", "example.co.uk"),
    ("https://a.b.ck/", "a.b.ck"),
    ("https://www.ck/", "www.ck"),
]


def test_rt04_registered_domain_hostile_urls(tmp_path: Path) -> None:
    from standard import norm

    data = tmp_path / "data"
    psl_release(data, "2026-11-18", PSL_RULES)
    bad: list[str] = []
    with contextlib.chdir(app_env(tmp_path / "app", data)):
        for url, want in HOSTILE:
            try:
                got: Any = norm.registered_domain(url)
            except Exception as exc:  # the probe records every kind of failure
                got = f"EXC {type(exc).__name__}"
            say("04", f"{url!r} -> {got!r} (want {want!r})")
            if got != want:
                bad.append(f"{url!r}: {got!r} != {want!r}")
        t0 = time.perf_counter()
        long_host = "https://" + "a." * 100000 + "co.uk/"
        got_long = norm.registered_domain(long_host)
        say("04.long", f"{time.perf_counter() - t0:.2f}s -> {got_long!r}")
    assert not bad, bad


def test_rt05_private_suffix_does_not_merge_two_tenants(tmp_path: Path) -> None:
    from standard import norm

    data = tmp_path / "data"
    psl_release(data, "2026-11-18", PSL_RULES)
    with contextlib.chdir(app_env(tmp_path / "app", data)):
        a = norm.registered_domain("https://foo.github.io/")
        b = norm.registered_domain("https://bar.github.io/")
    say("05.private", f"foo.github.io -> {a!r}; bar.github.io -> {b!r}")
    assert a != b, "two tenants of a private suffix have one registered domain"


@pytest.mark.parametrize(
    "tag, text, name",
    [
        ("html", "<html>404 Not Found</html>\n", "public_suffix_list.dat"),
        ("empty", "", "public_suffix_list.dat"),
        ("nofile", "", ""),
    ],
)
def test_rt05_newest_psl_release_that_the_load_would_reject(
    tmp_path: Path, tag: str, text: str, name: str
) -> None:
    from standard import norm

    data = tmp_path / "data"
    psl_release(data, "2026-01-01", PSL_RULES)
    psl_release(data, "2026-02-01", text, name=name)  # newer, MANIFEST.json, no ICANN marker
    with contextlib.chdir(app_env(tmp_path / "app", data)):
        try:
            got: Any = norm.registered_domain("https://www.example.co.uk/x")
        except Exception as exc:  # the probe records every kind of failure
            got = f"EXC {type(exc).__name__}: {str(exc)[:120]}"
    say(f"05.{tag}", repr(got))
    assert got == "example.co.uk" or (isinstance(got, str) and got.startswith("EXC PslError")), got


def test_rt06_registered_domain_cost_per_call_and_hostile_data_dir(tmp_path: Path) -> None:
    from standard import norm

    data = tmp_path / "d a#t?a%41é+x"
    psl_release(data, "2026-11-18", PSL_RULES)
    n = 3000
    with contextlib.chdir(app_env(tmp_path / "app", data)):
        assert norm.registered_domain("https://www.example.co.uk/x") == "example.co.uk"
        t0 = time.perf_counter()
        results = {norm.registered_domain(f"https://www{i}.example.co.uk/x") for i in range(n)}
        per_call = (time.perf_counter() - t0) / n
    say("06.cost", f"{per_call * 1e6:.0f} us/call over {n} calls (ROR has ~120k records)")
    assert results == {"example.co.uk"}
    assert per_call < 0.0005, f"{per_call * 1e3:.2f} ms per call (config read and glob each time)"


# ------------------------------------------------------------------ RT-S11-07: linguist and ISO


def folder_with(tmp_path: Path, source: str, name: str, raw: bytes) -> Path:
    folder = tmp_path / source
    folder.mkdir()
    (folder / name).write_bytes(raw)
    return folder


def test_rt07_linguist_duplicate_top_level_key_is_not_silently_dropped(tmp_path: Path) -> None:
    from standard.refdata.loaders import LoaderError
    from standard.refdata.stage import parse_release

    text = "Foo:\n  type: programming\nFoo:\n  type: data\nBar:\n  type: prose\n"
    folder = folder_with(tmp_path, "linguist", "languages.yml", text.encode())
    try:
        parsed = parse_release("linguist", folder)
        got = f"{len(parsed.records)} records (file has 3 key lines)"
    except LoaderError as exc:
        got = f"LoaderError {str(exc)[:80]}"
    say("07.dupkey", got)
    assert got.startswith("LoaderError"), got


def test_rt07_linguist_empty_aliases_key_is_no_aliases(tmp_path: Path) -> None:
    from standard.refdata.stage import parse_release

    text = "Foo:\n  type: programming\n  aliases:\nBar:\n  type: prose\n"
    folder = folder_with(tmp_path, "linguist", "languages.yml", text.encode())
    parsed = parse_release("linguist", folder)  # raises LoaderError today
    say("07.nullaliases", repr([r.external_id for r in parsed.records]))
    assert [r.external_id for r in parsed.records] == ["Foo", "Bar"]


def test_rt07_iso639_crlf_bom_no_trailing_newline_whitespace_codes(tmp_path: Path) -> None:
    from standard.refdata.stage import check_records, parse_release

    head = "Id\tPart2b\tPart2t\tPart1\tScope\tLanguage_Type\tRef_Name\tComment"
    rows = [
        "deu\tger\tdeu\tde\tI\tL\tGerman\t",
        'aaa\t \t \t  \tI\tL\t"Quoted, Name"\tx',
        "zzz\t\t\t\tI\tL\tZéd\t",
    ]
    raw = ("﻿" + "\r\n".join([head, *rows])).encode()  # CRLF, BOM, no final newline
    folder = folder_with(tmp_path, "iso639_3", "iso-639-3.tab", raw)
    parsed = parse_release("iso639_3", folder)
    by_id = {r.external_id: [(n.text, n.kind) for n in r.names] for r in parsed.records}
    say("07.iso", repr(by_id))
    assert check_records(parsed) == []
    assert by_id["deu"] == [
        ("German", "iso639_ref_name"),
        ("deu", "iso639_code"),
        ("ger", "iso639_code"),
        ("de", "iso639_code"),
    ]
    assert by_id["aaa"] == [('"Quoted, Name"', "iso639_ref_name"), ("aaa", "iso639_code")]
    assert by_id["zzz"] == [("Zéd", "iso639_ref_name"), ("zzz", "iso639_code")]


def test_rt07_iso639_duplicate_id_is_an_error(tmp_path: Path) -> None:
    from standard.refdata.stage import check_records, parse_release

    head = "Id\tPart2b\tPart2t\tPart1\tScope\tLanguage_Type\tRef_Name\tComment"
    row = "aaa\t\t\t\tI\tL\tA\t"
    folder = folder_with(tmp_path, "iso639_3", "iso-639-3.tab", f"{head}\n{row}\n{row}\n".encode())
    errors = check_records(parse_release("iso639_3", folder))
    say("07.isodup", repr(errors))
    assert any("duplicate external_id" in e for e in errors)


# ------------------------------------------------------------------ RT-S11-08: real data, own SQL

DEPRECATED_BY_PAIR = "SELECT content->'attributes'->>'vendor', content->'attributes'->>'product', "
DEPRECATED_BY_PAIR += "ec.status::text, content->>'status', ec.external_id, content->'names' "
DEPRECATED_BY_PAIR += "FROM ref.external_concept ec JOIN ref.authority a USING (authority_id) "
DEPRECATED_BY_PAIR += "JOIN ref.external_concept_version v USING (concept_id) "
DEPRECATED_BY_PAIR += "WHERE a.code = %s AND v.release_id = %s"


def release_id(ref_url: str, source: str, version: str) -> int:
    row = release_row(ref_url, source, version)
    assert row is not None and row["status"] == "active", (source, row)
    return int(row["release_id"])


def test_rt08_real_releases_own_oracle_and_sql(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path
) -> None:
    cpe_dir, cpe_v = release("cpe")
    lin_dir, lin_v = release("linguist")
    iso_dir, iso_v = release("iso639_3")
    psl_dir, psl_v = release("psl")

    # Oracle for the CPE status rule: the test's own reading of the feed (test helpers, not src).
    all_dep: dict[tuple[str, str], bool] = {}
    for _member, data in cpe_chunks(cpe_dir / CPE_FILE):
        for item in data["products"]:
            cpe = item["cpe"]
            f = split_cpe_fs(cpe["cpeName"])
            key = (unquote_cpe(f[CPE_VENDOR]), unquote_cpe(f[CPE_PRODUCT]))
            all_dep[key] = all_dep.get(key, True) and cpe["deprecated"]
    want_dep = {k for k, v in all_dep.items() if v}

    with fresh_stdref(refdb, work_db, tmp_path / "env", cpe_dir.parents[2]) as (env, ref_url):
        for source, version in (
            ("cpe", cpe_v),
            ("linguist", lin_v),
            ("iso639_3", iso_v),
            ("psl", psl_v),
        ):
            r = load(env, source, version)
            peak = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss // 1024
            say("08.rss", f"{source} load exit={r.returncode} max child RSS so far {peak} MB")
            assert r.returncode == 0, f"{source}: {out(r)[-1500:]}"
        with psycopg.connect(ref_url, autocommit=True) as conn:
            rid = release_id(ref_url, "cpe", cpe_v)
            rows = conn.execute(DEPRECATED_BY_PAIR, ["cpe", rid]).fetchall()
            got_dep = {(v, p) for v, p, st, cst, _e, _n in rows if st == "deprecated"}
            content_mismatch = sum(1 for _v, _p, st, cst, _e, _n in rows if st != cst)
            say(
                "08.cpe",
                f"concepts={len(rows)} pairs={len(all_dep)} want_dep={len(want_dep)} "
                f"got_dep={len(got_dep)} status!=content.status={content_mismatch}",
            )
            key_bad = sum(
                1
                for v, p, _st, _c, _e, names in rows
                for n in names
                if n["kind"] == "cpe_derived_key" and n["text"] != p.replace("_", " ")
            )
            other_kinds = {n["kind"] for *_h, names in rows for n in names} - {
                "cpe_derived_title",
                "cpe_derived_key",
            }
            titles = [
                n["text"] for *_h, names in rows for n in names if n["kind"] == "cpe_derived_title"
            ]
            leaked = [t for t in titles if re.search(r"\d+(\.\d+)+\s*$", t)]
            say(
                "08.cpe.names",
                f"titles={len(titles)} ending_in_dotted_number={len(leaked)} "
                f"sample={leaked[:5]!r} key_bad={key_bad} other_kinds={other_kinds}",
            )
            # linguist: type attribute against the YAML read by the test.
            langs = linguist_languages(lin_dir / "languages.yml")
            lid = release_id(ref_url, "linguist", lin_v)
            lrows = conn.execute(
                "SELECT ec.external_id, content->'attributes'->>'type' "
                "FROM ref.external_concept ec "
                "JOIN ref.authority a USING (authority_id) JOIN ref.external_concept_version v "
                "USING (concept_id) WHERE a.code = 'linguist' AND v.release_id = %s",
                [lid],
            ).fetchall()
            type_diff = {k for k, t in lrows if langs[k]["type"] != t}
            say(
                "08.linguist", f"concepts={len(lrows)} yaml={len(langs)} type_diff={len(type_diff)}"
            )
            # ISO 639-3: every row's codes against the file.
            _h, irows = iso639_rows(iso_dir / "iso-639-3.tab")
            iid = release_id(ref_url, "iso639_3", iso_v)
            nrows = conn.execute(
                "SELECT ec.external_id, content->'names' FROM ref.external_concept ec "
                "JOIN ref.authority a USING (authority_id) JOIN ref.external_concept_version v "
                "USING (concept_id) WHERE a.code = 'iso639_3' AND v.release_id = %s",
                [iid],
            ).fetchall()
            got_codes = {
                k: {n["text"] for n in ns if n["kind"] == "iso639_code"} for k, ns in nrows
            }
            iso_diff = [r["Id"] for r in irows if got_codes.get(r["Id"]) != iso639_codes(r)]
            want_ref = {r["Id"]: r["Ref_Name"] for r in irows}
            ref_diff = [
                k
                for k, ns in nrows
                if [n["text"] for n in ns if n["kind"] == "iso639_ref_name"] != [want_ref[k]]
            ]
            say(
                "08.iso",
                f"concepts={len(nrows)} rows={len(irows)} code_diff={iso_diff[:5]} "
                f"ref_diff={ref_diff[:5]}",
            )
            # PSL counts: own line count between the section markers.
            lines = [
                ln.strip() for ln in (psl_dir / "public_suffix_list.dat").read_text().splitlines()
            ]

            def count(begin: str, end: str, lines: list[str] = lines) -> int:
                body = lines[lines.index(begin) + 1 : lines.index(end)]
                return sum(1 for ln in body if ln and not ln.startswith("//"))

            want = {
                "icann_rules": count("// ===BEGIN ICANN DOMAINS===", "// ===END ICANN DOMAINS==="),
                "private_rules": count(
                    "// ===BEGIN PRIVATE DOMAINS===", "// ===END PRIVATE DOMAINS==="
                ),
            }
            prow = release_row(ref_url, "psl", psl_v)
            say(
                "08.psl",
                f"want={want} counts={ {k: (prow or {}).get('counts', {}).get(k) for k in want} }",
            )
    assert got_dep == want_dep, f"{len(got_dep ^ want_dep)} pairs differ in status"
    assert content_mismatch == 0 and key_bad == 0 and not other_kinds
    assert not leaked, f"{len(leaked)} of {len(titles)} derived titles still end in a version"
    assert not type_diff and len(lrows) == len(langs)
    assert not iso_diff and not ref_diff and len(nrows) == len(irows)
    assert prow is not None
    assert {k: prow["counts"].get(k) for k in want} == want
