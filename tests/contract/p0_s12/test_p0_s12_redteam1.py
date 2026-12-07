"""P0-S12 red team round 1 (evidence/P0-S12/REDTEAM.md, findings 1-3): the two loaders' input-shape
findings, pinned against `parse()` directly — pure functions, no containers (the probes' shape).

F1 (`wikidata.py::term`): W3C "SPARQL 1.1 Query Results CSV and TSV Formats" §4 serializes
literals "in the format specified by Turtle", whose escape set is \\b \\t \\n \\r \\f \" \' \\\\
plus \\uXXXX and \\UXXXXXXXX. A name written `caf\\u00e9` must decode to `café` and
`\\U0001F600 emoji` to `😀 emoji`; an escape outside Turtle's set (or one naming no character, e.g. a surrogate)
keeps its backslash — the plan text is silent on it, and dropping the backslash silently
corrupts a spec-round-trippable byte sequence into different text (finding 1).

F2 (`vocab.py::parse`): YAML 1.2 requires unique mapping keys, but `yaml.safe_load` is
last-key-wins and collapses a duplicate before the loader sees it, silently losing an item
inside the owner's SHA-256-bound approval. The loader must refuse the file naming the key.

F3 (`vocab.py::pairs`): `aliases: 0` and `aliases: ""` are the wrong type, not an empty list;
`item.get(key) or []` turned any falsy value into "no entries" silently. A missing/null value
stays "no entries"; any other non-list is the coded schema error naming the item and key.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from p0_s12_refdata import ENTITY_PREFIX, PROPERTIES, TSV_HEADER
from standard.refdata.loaders import LoaderError
from standard.refdata.loaders import vocab as vocab_loader
from standard.refdata.loaders import wikidata as wikidata_loader

# --------------------------------------------------------------------------- F1


def _row(qid: str, name: str, lang: str = "en") -> str:
    return f"<{ENTITY_PREFIX}{qid}>\t\"T1\"\t{name}\t\"{lang}\"\t\"label\""


def test_P0_S12_RT1_w3c_tsv_escapes_decode_or_keep_the_backslash(tmp_path: Path) -> None:
    # W3C TSV §4.1.2 binds literal serialization to Turtle; these are the exact rows of the
    # red-team probe (evidence/P0-S12/redteam/probe1_w3c_tsv_escapes.py).
    rows = {
        "P249": [
            _row("Q101", '"caf\\u00e9"@fr', "fr"),
            _row("Q101", r'"\U0001F600 emoji"@en'),
            _row("Q102", r'"a\tb"@en'),
            _row("Q102", r'"c\nd"@en'),
            _row("Q103", r'"say \"hi\""@en'),
            # not a Turtle escape: must keep its backslash, never decode to "axb"
            _row("Q104", r'"a\xb"@en'),
            # a well-formed \u escape naming a surrogate: no character to decode, same rule
            _row("Q105", r'"a\uD800b"@en'),
        ],
    }
    for prop in PROPERTIES:  # parse() requires one file per property
        lines = [TSV_HEADER] + rows.get(prop, [])
        (tmp_path / f"{prop}.tsv").write_text("\n".join(lines) + "\n", encoding="utf-8")

    parsed = wikidata_loader.parse(tmp_path)
    names = {r.external_id: {n.text for n in r.names} for r in parsed.records}
    assert names.get("Q101") == {"café", "\U0001F600 emoji"}, (
        f"W3C \\uXXXX / \\UXXXXXXXX escapes corrupted: Q101 names {names.get('Q101')!r}"
    )
    assert names.get("Q102") == {"a\tb", "c\nd"}, (
        f"\\t / \\n escapes corrupted: Q102 names {names.get('Q102')!r}"
    )
    assert names.get("Q103") == {'say "hi"'}, (
        f'\\" escape corrupted: Q103 names {names.get("Q103")!r}'
    )
    assert names.get("Q104") == {"a\\xb"}, (
        f"unknown escape lost data: Q104 names {names.get('Q104')!r}, expected the text with "
        "its backslash kept ('a\\\\xb')"
    )
    assert names.get("Q105") == {"a\\uD800b"}, (
        f"surrogate-naming escape lost data: Q105 names {names.get('Q105')!r}"
    )


# --------------------------------------------------------------------------- F2

_DUP_ID = (
    "- id: lost_id\n  id: kept_id\n  kind: seniority\n  label_en: A\n"
    "  definition: d\n  aliases: []\n  maps_to: []\n"
)
_CLEAN_ID = (
    "- id: kept_id\n  kind: seniority\n  label_en: A\n"
    "  definition: d\n  aliases: []\n  maps_to: []\n"
)


def _vocab_parse(tmp_path: Path, name: str, text: str):
    folder = tmp_path / name
    folder.mkdir()
    (folder / "vocabulary.yaml").write_text(text, encoding="utf-8")
    return vocab_loader.parse(folder)


def test_P0_S12_RT1_duplicate_yaml_mapping_key_is_refused_naming_it(
    tmp_path: Path,
) -> None:
    # A duplicate `id:` inside one item: safe_load is last-wins and would silently load only
    # `kept_id` (#264 validation cannot see the collapsed key; the approval binds the file).
    with pytest.raises(LoaderError) as excinfo:
        _vocab_parse(tmp_path, "dupkey", _DUP_ID)
    message = str(excinfo.value)
    assert "duplicate" in message.lower(), (
        f"the rejection of a duplicate mapping key does not say duplicate: {message!r}"
    )
    assert "id" in message, f"the rejection does not name the duplicated key 'id': {message!r}"

    # The same holds inside a nested mapping (an alias entry with two `text:` keys).
    nested = (
        "- id: a\n  kind: seniority\n  label_en: A\n  definition: d\n"
        "  aliases: [{text: x, text: y, lang: en}]\n  maps_to: []\n"
    )
    with pytest.raises(LoaderError) as excinfo:
        _vocab_parse(tmp_path, "dupnested", nested)
    assert "text" in str(excinfo.value), (
        f"the rejection of the nested duplicate key does not name 'text': "
        f"{str(excinfo.value)!r}"
    )

    # Without the duplicate the same item parses (the rejection is the duplicate's).
    parsed = _vocab_parse(tmp_path, "clean", _CLEAN_ID)
    assert [r.external_id for r in parsed.records] == ["kept_id"]


# --------------------------------------------------------------------------- F3

_ALIASES_REJECT = pytest.mark.parametrize("value", ["0", '""', "5", "hello", "{}", "true"])


@_ALIASES_REJECT
def test_P0_S12_RT1_falsy_or_wrong_type_aliases_is_the_coded_error(
    tmp_path: Path, value: str
) -> None:
    text = (
        "- id: a\n  kind: seniority\n  label_en: A\n  definition: d\n"
        f"  aliases: {value}\n  maps_to: []\n"
    )
    with pytest.raises(LoaderError) as excinfo:
        _vocab_parse(tmp_path, f"aliases-{value}", text)
    message = str(excinfo.value)
    assert "aliases" in message and "a" in message, (
        f"aliases: {value} was not rejected with the schema error naming 'aliases': {message!r}"
    )


@_ALIASES_REJECT
def test_P0_S12_RT1_falsy_or_wrong_type_maps_to_is_the_coded_error(
    tmp_path: Path, value: str
) -> None:
    text = (
        "- id: a\n  kind: seniority\n  label_en: A\n  definition: d\n"
        f"  aliases: []\n  maps_to: {value}\n"
    )
    with pytest.raises(LoaderError) as excinfo:
        _vocab_parse(tmp_path, f"maps-to-{value}", text)
    assert "maps_to" in str(excinfo.value), (
        f"maps_to: {value} was not rejected with the schema error naming 'maps_to': "
        f"{str(excinfo.value)!r}"
    )


def test_P0_S12_RT1_missing_or_null_lists_stay_no_entries(tmp_path: Path) -> None:
    # `aliases:` null and a missing `maps_to` mean no entries (not a wrong type): the item
    # loads with its label name only.
    parsed = _vocab_parse(
        tmp_path,
        "null-lists",
        "- id: a\n  kind: seniority\n  label_en: A\n  definition: d\n  aliases: null\n",
    )
    assert [(n.text, n.kind) for n in parsed.records[0].names] == [("A", "vocab_label")]
    assert parsed.crosswalks == []
