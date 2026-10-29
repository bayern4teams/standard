"""P0-S12 contract tests T05-T07: the vocabulary loader `std vocab load --file F` and its owner
approval (10-phase-0.md P0-S12, gate G-VOCAB; 02 §4; 90-owner-actions.md §1).

Each test runs against a fresh migrated stdref (`p0_s07_refdata.fresh_stdref`) and the test's own
`work_db`, where the approvals the test records live. An approval is the owner-only
`std vocab approve --file F --actor-type human`, run under a pseudo-terminal with the typed
confirmation `approve vocab <sha256>` (#221, `p0_s12_refdata.approve_vocab`). Generated YAML files hold random items in the P0-S12
item format. T06 also loads the owner's list `docs/vocab/seniority-function.yaml` (G-VOCAB): until
the owner approves it, T06 fails on its absence (deferral class "Owner gate", 60-cloud-run.md §5).
"""

from __future__ import annotations

import copy
import hashlib
from pathlib import Path
from random import Random

from contract.p0_s07.p0_s07_refdata import fresh_stdref, out
from p0_s12_refdata import (
    APPROVAL_MISSING,
    VOCAB_AUTHORITY,
    VOCAB_FILE,
    approve_or_fail,
    approve_vocab,
    check_items_loaded,
    concepts_of,
    gen_vocab,
    read_vocab,
    vocab_load,
    write_vocab,
)
from support.containers import PgServer, WorkDb
from support.gen import rand_name


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _actor(rng: Random) -> str:
    return f"test-owner-{rng.getrandbits(32):08x}"


# --------------------------------------------------------------------------- T05


def test_P0_S12_T05_vocab_load_without_approval_of_the_same_sha256_fails(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path, rng: Random
) -> None:
    items = gen_vocab(rng, rng.randint(3, 8))
    path = write_vocab(tmp_path / "vocab" / "list.yaml", items)
    (tmp_path / "data").mkdir()

    with fresh_stdref(refdb, work_db, tmp_path / "env", tmp_path / "data") as (env, ref_url):
        # No vocab.approve event at all.
        r = vocab_load(env, path)
        loaded_none = concepts_of(ref_url, VOCAB_AUTHORITY)
        assert r.returncode != 0, f"`std vocab load` without any approval exited 0:\n{out(r)}"
        assert APPROVAL_MISSING in out(r), (
            f"`std vocab load` without any approval did not say {APPROVAL_MISSING!r}:\n"
            f"{out(r)[-2000:]}"
        )
        assert loaded_none == [], f"{len(loaded_none)} std_vocab concepts loaded without approval"

        # An approval of the file, then the file changes: the event is for another SHA-256.
        approve_or_fail(env, work_db, path, _sha256(path), _actor(rng))
        changed = copy.deepcopy(items)
        target = rng.choice(changed)
        target["definition"] = rand_name(rng) + " " + target["definition"]
        write_vocab(path, changed)
        r = vocab_load(env, path)
        loaded_changed = concepts_of(ref_url, VOCAB_AUTHORITY)

    assert r.returncode != 0, (
        f"`std vocab load` of a file changed after its approval exited 0:\n{out(r)[-2000:]}"
    )
    assert APPROVAL_MISSING in out(r), (
        f"`std vocab load` of a file changed after its approval did not say "
        f"{APPROVAL_MISSING!r}:\n{out(r)[-2000:]}"
    )
    assert loaded_changed == [], (
        f"{len(loaded_changed)} std_vocab concepts loaded from a file whose SHA-256 is not approved"
    )


# --------------------------------------------------------------------------- T06


