"""The attach algorithm (10-phase-0.md P0-S13, "Attach algorithm"; decisions #112, #124).

A crosswalk file is a bipartite graph over concepts. A pair (a, b) is **1:1** iff a and b each have
exactly one neighbour in that file. A concept attaches to a seed concept through a chain of files
only if every hop is 1:1 in its own file; the path from a 1:1 pair is then unique by construction.

Pure functions on pairs: `refdata/seed.py` reads the pairs from `ref.concept_crosswalk` and writes
the result.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Sequence
from typing import Any


def one_to_one(pairs: Iterable[tuple[Any, Any]]) -> set[tuple[Any, Any]]:
    """The 1:1 pairs of one crosswalk file. A repeated row is the same edge of the graph."""
    edges = set(pairs)
    left = Counter(a for a, _ in edges)
    right = Counter(b for _, b in edges)
    return {(a, b) for a, b in edges if left[a] == 1 and right[b] == 1}


def chain_attach(hops: Sequence[Iterable[tuple[Any, Any]]]) -> dict[Any, Any]:
    """{start: end} for every start concept whose chain is 1:1 at every hop. `hops` are the pair
    sets of the files k1..kn, each oriented along the chain (the earlier concept first)."""
    links = [dict(one_to_one(hop)) for hop in hops]
    attached: dict[Any, Any] = {}
    for start in links[0]:
        node = start
        for link in links:
            if node not in link:
                break
            node = link[node]
        else:
            attached[start] = node
    return attached
