r"""Tests for function signature checks."""

import ast
from pathlib import Path

import pytest

from assorted_hooks.ast.ast_utils import yield_functions
from assorted_hooks.ast.check_signatures import (
    check_file,
    fix_dunder_positional_only,
    main,
)

text: str = r'''
class Foo:
    def __eq__(self, other: object) -> bool:
        r"""Docstring."""

    def __ne__(
        self,
        other: object,
    ) -> bool:
        r"""Docstring."""

    def __le__(self, other: object) -> bool: ...

    def __lt__(
        self,
        other: object,
    ) -> bool: ...

    @overload
    def __add__(
        self,
        other: "Foo",
    ) -> "Foo": ...
    @overload
    def __add__(
        self,
        other: int,
    ) -> "Foo": ...
    def __add__(
        self,
        other: object,
    ) -> "Foo":
        r"""ADDITION."""

    def __eq__(self, other):
        """od.__eq__(y) <==> od==y.  Comparison to another OD is order-sensitive
        while comparison to a regular mapping is order-insensitive.

        """
        if isinstance(other, OrderedDict):
            return dict.__eq__(self, other) and all(map(_eq, self, other))
        return dict.__eq__(self, other)

    def __rmod__(self, template):
        return self.__class__(str(template) % self)

    def __floordiv__(self, other, context=None):
        r"""self // other"""
'''


expected = r'''
class Foo:
    def __eq__(self, other: object, /) -> bool:
        r"""Docstring."""

    def __ne__(
        self, other: object, /,
    ) -> bool:
        r"""Docstring."""

    def __le__(self, other: object, /) -> bool: ...

    def __lt__(
        self, other: object, /,
    ) -> bool: ...

    @overload
    def __add__(
        self, other: 'Foo', /,
    ) -> "Foo": ...
    @overload
    def __add__(
        self, other: int, /,
    ) -> "Foo": ...
    def __add__(
        self, other: object, /,
    ) -> "Foo":
        r"""ADDITION."""

    def __eq__(self, other, /):
        """od.__eq__(y) <==> od==y.  Comparison to another OD is order-sensitive
        while comparison to a regular mapping is order-insensitive.

        """
        if isinstance(other, OrderedDict):
            return dict.__eq__(self, other) and all(map(_eq, self, other))
        return dict.__eq__(self, other)

    def __rmod__(self, template, /):
        return self.__class__(str(template) % self)

    def __floordiv__(self, other, /, context=None):
        r"""self // other"""
'''


def test_fix_dunder_positional_only() -> None:
    lines = text.splitlines(keepends=True)
    tree = ast.parse(text)
    original_tree = ast.dump(tree, include_attributes=True)
    nodes = list(yield_functions(tree))
    patched_lines = fix_dunder_positional_only(lines, nodes)
    expected_lines = expected.splitlines(keepends=True)
    assert patched_lines == expected_lines
    assert lines == text.splitlines(keepends=True)
    assert ast.dump(tree, include_attributes=True) == original_tree


@pytest.mark.parametrize(
    ("source", "violation"),
    [
        ("def fn(value, **options): ...\n", "function 'fn'"),
        ("async def fn(value=0, **kwargs): ...\n", "function 'fn'"),
        ("class Example:\n    def fn(self, **kwargs): ...\n", "method 'fn'"),
        (
            "class Example:\n    @classmethod\n    def fn(cls, **kwargs): ...\n",
            "method 'fn'",
        ),
        ("class Example:\n    def fn(self, /, **kwargs): ...\n", None),
        ("def fn(value, /, *, option, **kwargs): ...\n", None),
        ("def fn(value): ...\n", None),
    ],
)
def test_kwargs_with_positional_or_keyword_arguments(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    source: str,
    violation: str | None,
) -> None:
    path = tmp_path / "example.py"
    path.write_text(source, encoding="utf8")

    count = check_file(path)
    output = capsys.readouterr().out
    if violation is None:
        assert count == 0
        assert not output
    else:
        assert count == 1
        assert (
            f"Mixed **kwargs and positional_or_keyword arguments in {violation}"
            in output
        )


def test_post_init_exclusion_is_scoped(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "example.py"
    path.write_text(
        "class Example:\n    def __post_init__(self, a, b, c, d): ...\n",
        encoding="utf8",
    )

    assert check_file(path) == 1
    output = capsys.readouterr().out
    assert (
        "Too many positional_or_keyword arguments in method '__post_init__'" in output
    )

    assert check_file(path, max_positional_args_exclude=()) == 2
    output = capsys.readouterr().out
    assert "Too many positional arguments in method '__post_init__'" in output


def test_cli_applies_signature_options(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "example.py"
    source = (
        "class Example:\n"
        "    def __post_init__(self, a, b, c, d, /): ...\n"
        "    def __dunder__(self, a, b): ...\n"
        "def first(a, b, c, d, /): ...\n"
        "def second(a, b, c, d, /): ...\n"
        "def regular(a, b, c): ...\n"
    )
    path.write_text(source, encoding="utf8")

    with pytest.raises(SystemExit) as exc:
        main([
            "--max-args=2",
            "--max-positional-args=3",
            "--max-positional-args-exclude=first",
            "--max-positional-args-exclude=second",
            "--no-check-dunder-positional-only",
            "--fix",
            str(path),
        ])

    assert exc.value.code == 1
    output = capsys.readouterr().out
    assert "Too many positional_or_keyword arguments in function 'regular'" in output
    assert "Found 1 violations." in output
    assert path.read_text(encoding="utf8") == source
