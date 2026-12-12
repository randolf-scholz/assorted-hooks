r"""Tests for expression checks."""

import ast
from collections.abc import Generator
from pathlib import Path
from unittest.mock import Mock

import pytest

from assorted_hooks.experimental import check_expressions
from assorted_hooks.experimental.abstract import Error
from assorted_hooks.experimental.check_expressions import check_file, check_kwargs_last


@pytest.mark.parametrize(
    ("source", "misplaced_keywords"),
    [
        ("foo()", ()),
        ("foo(key=0)", ()),
        ("foo(**kwargs)", ()),
        ("foo(key=0, **kwargs)", ()),
        ("foo(**kwargs, key=0)", ("key",)),
        ("foo(*args, key=0, **first, **second)", ()),
        ("foo(**first, **second)", ()),
        ("foo(**first, key=0, **second)", ("key",)),
        ("foo(**first, **second, key=0)", ("key",)),
        ("foo(a=0, **first, b=1, **second, c=2, d=3)", ("b", "c", "d")),
        ("foo(key=bar(**kwargs, value=0), **outer)", ("value",)),
        ("foo({**kwargs, 'key': 0})", ()),
        ("foo(**kwargs); bar(key=0)", ()),
    ],
)
def test_check_kwargs_last(source: str, misplaced_keywords: tuple[str, ...]) -> None:
    filename = "example.py"
    tree = ast.parse(source, filename=filename)

    assert list(check_kwargs_last(tree, filename=filename)) == [
        Error(
            filename, 1, "EX001", f"Keyword argument {name!r} follows a ** unpacking."
        )
        for name in misplaced_keywords
    ]


def test_check_file_reports_misplaced_keyword_lines(tmp_path: Path) -> None:
    filename = tmp_path / "example.py"
    filename.write_text(
        "foo(\n    good=0,\n    **first,\n    late=1,\n    **second,\n    last=2,\n)\n",
        encoding="utf8",
    )

    assert [(error.code, error.lineno) for error in check_file(filename)] == [
        ("EX001", 4),
        ("EX001", 6),
    ]


def test_check_file_dispatches_checks_in_one_walk(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "example.py"
    source.write_text("foo()\n", encoding="utf8")

    def check_call(node: ast.AST, filename: str, /) -> Generator[Error]:
        assert isinstance(node, ast.Call)
        yield Error(filename, node.lineno, "T001", "Found a call.")

    def check_name(node: ast.AST, filename: str, /) -> Generator[Error]:
        assert isinstance(node, ast.Name)
        yield Error(filename, node.lineno, "T002", "Found a name.")

    walk = Mock(wraps=ast.walk)
    monkeypatch.setattr(ast, "walk", walk)
    monkeypatch.setattr(
        check_expressions,
        "_NODE_CHECKS",
        {ast.Call: (check_call,), ast.Name: (check_name,)},
    )

    assert {error.code for error in check_file(source)} == {"T001", "T002"}
    walk.assert_called_once()
