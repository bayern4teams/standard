"""P1-S02 contract test T06 (M): `standard.values.stream.context_hash` (plan "Context").

`context_hash(ctx) = sha256(json.dumps(ctx, sort_keys=True, separators=(',',':'),
ensure_ascii=False))`, as the hex digest of the UTF-8 bytes. The expected text of each fixed case is
written out by hand below, so the test does not call json.dumps for the oracle there; the property
cases use the plan's formula spelled out in p1_s02_helpers.
`standard.*` is imported inside the test bodies (03 §2).
"""

from __future__ import annotations

import hashlib
import random
from typing import Any

from hypothesis import example, given
from hypothesis import strategies as st
from p1_s02_helpers import ctx_hash

KEYS = st.sampled_from(["country", "domain", "lei", "ror", "admin1", "city", "full_address"])
CTX = st.dictionaries(KEYS, st.one_of(st.none(), st.text()), max_size=7)


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def test_P1_S02_T06_context_hash_of_fixed_contexts() -> None:
    from standard.values.stream import context_hash

    assert context_hash({}) == sha("{}")
    assert context_hash({"country": None}) == sha('{"country":null}')  # NULL stays JSON null
    assert context_hash({"domain": "x.org", "country": "de"}) == sha(
        '{"country":"de","domain":"x.org"}'  # sorted keys, no spaces
    )
    assert context_hash({"city": "Köln"}) == sha('{"city":"Köln"}')  # not \u escaped
    assert context_hash({"country": ""}) != context_hash({"country": None})


@given(ctx=CTX, seed=st.integers())
@example(ctx={"country": "de", "city": None, "domain": "a.b"}, seed=1)
def test_P1_S02_T06_property_hash_ignores_insertion_order_and_equal_dicts_match(
    ctx: dict[str, Any], seed: int
) -> None:
    from standard.values.stream import context_hash

    items = list(ctx.items())
    random.Random(seed).shuffle(items)
    reordered = dict(items)

    assert reordered == ctx
    assert context_hash(reordered) == context_hash(ctx) == context_hash(dict(ctx))
    assert context_hash(ctx) == ctx_hash(ctx)


@given(a=CTX, b=CTX)
@example(a={"country": ""}, b={"country": None})
def test_P1_S02_T06_property_different_dicts_give_different_hashes(
    a: dict[str, Any], b: dict[str, Any]
) -> None:
    from standard.values.stream import context_hash

    if a != b:
        assert context_hash(a) != context_hash(b)
