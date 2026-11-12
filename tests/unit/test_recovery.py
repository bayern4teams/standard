"""`standard.match.recovery.parse`: the libpostal call, with the network replaced by httpx's mock
transport (a boundary we do not own, L5). The real service is covered by tests/contract/p1_s07."""

import httpx
import pytest

from standard.match import recovery


def _client(payload: object, seen: list[httpx.Request]) -> httpx.Client:
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=payload)

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_parse_takes_the_first_value_of_each_label_in_order(
    capsys: pytest.CaptureFixture[str],
) -> None:
    payload = [
        {
            "input": "a",
            "components": [
                {"label": "city", "value": "toronto"},
                {"label": "country", "value": "canada"},
                {"label": "city", "value": "other"},
            ],
        },
        {"input": "b", "components": []},
    ]
    seen: list[httpx.Request] = []
    got = recovery.parse(_client(payload, seen), "http://lp", ["a", "b"])
    assert got == [{"city": "toronto", "country": "canada"}, {}]
    assert [str(r.url) for r in seen] == ["http://lp/parse"]
    assert seen[0].read() == b'{"addresses":["a","b"]}'
    assert capsys.readouterr().err.count("POST http://lp/parse") == 1  # one log line per call


def test_parse_rejects_a_result_count_that_differs() -> None:
    with pytest.raises(ValueError, match="1 results for 2 addresses"):
        recovery.parse(_client([{"components": []}], []), "http://lp", ["a", "b"])
