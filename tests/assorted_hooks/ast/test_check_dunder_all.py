r"""Tests for the __all__ checker."""

import ast
import tempfile
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path

import pytest

from assorted_hooks.ast.check_dunder_all import (
    Options,
    check_file,
    is_superfluous,
    main,
)

OPTIONS = Options(files=[])


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        ("", True),
        ('"docstring"\npass\n', True),
        ("__all__ = []\n", True),
        ('if __name__ == "__main__":\n    main()\n', True),
        ('__all__ = []\nif __name__ == "__main__":\n    main()\n', True),
        ("__all__ = []\n__all__ = []\n", False),
        ("import sys\n", False),
        ("__all__ = []\nvalue = 1\n", False),
    ],
)
def test_is_superfluous(code: str, *, expected: bool) -> None:
    tree = ast.parse(code)
    body = tree.body.copy()
    assert is_superfluous(tree) is expected
    assert tree.body == body


def test_main_resolves_git_root_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    files = [tmp_path / "first.py", tmp_path / "second.py"]
    for file in files:
        file.write_text("value = 1\n", encoding="utf8")
    calls = []

    def get_root(command: list[str], *, text: bool) -> str:
        calls.append(command)
        assert text
        return f"{tmp_path}\n"

    monkeypatch.setattr("assorted_hooks.utils.subprocess.check_output", get_root)
    with pytest.raises(SystemExit) as exc:
        main([str(file) for file in files])
    assert exc.value.code == 1
    assert calls == [["/usr/bin/git", "rev-parse", "--show-toplevel"]]
    assert capsys.readouterr().out.splitlines()[:2] == [
        "first.py:0: No __all__ found.",
        "second.py:0: No __all__ found.",
    ]


@pytest.fixture
def module_file() -> Iterator[Path]:
    r"""Create a module with exports that trigger both new warnings."""
    with tempfile.TemporaryDirectory(dir=Path.cwd()) as tempdir:
        path = Path(tempdir) / "module.py"
        path.write_text(
            '__all__ = ["public", "_private", "not-an-identifier"]\n\nvalue = None\n',
            encoding="utf8",
        )
        yield path


def test_check_file_warns_for_private_exports(
    module_file: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert (
        check_file(module_file, options=replace(OPTIONS, warn_not_identifier=False))
        == 1
    )

    captured = capsys.readouterr()
    assert "__all__ contains private export" in captured.out
    assert "_private" in captured.out


def test_check_file_can_ignore_private_exports(
    module_file: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert (
        check_file(
            module_file,
            options=replace(
                OPTIONS,
                warn_not_identifier=False,
                warn_private_export=False,
            ),
        )
        == 0
    )

    assert capsys.readouterr().out == ""


def test_check_file_warns_for_non_identifiers(
    module_file: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert (
        check_file(module_file, options=replace(OPTIONS, warn_private_export=False))
        == 1
    )

    captured = capsys.readouterr()
    assert "__all__ contains non-identifier" in captured.out
    assert "not-an-identifier" in captured.out


def test_check_file_can_ignore_non_identifiers(
    module_file: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert (
        check_file(
            module_file,
            options=replace(
                OPTIONS,
                warn_not_identifier=False,
                warn_private_export=False,
            ),
        )
        == 0
    )

    assert capsys.readouterr().out == ""


def test_main_can_disable_new_warnings(
    module_file: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    main(
        [
            "--no-warn-not-identifier",
            "--no-warn-private-export",
            str(module_file),
        ],
    )

    assert capsys.readouterr().out == ""
