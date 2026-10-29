"""Unit tests of the P0-S11 loaders (CPE, linguist, ISO 639-3, PSL) and `norm.registered_domain`
on tiny files in the real formats. Expectations are worked out by hand (AGENTS.md L2); the
contract tests T01-T06 run the same code on the real and the generated releases."""

from __future__ import annotations

import io
import json
import tarfile
from pathlib import Path

import pytest

from standard import norm
from standard.refdata.loaders import LoaderError, cpe, iso639_3, linguist, psl
from standard.refdata.stage import parse_release


def cpe_tar(folder: Path, items: list[tuple[str, bool, list[tuple[str, str]]]]) -> Path:
    """A CPE feed with one JSON member: items are (cpeName, deprecated, [(title, lang)])."""
    body = {
        "products": [
            {
                "cpe": {
                    "cpeName": name,
                    "deprecated": deprecated,
                    "titles": [{"title": t, "lang": lang} for t, lang in titles],
                }
            }
            for name, deprecated, titles in items
        ]
    }
    data = json.dumps(body).encode()
    folder.mkdir(parents=True, exist_ok=True)
    with tarfile.open(folder / cpe.FILE, "w:gz") as tar:
        info = tarfile.TarInfo("chunks/one.json")
        info.size = len(data)
        tar.addfile(info, io.BytesIO(data))
    return folder


def test_split_fs_splits_at_unquoted_colons_only() -> None:
    assert cpe.split_fs("a:b:c") == ["a", "b", "c"]
    assert cpe.split_fs(r"a:b\:c:d") == ["a", r"b\:c", "d"]
    assert cpe.split_fs(r"a\\:b") == [r"a\\", "b"]  # an escaped backslash does not quote the colon
    assert cpe.split_fs("a:") == ["a", ""]


def test_unquote_and_quote_are_inverse_on_colons_and_backslashes() -> None:
    assert cpe.unquote(r"micro\$oft") == "micro$oft"
    assert cpe.unquote(r"a\\b") == "a\\b"
    assert cpe.unquote("plain") == "plain"
    assert cpe.unquote("end\\") == "end\\"  # a trailing backslash quotes nothing
    assert cpe.quote("a:b\\c") == "a\\:b\\\\c"
    assert cpe.unquote(cpe.quote("a:b\\c")) == "a:b\\c"


def test_derived_title_removes_only_the_version_word_at_the_end() -> None:
    assert cpe.derived_title("Acme Tool 1.2", "1.2") == "Acme Tool"
    assert cpe.derived_title("  Acme Tool 1.2  ", "1.2") == "Acme Tool"
    assert cpe.derived_title("Acme 1.2 Tool", "1.2") == "Acme 1.2 Tool"
    assert cpe.derived_title("Acme Tool 11.2", "1.2") == "Acme Tool 11.2"  # not a whole word
    assert cpe.derived_title("Acme Tool -", "-") == "Acme Tool -"  # NA: nothing to remove
    assert cpe.derived_title("Acme Tool *", "*") == "Acme Tool *"
    assert cpe.derived_title("1.2", "1.2") == "1.2"  # no space before it: not a version token


def test_cpe_parse_merges_versions_and_quoting_and_applies_deprecated_only_if_all(
    tmp_path: Path,
) -> None:
    folder = cpe_tar(
        tmp_path,
        [
            ("cpe:2.3:a:acme:tool_x:1.0:*:*:*:*:*:*:*", True, [("Acme Tool X 1.0", "en")]),
            ("cpe:2.3:a:acme:tool_x:2.0:*:*:*:*:*:*:*", False, [("Acme Tool X 2.0", "en")]),
            (
                "cpe:2.3:a:acme:old:1:*:*:*:*:*:*:*",
                True,
                [("Acme Old 1", "en"), ("エーシー 1", "ja")],
            ),
            (r"cpe:2.3:a:ac\:me:to\$ol:-:*:*:*:*:*:*:*", False, [("Quoted", "en")]),
            (r"cpe:2.3:a:ac\:me:to$ol:-:*:*:*:*:*:*:*", False, [("Quoted", "en")]),
        ],
    )
    parsed = parse_release("cpe", folder)
    by_id = {r.external_id: r for r in parsed.records}
    assert set(by_id) == {"acme:tool_x", "acme:old", r"ac\:me:to$ol"}
    assert (parsed.rows, parsed.expected, parsed.excluded) == (5, 3, 2)
    tool = by_id["acme:tool_x"]
    assert tool.status == "active"  # one of two names is not deprecated
    assert tool.attributes == {"vendor": "acme", "product": "tool_x"}
    assert [(n.text, n.kind) for n in tool.names] == [
        ("Acme Tool X", "cpe_derived_title"),
        ("tool x", "cpe_derived_key"),
    ]
    old = by_id["acme:old"]
    assert old.status == "deprecated"
    assert [(n.text, n.lang) for n in old.names if n.kind == "cpe_derived_title"] == [
        ("Acme Old", "en"),
        ("エーシー", "ja"),
    ]
    quoted = by_id[r"ac\:me:to$ol"]  # both spellings of the product are one concept
    assert quoted.attributes == {"vendor": "ac:me", "product": "to$ol"}
    assert [n.text for n in quoted.names if n.kind == "cpe_derived_key"] == ["to$ol"]


