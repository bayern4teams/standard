r"""Red team P2-S09 round 4: verify the F12-F15 fixes of 264908f, then attack the NEW refusals.

The fix chain is TEST 8339463 (T96-T99) + IMPL 264908f; `src/standard/bench/` is byte-identical
from 264908f to the branch tip (`git diff 264908f..HEAD -- src/standard/bench/` empty). Round 3's
probe file `test_rt3_p2s09.py` is re-run unchanged (`raw/rt4_rerun_rt3.log` - its N5/N6/N7/N9
probe lines were written against the PRE-fix emit behavior and must flip to clean refusals in the
emitted text, the file itself asserts nothing about them). This file asserts the POST-fix state
byte by byte and adds the over-refusal attacks the fix commits never pin:

- R4-A (F13/F14/F15 re-check): the exact round-3 repros (surrogate context escape, surrogate
  candidate id, `[]`/NULL/'' candidates on `ambiguous`, `Labeled`/`lablled`) now refuse at load,
  exit 1, no traceback, Fix naming file+line+field+value_id; the 1-candidate ambiguous row
  (N8/O3 owner item) still runs - the fix must NOT re-verdict it.
- R4-B (surrogate over-refusal): legitimate astral-plane text must run - emoji via `json.dumps`
  (raw `\udXXX\udXXX` SURROGATE PAIR escapes and the real characters), a CJK ext-B ideograph,
  astral text in a raw column, astral text inside candidate objects. A fix that flags every
  `\ud` in the raw JSON text dies here; a correct fix decodes pairs into non-surrogate characters.
- R4-C (candidates/status over-refusal): `labeled` with NULL or '' candidates runs (F14 must be
  ambiguous-scoped); every documented status of ground-truth-guide.md §5 (labeled, ambiguous
  with 2 candidates, invalid, skip_unreadable) runs - the vocabulary may not refuse its own
  legal values.
- R4-D (F12 symlink Fix text): the dangling-`benchmark/`-symlink refusal names the symlink and
  its target (not writability), the ground truth really is writable (the old remedy was false),
  and the named remedy works: remove the symlink -> the run creates the folder and exits 0.

Emits `RT4 <id> ...`; asserts only byte-level claims (exit shape, one `error:` line with a Fix,
no traceback, no folder, no event, message substrings). Run:
`pytest -q -p no:randomly -n 0 evidence/P2-S09/redteam/test_rt4_p2s09.py -s`
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

os.environ["TESTCONTAINERS_RYUK_DISABLED"] = "true"
HERE = Path(__file__).resolve()
ROOT = HERE.parents[3]
sys.path[:0] = [
    str(ROOT / "tests"),
    *(str(ROOT / "tests/contract" / s) for s in ("p1_s06", "p2_s06", "p2_s08", "p2_s09", "p2_s10")),
]

import pyarrow as pa
import pyarrow.parquet as pq

from p2_s09_world import LABEL_SCHEMA, BenchWorld, bench_world, label_rows, printed
from p2_s10_world import event_count
from support.cli import run_std
from support.containers import PgServer, WorkDb, refdb, work_db  # noqa: F401


def emit(rt: str, text: str) -> None:
    print(f"RT4 {rt} {text}", flush=True)


def tb(done: Any) -> bool:
    return "Traceback" in printed(done)


def fix(done: Any) -> bool:
    return "Fix" in printed(done)


def tail(done: Any, n: int = 2) -> str:
    lines = printed(done).strip().splitlines()
    return " | ".join(lines[-n:])[:400]


def std_cfg(name: str, *, pool: Any = 50, ks: str = "[1, 5, 10]", extra: str = "") -> str:
    return (f"name: {name}\nentity_types: [organization]\nsplit: calibration\n"
            f"tier1: {{embedders: [], rerankers: [], pool: {pool}}}\ntier2: {{models: []}}\n"
            f"tier3: {{models: [], max_tool_calls: 4}}\nk_values: {ks}\n{extra}")  # fmt: skip


def folders(w: BenchWorld) -> list[Path]:
    d = w.gt / "benchmark"
    return sorted(p for p in d.iterdir()) if d.is_dir() else []


_WORK: dict[int, WorkDb] = {}


def work_db_of(w: BenchWorld) -> WorkDb:
    return _WORK[id(w)]


# ------------------------------------------------------------------------------------------- R4-A


def test_rt4_f13_f14_f15_refusals(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> None:
    with bench_world(refdb, work_db, tmp_path) as w:
        _WORK[id(w)] = work_db
        n = w.name[-8:]
        k = [0]

        def put(rows: list[dict[str, Any]]) -> None:
            pq.write_table(pa.Table.from_pylist(rows, schema=LABEL_SCHEMA),
                           w.gt / "labels" / "organization.parquet")

        def go(tag: str, rows: list[dict[str, Any]], expect: str,
               subs: tuple[str, ...] = ()) -> None:
            k[0] += 1
            before = folders(w)
            ev0 = event_count(work_db_of(w), "benchmark.run")
            w.write_labels("2.0")  # restore the planted labels first
            put(rows)
            cfg = w.env.parent / f"rt4-l{k[0]}.yaml"
            cfg.write_text(std_cfg(f"l{k[0]}-{n}"), encoding="utf-8")
            done = w.bench(cfg)
            now = folders(w)
            new = [f for f in now if f not in before]
            ev = event_count(work_db_of(w), "benchmark.run") - ev0
            emit(tag, f"exit={done.returncode} traceback={tb(done)} fix={fix(done)} "
                      f"folders+{len(new)} events+{ev} :: {tail(done)}")
            if expect == "refuse":
                assert done.returncode != 0 and not tb(done) and fix(done), \
                    f"{tag}: not a clean refusal :: {tail(done, 8)}"
                assert not new, f"{tag}: wrote folders {new}"
                assert ev == 0, f"{tag}: recorded benchmark.run"
                text = printed(done)
                for s in subs:
                    assert s in text, f"{tag}: message lacks {s!r} :: {tail(done, 8)}"
            if expect == "run":
                assert done.returncode == 0, f"{tag}: exit {done.returncode} :: {tail(done, 8)}"
                assert new, f"{tag}: no report folder"

        i0 = w.planted.items[0]
        auth = w.planted.authority
        base_rows = label_rows(w.planted, "2.0")
        edit = lambda **kw: [  # noqa: E731
            {**r, **kw} if r["value_id"] == i0.value_id else r for r in base_rows]
        amb = lambda cands: [  # noqa: E731
            {**r, "status": "ambiguous", "match_type": None, "authority": None,
             "authority_id": None, "authority_version": None, "candidates": cands}
            if r["value_id"] == i0.value_id else r for r in base_rows]

        # F13 repros, byte-identical to round 3 N5 (context escape, candidate id escape).
        go("f13_context", edit(context=json.dumps({"note": "\ud800"})), "refuse",
           ("lone surrogate", "context", "line 1", i0.value_id))
        go("f13_candidate_id", amb(json.dumps([{"authority": auth, "id": "X\ud800"}])),
           "refuse", ("lone surrogate", "candidates", i0.value_id))
        # F14 repros: the three empty shapes on an ambiguous row (round 3 N6 `[]`, plus NULL/'').
        go("f14_candidates_empty_list", amb("[]"), "refuse",
           ("candidates", "ambiguous", i0.value_id, "Fix"))
        go("f14_candidates_null", amb(None), "refuse", ("candidates", "ambiguous"))
        go("f14_candidates_empty_str", amb(""), "refuse", ("candidates", "ambiguous"))
        # N8/O3 carry: ONE candidate stays an owner item - the fix must still RUN it.
        go("owner_one_candidate_runs", amb(json.dumps([{"authority": auth,
                                                       "id": w.planted.items[1].concept}])),
           "run")
        # F15 repros (round 3 N7): both unknown statuses refuse, naming value + vocabulary.
        go("f15_capital_labeled", edit(status="Labeled"), "refuse",
           ("status", "'Labeled'", "labeled, ambiguous, invalid, skip_unreadable"))
        go("f15_typo", edit(status="lablled"), "refuse", ("status", "'lablled'"))


# ------------------------------------------------------------------------------------------- R4-B


def test_rt4_astral_text_not_overrefused(refdb: PgServer, work_db: WorkDb,
                                         tmp_path: Path) -> None:
    """Legitimate astral-plane text (emoji, CJK ext-B) is NOT a lone surrogate and must run."""
    with bench_world(refdb, work_db, tmp_path) as w:
        _WORK[id(w)] = work_db
        n = w.name[-8:]
        k = [0]

        def put(rows: list[dict[str, Any]]) -> None:
            pq.write_table(pa.Table.from_pylist(rows, schema=LABEL_SCHEMA),
                           w.gt / "labels" / "organization.parquet")

        def go(tag: str, rows: list[dict[str, Any]]) -> None:
            k[0] += 1
            before = folders(w)
            w.write_labels("2.0")
            put(rows)
            cfg = w.env.parent / f"rt4-b{k[0]}.yaml"
            cfg.write_text(std_cfg(f"b{k[0]}-{n}"), encoding="utf-8")
            done = w.bench(cfg)
            new = [f for f in folders(w) if f not in before]
            emit(tag, f"exit={done.returncode} traceback={tb(done)} fix={fix(done)} "
                      f"folders+{len(new)} :: {tail(done)}")
            assert done.returncode == 0, f"{tag}: over-refused legit astral text :: {tail(done, 8)}"
            assert new, f"{tag}: no report folder"

        i0 = w.planted.items[0]
        auth = w.planted.authority
        base_rows = label_rows(w.planted, "2.0")
        edit = lambda **kw: [  # noqa: E731
            {**r, **kw} if r["value_id"] == i0.value_id else r for r in base_rows]

        # emoji through the DEFAULT json.dumps: the raw column text holds a surrogate PAIR
        # escape `\ud83d\ude00`; json.loads decodes it back to U+1F600 (legal, must run).
        go("astral_pair_escape", edit(context=json.dumps({"note": "grüße \U0001f600"})))
        # same text with ensure_ascii=False (real astral characters in the raw column), plus a
        # CJK ext-B ideograph (U+20000) and the top pair \udbff\udfff -> U+10FFFF.
        go("astral_literal", edit(context=json.dumps(
            {"note": "\U0001f600\U00020000\U0010ffff"}, ensure_ascii=False)))
        # astral text in the RAW columns the check scans directly (value, notes): plain data.
        go("astral_raw_columns", edit(value="Acme \U0001f600 Corp", notes="𠀀𠀁"))
        # astral text inside candidate objects (extra keys; ids stay mapped, else F5 fires).
        go("astral_candidate_note", [
            {**r, "status": "ambiguous", "match_type": None, "authority": None,
             "authority_id": None, "authority_version": None,
             "candidates": json.dumps(
                 [{"authority": auth, "id": w.planted.items[0].concept, "note": "\U0001f600"},
                  {"authority": auth, "id": w.planted.items[1].concept, "note": "𠀀"}])}
            if r["value_id"] == i0.value_id else r for r in base_rows])
        # the negative control INSIDE the positive set: a LONE surrogate in an otherwise
        # astral-loaded string still refuses (the pair check must not whitelist whole strings).
        cfg = w.env.parent / f"rt4-bctl-{n}.yaml"
        cfg.write_text(std_cfg(f"bctl-{n}"), encoding="utf-8")
        w.write_labels("2.0")
        put(edit(context=json.dumps({"ok": "\U0001f600", "bad": "\ud802"})))
        done = w.bench(cfg)
        emit("astral_lone_control", f"exit={done.returncode} traceback={tb(done)} "
             f"fix={fix(done)} :: {tail(done)}")
        assert done.returncode != 0 and not tb(done) and fix(done), \
            f"lone surrogate amid astral text accepted :: {tail(done, 8)}"


# ------------------------------------------------------------------------------------------- R4-C


def test_rt4_vocabulary_and_candidate_scope(refdb: PgServer, work_db: WorkDb,
                                            tmp_path: Path) -> None:
    """guide §5 vocabulary: all four documented statuses run; F14 is ambiguous-scoped only."""
    with bench_world(refdb, work_db, tmp_path) as w:
        _WORK[id(w)] = work_db
        n = w.name[-8:]
        k = [0]

        def put(rows: list[dict[str, Any]]) -> None:
            pq.write_table(pa.Table.from_pylist(rows, schema=LABEL_SCHEMA),
                           w.gt / "labels" / "organization.parquet")

        def go(tag: str, rows: list[dict[str, Any]]) -> dict[str, Any]:
            k[0] += 1
            before = folders(w)
            w.write_labels("2.0")
            put(rows)
            cfg = w.env.parent / f"rt4-c{k[0]}.yaml"
            cfg.write_text(std_cfg(f"c{k[0]}-{n}", ks="[1]"), encoding="utf-8")
            done = w.bench(cfg)
            new = [f for f in folders(w) if f not in before]
            emit(tag, f"exit={done.returncode} traceback={tb(done)} fix={fix(done)} "
                      f"folders+{len(new)} :: {tail(done)}")
            assert done.returncode == 0, f"{tag}: documented shape refused :: {tail(done, 8)}"
            assert new, f"{tag}: no report folder"
            return new[0]

        i0 = w.planted.items[0]
        auth = w.planted.authority
        base_rows = label_rows(w.planted, "2.0")
        edit = lambda **kw: [  # noqa: E731
            {**r, **kw} if r["value_id"] == i0.value_id else r for r in base_rows]

        # F14 scope: candidates NULL or '' on a `labeled` row is fine (it is data).
        go("labeled_candidates_null", edit(candidates=None))
        go("labeled_candidates_empty", edit(candidates=""))
        # every documented status value runs (the enum's own members must never refuse):
        go("status_labeled", edit(status="labeled"))
        go("status_invalid", edit(status="invalid", authority=None, authority_id=None,
                                  authority_version=None, match_type=None))
        go("status_skip_unreadable", edit(status="skip_unreadable", authority=None,
                                          authority_id=None, authority_version=None,
                                          match_type=None))
        fo = go("status_ambiguous_two", [
            {**r, "status": "ambiguous", "match_type": None, "authority": None,
             "authority_id": None, "authority_version": None,
             "candidates": json.dumps([{"authority": auth,
                                        "id": w.planted.items[0].concept},
                                       {"authority": auth,
                                        "id": w.planted.items[1].concept}])}
            if r["value_id"] == i0.value_id else r for r in base_rows])
        m = json.loads((Path(fo) / "metrics.json").read_text())["organization"]
        emit("status_ambiguous_two.metrics",
             f"items={m['items']} recall={m['systems']['tier1:lexical']['recall_at_k']}")
        # the ambiguous item is IN the denominator (F14's whole point, positive side):
        assert m["items"] == 5, f"ambiguous-with-2 left the denominator: items={m['items']}"


# ------------------------------------------------------------------------------------------- R4-D


def test_rt4_symlink_refusal_text_and_remedy(refdb: PgServer, work_db: WorkDb,
                                             tmp_path: Path) -> None:
    with bench_world(refdb, work_db, tmp_path) as w:
        _WORK[id(w)] = work_db
        n = w.name[-8:]
        bench = w.gt / "benchmark"
        target = tmp_path / "nowhere"
        bench.symlink_to(target)

        cfg = w.env.parent / f"rt4-d-{n}.yaml"
        cfg.write_text(std_cfg(f"d-{n}", ks="[1]"), encoding="utf-8")
        ev0 = event_count(work_db_of(w), "benchmark.run")
        done = w.bench(cfg)
        text = printed(done)
        emit("d_symlink", f"exit={done.returncode} traceback={tb(done)} fix={fix(done)} "
             f":: {tail(done, 4)}")
        assert done.returncode != 0 and not tb(done) and fix(done), \
            f"not a clean refusal :: {tail(done, 8)}"
        assert bench.is_symlink(), "the refusal touched or replaced the symlink"
        assert event_count(work_db_of(w), "benchmark.run") == ev0, "event recorded"
        # wording: names the symlink and its target, not a writability story (F12's wrong Fix).
        assert "symlink" in text, f"message does not name the symlink :: {text[:400]}"
        assert str(target) in text, f"message does not name the link target :: {text[:400]}"
        assert "writab" not in text.lower(), f"old wrong-remedy wording survives :: {text[:400]}"
        # remedy matches reality: the ground truth IS writable, so removing the link suffices.
        assert os.access(w.gt, os.W_OK), "premise broken: ground truth root not writable"
        bench.unlink()
        done2 = w.bench(cfg)
        emit("d_after_unlink", f"exit={done2.returncode} :: {tail(done2)}")
        assert done2.returncode == 0, f"named remedy (remove the symlink) does not work :: " \
            f"{tail(done2, 8)}"
        assert bench.is_dir() and any(
            p.name.endswith(f"d-{n}") for p in bench.iterdir()), "run did not create the folder"
