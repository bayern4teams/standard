"""The replacement name of an in-place correction (20-phase-1.md P1-S11; design.md D16, #42-#44).

Pure core: `inplace_name` takes the current global names of one entity and returns the one name to
write into the source column, or None when the original value must stay (#44). The rules of an
entity type are tried in order; the first rule that yields exactly one distinct name decides. A
rule with no name or with two names or more passes to the next rule. `en-GB` is never a rule (#42).
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import NamedTuple


class Name(NamedTuple):
    """One current, global row of `ref.entity_name`."""

    name: str
    lang: str | None
    name_type: str
    source_kind: str
    trusted: bool


Rule = Callable[[Name], bool]


def english(lang: str) -> Rule:
    return lambda n: n.name_type == "common" and n.trusted and n.lang == lang


RULES: dict[str, list[Rule]] = {
    # The official registered name, never translated (#43).
    "organization": [
        lambda n: n.source_kind == "gleif_legal",
        lambda n: n.source_kind == "ror_display",
    ],
    # CPE-only entities match no rule: all their names are untrusted.
    "technology": [
        lambda n: n.source_kind == "linguist_name",
        lambda n: n.source_kind == "onet_software_name",
    ],
}
OTHER_TYPES = [english("en-US"), english("en")]


def inplace_name(entity_type: str, names: Iterable[Name]) -> str | None:
    """The name for an entity of `entity_type`, or None (counted as
    `inplace_skipped_no_unique_english`)."""
    names = list(names)
    for rule in RULES.get(entity_type, OTHER_TYPES):
        found = {n.name for n in names if rule(n)}
        if len(found) == 1:
            return found.pop()
    return None