def test_P0_S12_T06_approved_yaml_items_exist_as_concepts_with_their_names(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path, rng: Random
) -> None:
    # A generated list first: approval, load, every item a concept with its names.
    items = gen_vocab(rng, rng.randint(5, 12))
    path = write_vocab(tmp_path / "vocab" / "list.yaml", items)
    assert read_vocab(path) == items
    (tmp_path / "data").mkdir()
    (tmp_path / "data-owner").mkdir()
    with fresh_stdref(refdb, work_db, tmp_path / "env", tmp_path / "data") as (env, ref_url):
        approve_or_fail(env, work_db, path, _sha256(path), _actor(rng))
        r = vocab_load(env, path)
        assert r.returncode == 0, (
            f"`std vocab load` of an approved file exited {r.returncode}:\n{out(r)[-3000:]}"
        )
        check_items_loaded(ref_url, items, "the generated list")

    # Then the owner's list (G-VOCAB): it exists only after handoff 03 and the owner's approval.
    assert VOCAB_FILE.is_file(), (
        f"G-VOCAB: {VOCAB_FILE.relative_to(VOCAB_FILE.parents[2])} missing: the owner runs "
        "handoff 03 and approves the list with `std vocab approve --file "
        "docs/vocab/seniority-function.yaml` (90-owner-actions.md §1)"
    )
    owner_items = read_vocab(VOCAB_FILE)
    with fresh_stdref(refdb, work_db, tmp_path / "env-owner", tmp_path / "data-owner") as (
        env,
        ref_url,
    ):
        approve_or_fail(env, work_db, VOCAB_FILE, _sha256(VOCAB_FILE), _actor(rng))
        r = vocab_load(env, VOCAB_FILE)
        assert r.returncode == 0, (
            f"`std vocab load --file {VOCAB_FILE.name}` exited {r.returncode}:\n{out(r)[-3000:]}"
        )
        check_items_loaded(ref_url, owner_items, VOCAB_FILE.name)


# --------------------------------------------------------------------------- T07


def test_P0_S12_T07_duplicate_item_id_rejected(
    refdb: PgServer, work_db: WorkDb, tmp_path: Path, rng: Random
) -> None:
    items = gen_vocab(rng, rng.randint(3, 8))
    dup = copy.deepcopy(rng.choice(items))
    dup["label_en"] = rand_name(rng)  # another item under an existing id
    dup["definition"] = rand_name(rng)
    with_dup = copy.deepcopy(items)
    with_dup.insert(rng.randint(0, len(with_dup)), dup)
    bad = write_vocab(tmp_path / "vocab" / "duplicate.yaml", with_dup)
    good = write_vocab(tmp_path / "vocab" / "unique.yaml", items)
    (tmp_path / "data").mkdir()

    with fresh_stdref(refdb, work_db, tmp_path / "env", tmp_path / "data") as (env, ref_url):
        # The file with the duplicate id is approved (the plan does not say whether the approval
        # checks the items; its result is not asserted), then loaded: the load exits non-zero
        # naming the id (#224) and takes nothing.
        approve_vocab(env, bad, _actor(rng), _sha256(bad))
        r = vocab_load(env, bad)
        after_bad = concepts_of(ref_url, VOCAB_AUTHORITY)
        assert r.returncode != 0, (
            f"`std vocab load` of a file with the duplicate id {dup['id']} exited 0 (#224):\n"
            f"{out(r)[-2000:]}"
        )
        assert dup["id"] in out(r), (
            f"`std vocab load` of a file with a duplicate id did not name the id {dup['id']!r} "
            f"(#224):\n{out(r)[-2000:]}"
        )
        assert after_bad == [], (
            f"{len(after_bad)} std_vocab concepts loaded from a file with the duplicate id "
            f"{dup['id']} (exit {r.returncode}):\n{out(r)[-2000:]}"
        )

        # The same items without the duplicate load (the rejection is the duplicate's).
        approve_or_fail(env, work_db, good, _sha256(good), _actor(rng))
        r = vocab_load(env, good)
        assert r.returncode == 0, (
            f"`std vocab load` of the same items without the duplicate exited {r.returncode}:\n"
            f"{out(r)[-3000:]}"
        )
        check_items_loaded(ref_url, items, "the list without the duplicate")