def test_cpe_rejects_a_name_that_is_not_a_2_3_formatted_string(tmp_path: Path) -> None:
    folder = cpe_tar(tmp_path, [("cpe:/a:acme:tool", False, [("T", "en")])])
    with pytest.raises(LoaderError, match="is not a CPE 2.3 formatted string. Fix: stop and ask"):
        cpe.parse(folder)


def test_cpe_rejects_a_member_without_products(tmp_path: Path) -> None:
    folder = tmp_path
    data = b"{}"
    with tarfile.open(folder / cpe.FILE, "w:gz") as tar:
        info = tarfile.TarInfo("one.json")
        info.size = len(data)
        tar.addfile(info, io.BytesIO(data))
    with pytest.raises(LoaderError, match=r"one.json has no `products` list. Fix: stop and ask"):
        cpe.parse(folder)


LINGUIST_YAML = """\
Python:
  type: programming
  aliases:
  - python3
  - python3
  extensions:
  - ".py"
Markdown:
  type: prose
"""


def test_linguist_parse_names_aliases_and_type(tmp_path: Path) -> None:
    (tmp_path / linguist.FILE).write_text(LINGUIST_YAML, encoding="utf-8")
    parsed = linguist.parse(tmp_path)
    by_id = {r.external_id: r for r in parsed.records}
    assert (parsed.rows, parsed.expected) == (2, 2)
    py = by_id["Python"]
    assert [(n.text, n.kind) for n in py.names] == [
        ("Python", "linguist_name"),
        ("python3", "linguist_alias"),  # a repeated alias is one name; extensions are not names
    ]
    assert py.attributes == {"type": "programming"}
    assert [n.kind for n in by_id["Markdown"].names] == ["linguist_name"]
    assert by_id["Markdown"].attributes == {"type": "prose"}


@pytest.mark.parametrize(
    "text",
    [
        "",
        "- a\n- b\n",
        "Python:\n  aliases: [x]\n",  # no type
        "Python:\n  type: sorcery\n",
        "Python:\n  type: data\n  aliases: x\n",
        "Python:\n  type: data\n  aliases: [yes]\n",  # YAML reads `yes` as True
        "1:\n  type: data\n",  # a key that is not text
    ],
)
def test_linguist_rejects_a_changed_format(tmp_path: Path, text: str) -> None:
    (tmp_path / linguist.FILE).write_text(text, encoding="utf-8")
    with pytest.raises(LoaderError, match="Fix: stop and ask the owner; the"):
        linguist.parse(tmp_path)


ISO_HEADER = "\t".join(iso639_3.HEADER)


def iso_file(folder: Path, *rows: str, header: str = ISO_HEADER) -> Path:
    (folder / iso639_3.FILE).write_text("\n".join([header, *rows]) + "\n", encoding="utf-8")
    return folder


def test_iso639_3_parse_one_concept_per_id_with_codes_once(tmp_path: Path) -> None:
    folder = iso_file(
        tmp_path,
        "deu\tger\tdeu\tde\tI\tL\tGerman\t",
        "aaa\t\t\t\tI\tL\tGhotuo\tnote",
    )
    parsed = iso639_3.parse(folder)
    by_id = {r.external_id: r for r in parsed.records}
    assert (parsed.rows, parsed.expected, len(parsed.records)) == (2, 2, 2)
    deu = by_id["deu"]
    assert deu.concept_type == "iso639_3_language"
    assert [(n.text, n.kind) for n in deu.names] == [
        ("German", "iso639_ref_name"),
        ("deu", "iso639_code"),  # Id and Part2t are the same code: one name
        ("ger", "iso639_code"),
        ("de", "iso639_code"),
    ]
    assert [(n.text, n.kind) for n in by_id["aaa"].names] == [
        ("Ghotuo", "iso639_ref_name"),
        ("aaa", "iso639_code"),
    ]


