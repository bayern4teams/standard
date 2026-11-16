"""Red-team probes of P2-S03 (round 2): the new `org_key` only. Pure function, no database.
Run by path: `pytest -q -p no:randomly -n 0 evidence/P2-S03/redteam/test_rt_p2s03_r2.py -s`.
Every probe prints `RT2 <id> ...` lines; the verdict is read from those lines.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

from standard.match.tier1 import org_key

G3 = ["GmbH & Co. KG", "KG", "Co.", "GmbH"]


def emit(rt: str, text: str) -> None:
    print(f"RT2 {rt} {text}", flush=True)


def case(rt: str, value: Any, forms: Any) -> Any:
    try:
        r = org_key(value, forms)
        emit(rt, f"{value!r} forms={forms!r} -> {r!r}")
        return r
    except Exception as exc:
        emit(rt, f"{value!r} forms={forms!r} -> EXC {type(exc).__name__}: {str(exc)[:120]!r}")
        return None


def timed(rt: str, fn: Callable[[], Any]) -> None:
    t = time.monotonic()
    try:
        r = fn()
        emit(rt, f"{time.monotonic() - t:.2f}s result len {len(r)} tail {r[-12:]!r}")
    except Exception as exc:
        emit(rt, f"EXC {type(exc).__name__}: {str(exc)[:120]!r} after {time.monotonic() - t:.2f}s")


def test_r2_forms_and_names() -> None:
    # punctuation-only forms
    case("a1", "Acme AG", ["&", ".", "-", "()", "..."])
    case("a2", "& Acme", ["&"])
    case("a3", "Acme &", ["&", "AG"])
    case("a4", "& AG", ["AG", "&"])
    case("a5", "Acme . AG", ["AG"])
    # form equals the whole name
    case("b1", "GmbH & Co. KG", ["GmbH & Co. KG"])
    case("b2", "Gesellschaft mit", ["Gesellschaft mit"])
    case("b3", "AG", ["AG"])
    case("b4", "AG AG", ["AG"])
    # overlapping forms
    for forms in (G3, G3[::-1], ["KG"], ["Co."], ["GmbH & Co. KG"], ["Co. KG"], ["GmbH"]):
        case("c1", "Acme GmbH & Co. KG", forms)
    case("c2", "Acme GmbH&Co.KG", G3)
    case("c3", "Acme GmbH & Co.KG", G3)
    case("c4", "Acme GmbH & Co. KG", ["GmbH&Co.KG"])
    # start and end together
    case("d1", "AG Foo AG", ["AG"])
    case("d2", "GmbH Foo AG", ["GmbH", "AG"])
    case("d3", "AG Foo GmbH & Co. KG", ["AG", "GmbH & Co. KG"])
    case("d4", "GmbH & Co. KG Foo AG", ["AG", "GmbH & Co. KG"])
    case("d5", "KG Foo", ["KG"])
    # repeated forms
    case("e1", "Acme KG KG", ["KG"])
    case("e2", "Acme AG AG AG", ["AG"])
    case("e3", "KG KG", ["KG"])
    # forms inside words
    case("f1", "Acme Kgaa", ["KG", "KGaA"])
    case("f2", "KGaA Acme", ["KG"])
    case("f3", "Acme AGFA", ["AG"])
    case("f4", "Acme KG-aA", ["KG"])
    # unicode
    case("g1", "ACME ANONİM ŞİRKETİ", ["Anonim Şirketi"])
    case("g2", "ACME ANONIM SIRKETI", ["Anonim Şirketi"])
    case("g3", "Yıldız Inşaat A.Ş.", ["A.Ş.", "AŞ"])
    case("g4", "Yildiz Insaat AS", ["A.Ş."])
    case("g5", "Acme Şirketi", ["Şirketi"])
    case("g6", "Acme Ａｋｔｉｅｎｇｅｓｅｌｌｓｃｈａｆｔ", ["Aktiengesellschaft"])
    case("g7", "कंपनी भारत लिमिटेड", ["लिमिटेड"])
    case("g8", "कंपनी भारत लिमिटेड", ["लमटड"])
    case("g9", "Foo ẋa", ["xa"])
    case("g10", "Foo ẋa", ["xa"])
    case("g11", "Foo AG​", ["AG"])
    case("g12", "Foo ​ AG", ["AG"])
    case("g13", "Foo ÁG", ["AG"])
    # blank
    case("h1", "", ["AG"])
    case("h2", "   ", ["AG"])
    case("h3", "​", ["AG"])
    case("h4", "&&&&", ["AG"])
    case("h5", "Foo AG", [])
    case("h6", "Foo AG", [""])
    case("h7", "Foo AG", ["", " ", "AG", "AG", "ag", "A.G."])
    case("h8", "Foo AG", [None, "AG"])
    case("h9", "Foo AG", "AG")
    case("h10", "Foo AG", iter(["AG"]))
    case("h11", "Foo AG", {"AG"})
    # metacharacters
    for meta in (".*", "(", "[a-z]+", "\\", "^", "$", "a|b", "(?i)ag", "{1,}", "+", "?", "\\w+"):
        case("i1", f"Foo {meta}", [meta])
    case("i2", "Foo ag", [".*"])
    case("i3", "Foo ag", ["a.", "(a)g", "[a]g"])
    case("i4", "Foo (AG)", ["AG"])
    case("i5", "Foo A+G", ["A+G"])
    case("i6", "Foo C++", ["C++"])
    case("i7", "Foo C", ["C++"])
    case("i8", "Foo _", ["_"])


def test_r2_idempotence_determinism() -> None:
    names = [
        "Acme GmbH & Co. KG", "Acme KG KG", "AG Foo AG", "KG Foo", "AG", "& AG", "Foo, AG",
        "Foo (AG)", "Acme AG AG AG", "GmbH & Co. KG Foo AG", "ACME ANONİM ŞİRKETİ", "Foo & AG",
    ]
    forms = ["AG", "KG", "Co.", "GmbH", "GmbH & Co. KG", "Anonim Şirketi", "&"]
    bad = []
    for n in names:
        once = org_key(n, forms)
        twice = org_key(once, forms)
        three = [org_key(n, list(reversed(forms))) for _ in range(3)]
        emit("j1", f"{n!r}: once={once!r} twice={twice!r} idempotent={once == twice} "
             f"stable_under_order={all(t == once for t in three)}")
        if once != twice:
            bad.append(n)
    emit("j2", f"not idempotent: {bad}")


def test_r2_performance() -> None:
    many = " ".join(["abc"] * 100_000) + " AG"
    timed("k1", lambda: org_key(many, ["AG", "Gesellschaft mit beschraenkter Haftung"]))
    timed("k2", lambda: org_key("a" * 100_000 + " AG", ["AG"]))
    timed("k3", lambda: org_key("& " * 100_000, ["AG"]))
    timed("k4", lambda: org_key("AG " * 100_000, ["AG"]))
    timed("k5", lambda: org_key(" ".join(["abc"] * 100_000), ["AG"]))
    forms5k = [f"form{i} gesellschaft{i % 7} mbh" for i in range(5000)] + ["AG"]
    timed("k6", lambda: org_key("Acme AG", forms5k))
    timed("k7", lambda: org_key("Acme form4999 gesellschaft5 mbh", forms5k))
    timed("k8", lambda: org_key(many, forms5k))
    # forms of many tokens vs a long name: cost is (longest form) x (name length)
    for flen in (100, 1_000, 5_000):
        big = " ".join(f"w{i}" for i in range(flen))
        timed(f"k9-{flen}", lambda big=big: org_key(many, [big, "AG"]))
    timed("k10", lambda: org_key("x" * 100_000, ["x" * 100_000]))
    timed("k11", lambda: org_key("Acme " + "́" * 100_000 + " AG", ["AG"]))
