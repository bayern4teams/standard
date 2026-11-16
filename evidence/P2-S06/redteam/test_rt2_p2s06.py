"""Red-team probes of P2-S06 tier 3, round 2 (the fix 1231e8a). Not a contract test. Reuses the
round-1 harness (`test_rt_p2s06.py`). Run by path on the server:
`pytest -q -p no:randomly -n 0 -s evidence/P2-S06/redteam/test_rt2_p2s06.py -k <group>`. Each scenario
has three values; the hostile reply is given for job 1 only (jobs 0 and 2 behave), then a healed
rerun. Every probe prints `RT 2.<variant>...` lines; the verdict is read from those lines.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from test_rt_p2s06 import (  # noqa: F401
    Ctx,
    PgServer,
    Run,
    WorkDb,
    emit,
    final,
    msg,
    refdb,
    short,
    tc,
    work_db,
)

DEEP = 100_000


def ans(evidence: str = "[]", reason: str = '"r"', entity: str = "null", mt: str = '"none"') -> str:
    """A final answer as raw JSON text (so the probe can write constants JSON cannot hold)."""
    return f'{{"entity_id": {entity}, "match_type": {mt}, "evidence": {evidence}, "reason": {reason}}}'


def nest(n: int, inner: str = "1") -> str:
    return "[" * n + inner + "]" * n


def call(name: Any, arguments: Any, call_id: Any = "a") -> dict[str, Any]:
    return {"id": call_id, "type": "function", "function": {"name": name, "arguments": arguments}}


# name -> (phase, reply(c) for job 1). phase "tool" = first round, "final" = the last request.
VARIANTS: dict[str, tuple[str, Any]] = {
    # --- U+FFFD collisions, NUL in keys and nested values
    "fffd_reason": ("final", lambda c: msg(ans(reason='"a\\ufffdb"'))),
    "nul_reason": ("final", lambda c: msg(ans(reason='"a\\u0000b"'))),
    "nul_key_evidence": ("final", lambda c: msg(ans(evidence='[{"q\\u0000": 1, "q\\ufffd": 2}]'))),
    "nul_nested_evidence": ("final", lambda c: msg(ans(evidence='[{"a": [{"b": ["x\\u0000y"]}]}]'))),
    "nul_nested_args": ("tool", lambda c: msg(None, [tc("search_reference",
        '{"text": ["a\\u0000"], "entity_type": {"k\\u0000": "v\\u0000"}}')])),
    "nul_key_args": ("tool", lambda c: msg(None, [tc("get_entity",
        '{"entity_id": %d, "a\\u0000": 1, "a\\ufffd": 2}' % c.cands[0])])),
    "nul_tool_name": ("tool", lambda c: msg(None, [tc("get\u0000entity", {"entity_id": c.cands[0]})])),
    "nul_in_invalid_raw": ("final", lambda c: msg("not json \u0000 here")),
    # --- surrogates
    "surrogate_reason": ("final", lambda c: msg(ans(reason='"x\\ud800y"'))),
    "surrogate_evidence_key": ("final", lambda c: msg(ans(evidence='[{"\\udc00": 1}]'))),
    "surrogate_args": ("tool", lambda c: msg(None, [tc("search_reference",
        '{"text": "\\ud800", "entity_type": "organization"}')])),
    "surrogate_tool_name": ("tool", lambda c: msg(None, [tc("\ud800", {})])),
    "surrogate_invalid_raw": ("final", lambda c: msg("\ud800 not json")),
    "surrogate_arg_get_entity": ("tool", lambda c: msg(None, [tc("get_entity", '{"entity_id": "\\ud83d"}')])),
    # --- numbers
    "inf_1e999_evidence": ("final", lambda c: msg(ans(evidence="[1e999]"))),
    "neg_inf_1e999_evidence": ("final", lambda c: msg(ans(evidence="[-1e999]"))),
    "inf_const_evidence": ("final", lambda c: msg(ans(evidence="[Infinity]"))),
    "neg_inf_const_evidence": ("final", lambda c: msg(ans(evidence="[-Infinity]"))),
    "nan_const_args": ("tool", lambda c: msg(None, [tc("get_entity", '{"entity_id": NaN}')])),
    "inf_1e999_args": ("tool", lambda c: msg(None, [tc("get_entity", '{"entity_id": 1e999}')])),
    "inf_1e999_args_other_key": ("tool", lambda c: msg(None, [tc("get_entity",
        '{"entity_id": %d, "x": 1e999}' % c.cands[0])])),
    "inf_const_entity": ("final", lambda c: msg(ans(entity="Infinity", mt='"exact"'))),
    "inf_1e999_entity": ("final", lambda c: msg(ans(entity="1e999", mt='"exact"'))),
    "bigint_4400_digits": ("final", lambda c: msg(ans(evidence="[" + "9" * 4400 + "]"))),
    "bigint_4000_digits": ("final", lambda c: msg(ans(evidence="[" + "9" * 4000 + "]"))),
    "tiny_float_evidence": ("final", lambda c: msg(ans(evidence="[1e-999, -0.0]"))),
    # --- duplicate keys
    "dup_keys_answer": ("final", lambda c: msg(
        '{"entity_id": 424242, "entity_id": null, "match_type": "exact", "match_type": "none", '
        '"evidence": [], "evidence": ["b"], "reason": "r"}')),
    "dup_keys_args": ("tool", lambda c: msg(None, [tc("get_entity",
        '{"entity_id": 424242, "entity_id": %d}' % c.cands[0])])),
    # --- deep nesting
    "deep_evidence_100k": ("final", lambda c: msg(ans(evidence=nest(DEEP)))),
    "deep_evidence_900": ("final", lambda c: msg(ans(evidence=nest(900)))),
    "deep_evidence_5000": ("final", lambda c: msg(ans(evidence=nest(5000)))),
    "deep_content_100k": ("final", lambda c: msg("[" * DEEP)),
    "deep_args_100k": ("tool", lambda c: msg(None, [tc("get_entity", '{"entity_id": %s}' % ("[" * DEEP))])),
    "deep_args_900": ("tool", lambda c: msg(None, [tc("get_entity", '{"entity_id": %d, "x": %s}' % (c.cands[0], nest(900)))])),
    "deep_args_500": ("tool", lambda c: msg(None, [tc("get_entity", '{"entity_id": %d, "x": %s}' % (c.cands[0], nest(500)))])),
    "deep_args_5000": ("tool", lambda c: msg(None, [tc("get_entity", '{"entity_id": %d, "x": %s}' % (c.cands[0], nest(5000)))])),
    # --- shapes of tool_calls (mixed valid and malformed)
    "mixed_valid_then_bad": ("tool", lambda c: msg(None, [
        tc("get_entity", {"entity_id": c.cands[0]}, "ok1"), {"id": "bad", "type": "function"}])),
    "mixed_bad_then_valid": ("tool", lambda c: msg(None, [
        {"id": "bad", "type": "function"}, tc("get_entity", {"entity_id": c.cands[0]}, "ok1")])),
    "mixed_args_dict_last": ("tool", lambda c: msg(None, [
        tc("get_entity", {"entity_id": c.cands[0]}, "ok1"), call("get_entity", {"entity_id": 1}, "x")])),
    "function_is_list": ("tool", lambda c: msg(None, [{"id": "x", "function": []}])),
    "function_is_string": ("tool", lambda c: msg(None, [{"id": "x", "function": "get_entity"}])),
    "call_is_null": ("tool", lambda c: msg(None, [None])),
    "call_is_string": ("tool", lambda c: msg(None, ["get_entity"])),
    "id_null": ("tool", lambda c: msg(None, [call("get_entity", "{}", None)])),
    "id_int": ("tool", lambda c: msg(None, [call("get_entity", "{}", 5)])),
    "name_null": ("tool", lambda c: msg(None, [call(None, "{}")])),
    "name_dict": ("tool", lambda c: msg(None, [call({"x": 1}, "{}")])),
    "args_int_zero": ("tool", lambda c: msg(None, [call("get_entity", 0)])),
    "args_empty_dict": ("tool", lambda c: msg(None, [call("get_entity", {})])),
    "args_list_nonempty": ("tool", lambda c: msg(None, [call("get_entity", [1])])),
    "tool_calls_dict": ("tool", lambda c: msg(None, {"a": 1})),  # type: ignore[arg-type]
    "tool_calls_int": ("tool", lambda c: msg(None, 5)),  # type: ignore[arg-type]
    # --- arguments valid JSON but not an object
    "args_json_list": ("tool", lambda c: msg(None, [tc("get_entity", "[1]")])),
    "args_json_int": ("tool", lambda c: msg(None, [tc("get_entity", "1")])),
    "args_json_str": ("tool", lambda c: msg(None, [tc("get_entity", '"x\\u0000"')])),
    "args_json_null": ("tool", lambda c: msg(None, [tc("get_entity", "null")])),
    "args_json_true": ("tool", lambda c: msg(None, [tc("get_entity", "true")])),
    "args_empty_string": ("tool", lambda c: msg(None, [tc("get_entity", "")])),
}


def script(variant: str, healed: dict[str, bool]) -> Any:
    phase, reply = VARIANTS[variant]

    def run(c: Ctx) -> tuple[int, Any]:
        bad = c.job == 1 and not healed["on"]
        if bad and phase == "final" and c.last:
            return reply(c)  # type: ignore[no-any-return]
        if bad and phase == "tool" and c.rounds == 0 and not c.last:
            return reply(c)  # type: ignore[no-any-return]
        return msg(final(c.cands[0])) if c.last else msg("ok")

    return run


def one(refdb: PgServer, work_db: WorkDb, tmp: Path, variant: str) -> None:
    healed = {"on": False}
    try:
        with Run(refdb, work_db, tmp / variant, script(variant, healed), n=3) as r:
            done = r.go()
            sugg = r.suggestions()
            emit(f"2.{variant}.run1", f"rc={done.returncode} values={[s[0] for s in sugg]} types={[s[2] for s in sugg]} "
                 f"requests={len(r.seen)} out={short(r.out[-230:])}")
            emit(f"2.{variant}.runs", short([(x[1], x[3], short(x[4], 110)) for x in r.runs()], 420))
            for s in sugg:
                ev = dict(s[3])
                tr = ev.pop("transcript", None)
                emit(f"2.{variant}.sugg", short((s[0], s[1], s[2], tr, ev), 330))
            healed["on"] = True
            again = r.go()
            emit(f"2.{variant}.run2", f"rc={again.returncode} sugg={len(r.suggestions())} "
                 f"runs={[x[1] for x in r.runs()]} out={short(r.out[-140:])}")
    except Exception as exc:  # the probe itself must not stop the other variants
        emit(f"2.{variant}.PROBE_ERROR", f"{type(exc).__name__}: {short(exc, 200)}")


GROUPS = {
    "collide": [v for v in VARIANTS if v.startswith(("fffd", "nul_"))],
    "surrogate": [v for v in VARIANTS if v.startswith("surrogate")],
    "numbers": [v for v in VARIANTS if v.startswith(("inf", "nan", "bigint", "tiny", "neg_inf"))],
    "dup": [v for v in VARIANTS if v.startswith("dup")],
    "deep": [v for v in VARIANTS if v.startswith("deep")],
    "shapes": [v for v in VARIANTS if v.startswith(("mixed", "function_", "call_", "id_", "name_", "tool_calls", "args_"))],
}


def make_group(name: str, variants: list[str]) -> Any:
    def t(refdb: PgServer, work_db: WorkDb, tmp_path: Path) -> None:
        for v in variants:
            one(refdb, work_db, tmp_path, v)

    t.__name__ = "test_rt2_group_" + name
    return t


for _name, _vars in GROUPS.items():
    globals()["test_rt2_group_" + _name] = make_group(_name, _vars)
