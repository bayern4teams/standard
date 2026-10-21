"""Property test of standard.config: any set of SRC_<NAME> blocks is discovered, no secret shows."""

from __future__ import annotations

import contextlib
import tempfile
from pathlib import Path

from hypothesis import given, settings
from hypothesis import strategies as st

from standard.config import SOURCE_KINDS, Settings

NAMES = st.from_regex(r"[A-Z0-9_]{1,12}", fullmatch=True)


@settings(max_examples=200, deadline=None, print_blob=True)
@given(
    blocks=st.dictionaries(
        NAMES, st.tuples(st.sampled_from(SOURCE_KINDS), st.integers(1, 65535)), max_size=5
    )
)
def test_every_block_is_found_under_its_lower_case_name(
    blocks: dict[str, tuple[str, int]],
) -> None:
    lines = [
        "STD_ADMIN_URL=postgresql://a:adminpw@h:1/postgres",
        "STD_REF_URL=postgresql://a:refpw@h:1/stdref",
        "STD_WORK_URL=postgresql://a:workpw@h:1/stdwork",
    ]
    for name, (kind, port) in blocks.items():
        lines += [f"SRC_{name}_KIND={kind}", f"SRC_{name}_HOST=h-{name}", f"SRC_{name}_PORT={port}"]
        lines += [f"SRC_{name}_DATABASE=d", f"SRC_{name}_USER=u", f"SRC_{name}_PASSWORD=pw{name}"]
    with tempfile.TemporaryDirectory() as tmp:
        env = Path(tmp) / ".env"
        env.write_text("\n".join(lines) + "\n", encoding="utf-8")
        env.chmod(0o600)
        with contextlib.chdir(tmp):
            found = Settings()

    assert set(found.sources) == {n.lower() for n in blocks}
    for name, (kind, port) in blocks.items():
        src = found.sources[name.lower()]
        assert (src.kind, src.port, src.host) == (kind, port, f"h-{name}")
        assert f"pw{name}" not in repr(found)
