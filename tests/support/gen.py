"""Seeded random generators (03-test-strategy.md §1.3, 10-phase-0.md P0-S01).

The run seed comes from STD_TEST_SEED (verify.sh sets and records it) or is drawn once per process.
tests/conftest.py prints it in the pytest header, so a failure can be reproduced with
`STD_TEST_SEED=<seed>`. `rng(key)` gives a generator per key (the conftest `rng` fixture uses the
test node ID), so results do not depend on test order or on pytest-xdist worker placement.

Secrets are different: `secret()` draws from the OS (`secrets`), never from the seed, and
registers the value so verify.sh can scan the logs for it (02 §3.2).
"""

from __future__ import annotations

import os
import random
import secrets as _secrets
import string

from support.evidence import register_secret

SEED: int = int(os.environ.get("STD_TEST_SEED") or random.SystemRandom().randrange(2**32))

_default = random.Random(SEED)


def rng(key: str = "") -> random.Random:
    """A generator seeded with the run seed and `key`."""
    return random.Random(f"{SEED}:{key}")


def secret(length: int = 24) -> str:
    """A random alphanumeric secret from the OS; registered for the log scan."""
    alphabet = string.ascii_letters + string.digits
    value = "".join(_secrets.choice(alphabet) for _ in range(length))
    register_secret(value)
    return value


# Mixed scripts for names: Latin with diacritics, Greek, Cyrillic, Arabic, Hebrew, Devanagari,
# CJK, Hangul, Thai.
_SCRIPTS = [
    "abcdefghijklmnopqrstuvwxyzäöüßéèêçñøåœ",
    "αβγδεζηθικλμνξοπρστυφχψω",
    "абвгдеёжзийклмнопрстуфхцчшщыэюя",
    "ابتثجحخدذرزسشصضطظعغفقكلمنهوي",
    "אבגדהוזחטיכלמנסעפצקרשת",
    "कखगघचछजझटठडढतथदधनपफबभमयरलवशसह",
    "的一是不了人我在有他这中大来上国个到说们",
    "가나다라마바사아자차카타파하",
    "กขคงจฉชซญดตถทนบปผพฟภมยรลวศสหอ",
]


def rand_name(r: random.Random | None = None) -> str:
    """A Unicode name of 1 to 4 words, each word from a randomly chosen script."""
    r = r or _default
    words = []
    for _ in range(r.randint(1, 4)):
        alphabet = r.choice(_SCRIPTS)
        word = "".join(r.choice(alphabet) for _ in range(r.randint(2, 10)))
        words.append(word.capitalize() if r.random() < 0.5 else word)
    return " ".join(words)


def _exact_bytes(r: random.Random, n: int) -> str:
    """A string of exactly n UTF-8 bytes, mixing 1-, 2- and 3-byte characters."""
    out: list[str] = []
    size = 0
    while size < n:
        room = n - size
        choices = [c for c, b in (("a", 1), ("é", 2), ("ж", 2), ("中", 3)) if b <= room]
        c = r.choice(choices)
        out.append(c)
        size += len(c.encode("utf-8"))
    return "".join(out)


_FIXED_IDENTIFIERS = [
    'x"; DROP TABLE t; --',
    "a`b",
    "$$",
    "it's",
    'say "hi"',
    "with space",
    "semi;colon",
    "dash--dash",
    "Ünïcödé_名前",
    "раѕѕword",  # Cyrillic homoglyphs of Latin letters
    "MixedCase",
    "back\\slash",
]


def hostile_identifier(r: random.Random | None = None, kind: str | None = None) -> str:
    """An identifier that breaks naive quoting.

    Kinds: "quote" ("), "single" ('), "backtick", "space", "semicolon", "comment" (--), "unicode",
    "len63" (63 UTF-8 bytes, the PostgreSQL limit), "len64" (64 bytes, one over it), "fixed"
    (one of a fixed list including `x"; DROP TABLE t; --`, `` a`b `` and `$$`).
    """
    r = r or _default
    kinds = [
        "quote",
        "single",
        "backtick",
        "space",
        "semicolon",
        "comment",
        "unicode",
        "len63",
        "len64",
        "fixed",
    ]
    kind = kind or r.choice(kinds)
    stem = "".join(r.choice(string.ascii_lowercase) for _ in range(r.randint(1, 8)))
    if kind == "quote":
        return f'{stem}"{stem}'
    if kind == "single":
        return f"{stem}'{stem}"
    if kind == "backtick":
        return f"{stem}`{stem}"
    if kind == "space":
        return f"{stem} {stem}"
    if kind == "semicolon":
        return f"{stem}; DROP TABLE {stem}"
    if kind == "comment":
        return f"{stem} -- {stem}"
    if kind == "unicode":
        return rand_name(r).replace(" ", "_")
    if kind == "len63":
        return _exact_bytes(r, 63)
    if kind == "len64":
        return _exact_bytes(r, 64)
    if kind == "fixed":
        return r.choice(_FIXED_IDENTIFIERS)
    raise ValueError(f"unknown kind {kind!r}; use one of {', '.join(kinds)}")


_SQL_FRAGMENTS = [
    "' OR 1=1 --",
    "'; DROP TABLE x; --",
    '" OR ""="',
    "1); DELETE FROM t; --",
    "$$ LANGUAGE plpgsql $$",
    "/* comment */",
    "%s",
    "{name:String}",
]
_CONTROL = [chr(c) for c in range(1, 32)] + ["\x7f"]  # NUL-free control characters
_RTL = ["\u200f", "\u202e", "\u2067", "\u061c"]  # RLM, RLO, RLI, ALM (escaped in the source)


def hostile_value(r: random.Random | None = None, kind: str | None = None) -> str:
    """A cell value that breaks naive handling. Never contains NUL.

    Kinds: "quotes", "control", "script" (`<script>`), "sql", "long" (10 kB), "rtl" (RTL marks),
    "mixed" (all of them in one value).
    """
    r = r or _default
    kinds = ["quotes", "control", "script", "sql", "long", "rtl", "mixed"]
    kind = kind or r.choice(kinds)
    word = rand_name(r)
    if kind == "quotes":
        return f"{word} 'single' \"double\" `back`"
    if kind == "control":
        return word + "".join(r.choice(_CONTROL) for _ in range(r.randint(1, 5))) + word
    if kind == "script":
        return f"<script>alert({r.randint(0, 9999)})</script>{word}"
    if kind == "sql":
        return word + r.choice(_SQL_FRAGMENTS)
    if kind == "long":
        base = (word + " ") * (10240 // max(1, len(word) + 1) + 1)
        return base[:10240]
    if kind == "rtl":
        return r.choice(_RTL) + word + r.choice(_RTL)
    if kind == "mixed":
        return "".join(hostile_value(r, k) for k in kinds[:-1] if k != "long")[:2000]
    raise ValueError(f"unknown kind {kind!r}; use one of {', '.join(kinds)}")
