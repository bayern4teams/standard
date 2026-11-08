"""Unit tests of the pure parts of `refdata/merge_suggest.py` (P0-S14)."""

from __future__ import annotations

from pathlib import Path

from standard.norm import norm_value
from standard.refdata import merge_suggest as ms

AUTHORITIES = (
    Path(ms.__file__).parent.parent / "migrations" / "stdref" / "0002_authorities.sql"
).read_text(encoding="utf-8")


def test_trailing_parenthetical_is_removed_once_and_only_at_the_end() -> None:
    def key(name: str) -> str:
        return norm_value(ms.PARENTHETICAL.sub("", name))

    assert key("Python (computer programming)") == "python"
    assert key("C (programming language) ") == "c"
    assert key("(draft) Rust") == "(draft) rust"
    assert key("Go") == "go"


def test_counts_name_every_reason_and_count_new_rows() -> None:
    merge: ms.Merge = {(1, 2, "identical_trusted_name"): {}, (1, 3, "identical_trusted_name"): {}}
    relation: ms.Relation = {(5, 6, "parent", "name_similarity"): (0.5, {})}
    counts = ms.counts_of(merge, relation)
    assert set(counts) == {*ms.MERGE_REASONS, *ms.RELATION_REASONS}
    assert counts["identical_trusted_name"] == 2 and counts["name_similarity"] == 1
    assert counts["wikidata_shared_item"] == 0 == counts["statcan_cip_iscedf"]


def test_every_wikidata_link_names_a_known_authority() -> None:
    for attribute, (authority, _prefix) in ms.WIKIDATA_LINKS.items():
        assert f"'{authority}'" in AUTHORITIES, f"{attribute}: unknown authority {authority}"