def test_iso639_3_rejects_a_changed_header_and_a_short_row(tmp_path: Path) -> None:
    with pytest.raises(LoaderError, match="not the verified"):
        iso639_3.parse(iso_file(tmp_path, "deu\tger", header="Id\tPart2b"))
    with pytest.raises(LoaderError, match=r"a row with 2 fields, not 8: \['deu', 'ger'\]"):
        iso639_3.parse(iso_file(tmp_path, "deu\tger"))


PSL_TEXT = """\
// header comment
// ===BEGIN ICANN DOMAINS===

// uk : comment
uk
co.uk
*.ck
!www.ck

// ===END ICANN DOMAINS===
// ===BEGIN PRIVATE DOMAINS===
example.com
// ===END PRIVATE DOMAINS===
after.example
"""


def test_psl_parse_counts_rules_per_section_and_loads_no_concepts(tmp_path: Path) -> None:
    (tmp_path / psl.FILE).write_text(PSL_TEXT, encoding="utf-8")
    parsed = psl.parse(tmp_path)
    assert parsed.records == []
    assert parsed.counts == {"icann_rules": 4, "private_rules": 1}  # not the line after the end
    assert (parsed.rows, parsed.expected, parsed.excluded) == (5, 0, 5)


def test_psl_without_the_icann_marker_is_refused(tmp_path: Path) -> None:
    (tmp_path / psl.FILE).write_text(PSL_TEXT.replace("BEGIN ICANN", "BEGIN"), encoding="utf-8")
    with pytest.raises(LoaderError, match=r"no line '// ===BEGIN ICANN DOMAINS==='. Fix: stop"):
        psl.parse(tmp_path)


# --------------------------------------------------------------------------- registered_domain

ENV = """\
STD_DATA_DIR={data}
STD_ADMIN_URL=postgresql://a:x@127.0.0.1:1/postgres
STD_REF_URL=postgresql://a:x@127.0.0.1:1/stdref
STD_WORK_URL=postgresql://a:x@127.0.0.1:1/stdwork
"""


def app_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, data: Path | None) -> Path:
    """tmp_path/app with a mode 600 .env naming `data` (or no STD_DATA_DIR), as the cwd."""
    app = tmp_path / "app"
    app.mkdir()
    text = ENV.format(data=data) if data else ENV.split("\n", 1)[1]
    (app / ".env").write_text(text, encoding="utf-8")
    (app / ".env").chmod(0o600)
    monkeypatch.chdir(app)
    for key in ("STD_DATA_DIR", "STD_ADMIN_URL", "STD_REF_URL", "STD_WORK_URL"):
        monkeypatch.delenv(key, raising=False)
    return app


def psl_release(data: Path, version: str, rules: str, *, manifest: bool = True) -> None:
    folder = data / "releases" / "psl" / version
    folder.mkdir(parents=True)
    (folder / psl.FILE).write_text(f"{psl.ICANN_BEGIN}\n{rules}\n", encoding="utf-8")
    if manifest:
        (folder / "MANIFEST.json").write_text("{}", encoding="utf-8")


def test_registered_domain_follows_the_newest_release_with_a_manifest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = tmp_path / "data"
    psl_release(data, "2026-01-01", "uk")
    psl_release(data, "2026-02-01", "uk\nco.uk")
    psl_release(data, "2026-03-01", "uk", manifest=False)
    app_folder(tmp_path, monkeypatch, data)
    assert norm.registered_domain("https://www.example.co.uk/x") == "example.co.uk"
    assert norm.registered_domain("http://localhost/") == ""  # no public suffix: empty
    # Another data folder in the same process gets its own list (the cache is keyed by the file).
    other = tmp_path / "other"
    psl_release(other, "2026-01-01", "uk")
    app_folder_2 = tmp_path / "app2"
    app_folder_2.mkdir()
    (app_folder_2 / ".env").write_text(ENV.format(data=other), encoding="utf-8")
    (app_folder_2 / ".env").chmod(0o600)
    monkeypatch.chdir(app_folder_2)
    assert norm.registered_domain("https://www.example.co.uk/x") == "co.uk"


def test_registered_domain_says_how_to_fix_a_missing_setting_or_release(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app_folder(tmp_path, monkeypatch, None)
    with pytest.raises(norm.PslError, match=r"STD_DATA_DIR is not set in .env. Fix: set it"):
        norm.registered_domain("https://example.com")
    (tmp_path / "app" / ".env").write_text(ENV.format(data=tmp_path / "empty"), encoding="utf-8")
    with pytest.raises(norm.PslError, match=r"no psl release in .*Fix: run `std refdata fetch"):
        norm.registered_domain("https://example.com")
