"""Unit tests of standard.cli: the command table, the placeholder exit code and secret redaction."""

from __future__ import annotations

import contextlib
from pathlib import Path

import pytest

from standard.cli import EXIT_NOT_IMPLEMENTED, PLANNED, build_parser, main, redact
from standard.config import Settings


def make_settings(folder: Path) -> Settings:
    (folder / ".env").write_text(
        "STD_ADMIN_URL=postgresql://admin:adminpw@h:1/postgres\n"
        "STD_REF_URL=postgresql://app:refpw@h:1/stdref\n"
        "STD_WORK_URL=postgresql://app:workpw@h:1/stdwork\n"
        "STD_GPU_API_KEY=gpukey\n"
        "SRC_A_KIND=postgres\nSRC_A_HOST=h\nSRC_A_PORT=1\nSRC_A_DATABASE=d\n"
        "SRC_A_USER=u\nSRC_A_PASSWORD=srcpw\n",
        encoding="utf-8",
    )
    (folder / ".env").chmod(0o600)
    with contextlib.chdir(folder):
        return Settings()


def test_redact_removes_every_secret_and_keeps_the_rest(tmp_path: Path) -> None:
    s = make_settings(tmp_path)
    text = "a adminpw b refpw c workpw d gpukey e srcpw f postgresql://app:refpw@h:1/stdref g"

    out = redact(text, s)

    for secret in ("adminpw", "refpw", "workpw", "gpukey", "srcpw", "postgresql://"):
        assert secret not in out
    assert out.startswith("a *** b *** c *** d *** e *** f ")
    assert out.endswith(" g")


def test_every_planned_command_parses() -> None:
    parser = build_parser()
    for group, commands in PLANNED.items():
        for command in commands or (None,):
            argv = [group] + ([command] if command else [])
            assert parser.parse_args(argv).group == group


@pytest.mark.parametrize(
    "argv",
    [
        ["refdata", "fetch", "--source", "esco"],
        ["run", "--db", "x"],
        ["entity", "merge", "--from", "1", "--into", "2"],
        ["db", "migrate"],
    ],
)
def test_unbuilt_commands_exit_2(argv: list[str], capsys: pytest.CaptureFixture[str]) -> None:
    code = main(argv)

    assert code == EXIT_NOT_IMPLEMENTED == 2
    assert "not implemented in this version" in capsys.readouterr().out


def test_unknown_command_is_a_usage_error(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as excinfo:
        main(["nonsense"])

    assert excinfo.value.code == 2
    assert "invalid choice" in capsys.readouterr().err
