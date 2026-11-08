"""Unit tests of the P0-S12 loaders (Wikidata TSV, vocabulary YAML) and the QLever gate on tiny
files in the real formats. Expectations are worked out by hand (AGENTS.md L2); the contract tests
T01-T10 run the same code on generated and owner releases."""

from __future__ import annotations

from pathlib import Path

import pytest

from standard.refdata import fetch
from standard.refdata.loaders import LoaderError, vocab, wikidata
from standard.refdata.stage import parse_release

HEADER = "?item\t?id\t?name\t?lang\t?src"


def write_tsv(folder: Path, rows: dict[str, list[str]]) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    for prop in wikidata.ATTRIBUTES:
        (folder / f"{prop}.tsv").write_text("\n".join([HEADER, *rows.get(prop, [])]) + "\n")
    return folder


def row(item: str, ident: str, name: str, lang: str, src: str) -> str:
    return f'<http://www.wikidata.org/entity/{item}>\t{ident}\t"{name}"@{lang}\t"{lang}"\t"{src}"'


def test_term_reads_iris_literals_and_escapes() -> None:
    assert wikidata.term("<https://a.example/>", "f") == "https://a.example/"
    assert wikidata.term('"a\\tb\\n\\"c\\\\"@en', "f") == 'a\tb\n"c\\'
    assert wikidata.term('"5"^^<http://www.w3.org/2001/XMLSchema#integer>', "f") == "5"
    assert wikidata.term("42", "f") == "42"
    with pytest.raises(LoaderError, match="not W3C TSV"):
        wikidata.term('"open', "f")


def test_wikidata_merges_files_per_item_and_excludes_malformed_ids(tmp_path: Path) -> None:
    folder = write_tsv(
        tmp_path,
        {
            "P4652": [row("Q5", '"u-1"', "Engineer", "en", "label")],
            "P4644": [row("Q5", '"u-2"', "Ingenieur", "de", "alias")],
            "P856": [
                row("Q5", "<https://x.example/>", "Engineer", "en", "label"),
                row("Q05", "<https://bad.example/>", "Bad", "en", "label"),
            ],
        },
    )

    parsed = parse_release("wikidata", folder)

    ((rec),) = parsed.records
    assert (rec.external_id, rec.concept_type) == ("Q5", "wikidata_item")
    assert [(n.text, n.lang, n.kind) for n in rec.names] == [
        ("Ingenieur", "de", "wikidata_alias"),  # sorted by kind, then language, then text
        ("Engineer", "en", "wikidata_label"),
    ]
    assert rec.attributes == {"esco_uri": ["u-1", "u-2"], "website": ["https://x.example/"]}
    assert parsed.excluded == 1
    assert parsed.counts["excluded"] == {"count": 1, "malformed_qid": ["Q05 (P856.tsv)"]}
    assert parsed.counts["per_property"]["P856"] == 2


def test_wikidata_stops_on_a_wrong_header_or_a_missing_file(tmp_path: Path) -> None:
    folder = write_tsv(tmp_path, {})
    (folder / "P249.tsv").write_text("?item\t?id\n")
    with pytest.raises(LoaderError, match="P249.tsv has header"):
        parse_release("wikidata", folder)
    (folder / "P249.tsv").unlink()
    with pytest.raises(LoaderError, match="P249.tsv is missing"):
        parse_release("wikidata", folder)


def write_yaml(folder: Path, text: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / vocab.FILE).write_text(text, encoding="utf-8")
    return folder


def test_vocab_items_become_concepts_with_names_definition_and_crosswalk(tmp_path: Path) -> None:
    folder = write_yaml(
        tmp_path,
        """
- id: sen-1
  kind: seniority
  label_en: Senior
  definition: Many years.
  aliases: [{text: Leiter, lang: de}]
  maps_to: [{authority: isco08, external_id: "1"}]
- {id: fn-1, kind: job_function, label_en: Sales, definition: Sells.}
""",
    )

    parsed = parse_release("std_vocab", folder)

    first, second = parsed.records
    assert (first.external_id, first.concept_type) == ("sen-1", "seniority")
    assert [(n.text, n.lang, n.kind) for n in first.names] == [
        ("Senior", "en", "vocab_label"),
        ("Leiter", "de", "vocab_alias"),
    ]
    assert first.attributes == {"definition": "Many years."}
    assert (second.external_id, second.concept_type) == ("fn-1", "job_function")
    assert [(x.from_id, x.to_authority, x.to_id) for x in parsed.crosswalks] == [
        ("sen-1", "isco08", "1")
    ]


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("- {id: a, kind: seniority, label_en: A, definition: d}\n" * 2, "'a' twice"),
        ("- {id: a, kind: rank, label_en: A, definition: d}\n", "kind 'rank'"),
        ("- {id: a, kind: seniority, definition: d}\n", "'label_en'"),
        ("{}\n", "non-empty top-level list"),
    ],
)
def test_vocab_rejects_a_bad_list_naming_the_problem(
    tmp_path: Path, text: str, message: str
) -> None:
    with pytest.raises(LoaderError, match=message):
        parse_release("std_vocab", write_yaml(tmp_path, text))


def test_qlever_gate_opens_only_on_a_recorded_verification(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    doc = tmp_path / "reference-data-setup.md"
    monkeypatch.setattr(fetch, "SETUP_DOC", doc)
    quote = "### 4.11 Wikidata\n\nAdd `QLever terms: verified <date>, <URL>` here.\n\n---\n## 5\n"
    for text in ("", quote):
        doc.write_text(text)
        with pytest.raises(fetch.RefdataError, match="QLever terms unverified"):
            fetch.check_qlever_gate()
    doc.write_text(
        quote.replace("---\n", "QLever terms: verified 2026-11-09, https://q.example\n\n")
    )
    fetch.check_qlever_gate()
