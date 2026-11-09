"""P1-S03 contract tests T01, T02 and the plan's other detection rules (20-phase-1.md P1-S03):
reference match rate, suggested type and format, "no type found", the model vote off.

T01 and T02 draw real ESCO skill names from stdref (`refdb_loaded`, skill entities seeded) and
compare the stored match rate with the test's own SQL over `ref.entity_name` (L2).
"""

from __future__ import annotations

import json
import random
from pathlib import Path

import pytest
from p1_s03_world import (
    PG_NAME,
    binding,
    entity_types,
    esco_skill_names,
    events,
    loaded_work_db,
    make_env,
    noise,
    own_match_rate,
    pg_insert,
    pg_run,
    pg_source,
    suggest_ok,
)
from support.containers import PgServer, WorkDb
from support.evidence import save_json

RATE_TOLERANCE = 0.02  # T01: "within +-0.02 of the test's own computation"


def test_P1_S03_T01_skills_column_is_suggested_as_skill(
    refdb_loaded: PgServer,
    src_pg: PgServer,
    tmp_path_factory: pytest.TempPathFactory,
    rng: random.Random,
) -> None:
    folder = tmp_path_factory.mktemp("p1s03-t01")
    names = esco_skill_names(refdb_loaded, folder, str(rng.getrandbits(32)), 900)
    values = names + noise(rng, 100)  # 1,000 values: 900 ESCO names and 10% noise
    rng.shuffle(values)
    expected = own_match_rate(refdb_loaded, "skill", values)
    assert 0.85 < expected <= 1.0, f"the test's own match rate {expected} is not about 0.9"
    with loaded_work_db(refdb_loaded, folder) as work, pg_source(src_pg) as db:
        pg_run(db, ["CREATE TABLE public.candidates (id int PRIMARY KEY, skills text)"])
        pg_insert(db, "public.candidates", ["id", "skills"], list(enumerate(values, 1)))
        env = make_env(folder, refdb_loaded, work, src_pg=db)
        suggest_ok(env, PG_NAME)
        row = binding(work, "candidates", "skills")
        suggest_events = events(work, "binding.suggest")
    rates = row["detection"]["match_rates"]
    save_json("t01_match_rate", {"expected": expected, "stored": rates.get("skill"), "n": 1000})
    assert row["entity_type"] == "skill", f"suggested type {row['entity_type']!r}, rates {rates}"
    assert row["value_format"] == "atomic", row["value_format"]
    assert row["status"] == "suggested", row["status"]
    assert abs(rates["skill"] - expected) <= RATE_TOLERANCE, (
        f"stored match rate {rates['skill']} differs from the test's own {expected} by more than "
        f"{RATE_TOLERANCE}"
    )
    assert set(rates) == set(entity_types(refdb_loaded)), "one match rate per entity type"
    assert max(rates, key=lambda t: rates[t]) == "skill", rates
    # Signals: the name heuristic fires for "skills", the model vote is off without STD_LLM_URL.
    assert row["detection"]["name_heuristic"]["skill"] == 1, row["detection"]
    assert row["detection"]["model_vote"] == "not configured", row["detection"]["model_vote"]
    # "Every suggestion records a binding.suggest event with actor system."
    assert [e["actor_type"] for e in suggest_events] == ["system"], suggest_events
    assert suggest_events[0]["event_id"] == row["event_id"]


def test_P1_S03_T02_json_array_of_skill_names_is_suggested_as_json_array(
    refdb_loaded: PgServer,
    src_pg: PgServer,
    tmp_path_factory: pytest.TempPathFactory,
    rng: random.Random,
) -> None:
    folder = tmp_path_factory.mktemp("p1s03-t02")
    names = esco_skill_names(refdb_loaded, folder, str(rng.getrandbits(32)), 1800)
    junk = noise(rng, 200)
    elements = names + junk  # 2,000 elements, 10% noise, every element once
    rng.shuffle(elements)
    cells = [json.dumps(elements[i : i + 2]) for i in range(0, len(elements), 2)]  # 1,000 cells
    expected = own_match_rate(refdb_loaded, "skill", elements)
    with loaded_work_db(refdb_loaded, folder) as work, pg_source(src_pg) as db:
        pg_run(db, ["CREATE TABLE public.profiles (id int PRIMARY KEY, skill_list text)"])
        pg_insert(db, "public.profiles", ["id", "skill_list"], list(enumerate(cells, 1)))
        env = make_env(folder, refdb_loaded, work, src_pg=db)
        suggest_ok(env, PG_NAME)
        row = binding(work, "profiles", "skill_list")
    rates = row["detection"]["match_rates"]
    save_json("t02_match_rate", {"expected": expected, "stored": rates.get("skill"), "cells": 1000})
    assert row["entity_type"] == "skill", f"suggested type {row['entity_type']!r}, rates {rates}"
    assert row["value_format"] == "json_array", row["value_format"]
    assert abs(rates["skill"] - expected) <= RATE_TOLERANCE, (
        f"stored match rate {rates['skill']} (over the array elements) differs from the test's own "
        f"{expected} by more than {RATE_TOLERANCE}"
    )


def test_P1_S03_T01_no_signal_gives_no_type_found(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    """Every match rate is 0 (stdref of `refdb` has no names) and no column or table name matches
    a pattern: the suggestion is `none`, listed as "no type found"."""
    with pg_source(src_pg) as db:
        pg_run(db, ["CREATE TABLE public.zzz (id int PRIMARY KEY, qqq text)"])
        pg_insert(db, "public.zzz", ["id", "qqq"], list(enumerate(noise(rng, 50), 1)))
        env = make_env(tmp_path, refdb, work_db, src_pg=db)
        printed = suggest_ok(env, PG_NAME)
        row = binding(work_db, "zzz", "qqq")
    assert row["entity_type"] is None, f"entity_type {row['entity_type']!r}, not none"
    assert row["detection"]["suggested"] == "none", row["detection"]
    assert set(row["detection"]["match_rates"].values()) == {0}, row["detection"]["match_rates"]
    assert "no type found" in printed, printed[-1500:]
    assert row["status"] == "suggested", row["status"]


def test_P1_S03_T02_native_array_is_native_array_and_delimited_is_never_suggested(
    refdb: PgServer, src_pg: PgServer, work_db: WorkDb, tmp_path: Path, rng: random.Random
) -> None:
    """`native_array` for array columns; a column whose every value is a comma list stays
    `atomic`: `delimited` is never suggested (D9, plan)."""
    words = noise(rng, 60)
    with pg_source(src_pg) as db:
        pg_run(
            db,
            ["CREATE TABLE public.people (id int PRIMARY KEY, skills text[], tags text)"],
        )
        pg_insert(
            db,
            "public.people",
            ["id", "skills", "tags"],
            [(i, words[i : i + 3], ", ".join(words[i : i + 3])) for i in range(1, 50)],
        )
        env = make_env(tmp_path, refdb, work_db, src_pg=db)
        suggest_ok(env, PG_NAME)
        array_row = binding(work_db, "people", "skills")
        delimited_row = binding(work_db, "people", "tags")
    assert array_row["value_format"] == "native_array", array_row["value_format"]
    assert delimited_row["value_format"] == "atomic", (
        f"a comma list was suggested as {delimited_row['value_format']!r}; delimited is never "
        "suggested"
    )
