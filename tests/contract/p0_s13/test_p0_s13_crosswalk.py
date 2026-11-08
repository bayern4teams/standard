"""P0-S13 contract test T01 (M): the attach algorithm of `refdata/crosswalk.py` on generated graphs
(10-phase-0.md P0-S13, "Attach algorithm", #112, #124).

Plan text: "Build an undirected bipartite graph per crosswalk `source_code` over concept IDs. A pair
(a, b) is **1:1** iff degree(a) = 1 and degree(b) = 1 **within that crosswalk file**. A chain from a
non-seed concept c to a seed concept s, through crosswalks k1...kn, attaches iff every hop is 1:1 in
its own file **and** the path is unique."

The module offers two pure functions; the test fixes their names and shapes (the plan names the file
only):

- `one_to_one(pairs)`: the set of (a, b) pairs of one crosswalk file that are 1:1;
- `chain_attach(hops)`: `hops` are the pair sets of the files k1...kn, each oriented along the
  chain (the earlier concept first); returns {c: s} for every c whose chain attaches.

The expected values come from the test's own degree counts and walk (L2), not from the code under
test. Hypothesis draws from the run seed (`STD_TEST_SEED`, printed in the pytest header, L6).

`standard.*` is imported inside the test bodies (03 §2).
"""

from __future__ import annotations

from collections import Counter
from typing import Any

from hypothesis import example, given, seed
from hypothesis import strategies as st
from support import gen

# Few nodes per level, so that 1:1, 1:n and n:m pairs all occur often. Levels are told apart by the
# first tuple element, as the concepts of different authorities are different concepts.
EDGES = st.sets(st.tuples(st.integers(0, 5), st.integers(0, 5)), max_size=14)


def _level(edges: set[tuple[int, int]], i: int) -> set[tuple[Any, Any]]:
    return {((i, a), (i + 1, b)) for a, b in edges}


@seed(gen.SEED)
@given(EDGES)
@example(set())
@example({(0, 0), (1, 1), (2, 2), (2, 3)})  # one 1:1 pair next to a 1:2 pair and a lone pair
@example({(0, 0), (0, 1), (1, 1)})  # a path of three nodes: no pair is 1:1
def test_P0_S13_T01_attached_pairs_are_exactly_the_degree_one_pairs(
    raw: set[tuple[int, int]],
) -> None:
    from standard.refdata.crosswalk import one_to_one

    edges = _level(raw, 0)
    left = Counter(a for a, _ in edges)
    right = Counter(b for _, b in edges)
    want = {(a, b) for a, b in edges if left[a] == 1 and right[b] == 1}
    got = one_to_one(edges)
    assert set(got) == want, f"1:1 pairs {sorted(got)}, want {sorted(want)} (seed {gen.SEED})"
    # A crosswalk file never repeats a row (UNIQUE in ref.concept_crosswalk), but the graph is the
    # set of its pairs: a repeated row is the same edge.
    assert set(one_to_one([*edges, *edges])) == want, (
        f"repeated rows changed the result (seed {gen.SEED})"
    )


def _walk(hops: list[set[tuple[Any, Any]]], start: Any) -> Any | None:
    """The test's own walk: from `start`, at each hop the single neighbour whose own degree in the
    same file is also 1; None when a hop is not 1:1."""
    node = start
    for edges in hops:
        out = [b for a, b in edges if a == node]
        if len(out) != 1:
            return None
        back = [a for a, b in edges if b == out[0]]
        if len(back) != 1:
            return None
        node = out[0]
    return node


@seed(gen.SEED)
@given(st.lists(EDGES, min_size=3, max_size=3))
@example([set(), set(), set()])
@example([{(0, 0)}, {(0, 0)}, {(0, 0)}])  # one chain, 1:1 at every hop
@example([{(0, 0)}, {(0, 0), (0, 1)}, {(0, 0)}])  # the middle hop is 1:2: not attached
@example([{(0, 0)}, {(0, 0), (1, 0)}, {(0, 0)}])  # the middle hop is 2:1: not attached
def test_P0_S13_T01_a_three_hop_chain_attaches_iff_every_hop_is_one_to_one(
    raw: list[set[tuple[int, int]]],
) -> None:
    from standard.refdata.crosswalk import chain_attach

    hops = [_level(e, i) for i, e in enumerate(raw)]
    want = {}
    for a in sorted({a for a, _ in hops[0]}):
        end = _walk(hops, a)
        if end is not None:
            want[a] = end
    got = chain_attach(hops)
    assert dict(got) == want, f"attached {dict(got)}, want {want} (seed {gen.SEED})"
