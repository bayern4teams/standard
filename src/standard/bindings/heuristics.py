"""Column-name heuristics and the suspect-value rule, shared by the profile (P0-S16) and by column
binding detection (P1-S03, 20-phase-1.md).

The patterns only order suggestions; a human confirms every binding (D8).
"""

from __future__ import annotations

import re

from standard.norm import tokens

# 20-phase-1.md P1-S03, "Name heuristic": entity type -> case-insensitive patterns over the column
# and table names.
NAME_PATTERNS: dict[str, tuple[str, ...]] = {
    "skill": ("skill",),
    "occupation": ("title", "job", "position", "occupation", "role"),
    "job_title": ("title", "job", "position", "occupation", "role"),
    "organization": (
        "company",
        "employer",
        "organi[sz]ation",
        "org",
        "institution",
        "university",
        "school",
    ),
    "location": ("city", "location", "place", "address", "region", "state", "province"),
    "country": ("country",),
    "language": ("lang", "language"),
    "industry": ("industry", "sector", "naics", "nace", "isic"),
    "field_of_study": ("major", "field_of_study", "discipline", "degree", "study"),
    "technology": ("tech", "tool", "software", "stack", "framework"),
}
_COMPILED = {t: [re.compile(p, re.IGNORECASE) for p in ps] for t, ps in NAME_PATTERNS.items()}

# Suspect thresholds (10-phase-0.md P0-S16 step 3; 20-phase-1.md P1-S05, #121).
MAX_CHARS = 120
MAX_TOKENS = 12
# Types whose values are legitimately long: never flagged (20-phase-1.md, #121).
NOT_SUSPECTED = ("field_of_study", "skill")


def name_entity_types(*names: str) -> list[str]:
    """Entity types whose pattern matches any of the given names (column name, table name)."""
    return [t for t, pats in _COMPILED.items() if any(p.search(n) for p in pats for n in names)]


def suspect_invalid(value: str, entity_type: str) -> bool:
    """True for a value over 120 characters or with more than 12 tokens, except for the types in
    `NOT_SUSPECTED`."""
    if entity_type in NOT_SUSPECTED:
        return False
    return len(value) > MAX_CHARS or len(tokens(value)) > MAX_TOKENS
