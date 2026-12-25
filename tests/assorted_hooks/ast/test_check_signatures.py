r"""Tests for function signature checks."""

import ast
from dataclasses import replace
from pathlib import Path

import pytest

from assorted_hooks.ast.ast_utils import yield_functions
from assorted_hooks.ast.check_signatures import (
    Options,
    check_file,
    fix_dunder_positional_only,
    main,
)

OPTIONS = Options(files=[])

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

    def __floordiv__(self, other, context=None, /):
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
    "source",
    [
        "def fn(value, **options): ...\n",
        "async def fn(value=0, **kwargs): ...\n",
        "def fn(value, /, *, option, **kwargs): ...\n",
        "def fn(value, /, *args, **kwargs): ...\n",
        "def wrapper(self, **kwargs): ...\n",
        "class Example:\n    def fn(self, **kwargs): ...\n",
        "class Example:\n    def fn(self, x, **kwargs): ...\n",
        "class Example:\n    def fn(self, *args, **kwargs): ...\n",
        "class Example:\n    def fn(self, x, /, *args, **kwargs): ...\n",
        "class Example:\n    @staticmethod\n    def fn(x, **kwargs): ...\n",
        "class Example:\n    @classmethod\n    def fn(cls, *args, **kwargs): ...\n",
        "class Meta(type):\n    def __call__(cls, *args, **kwargs): ...\n",
    ],
)
def test_allowed_variadic_signatures(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], source: str
) -> None:
    path = tmp_path / "example.py"
    path.write_text(source, encoding="utf8")
    assert check_file(path, options=OPTIONS) == 0
    assert not capsys.readouterr().out


def test_kwargs_do_not_lift_argument_limit(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "example.py"
    path.write_text("def fn(a, b, c, d, **kwargs): ...\n", encoding="utf8")
    assert check_file(path, options=OPTIONS) == 1
    assert "Too many positional arguments" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("signature", "fixed"),
    [
        ("__eq__(self, other)", "__eq__(self, other, /)"),
        ("__set__(self, obj, value)", "__set__(self, obj, value, /)"),
        ("__format__(self, spec='')", "__format__(self, spec='', /)"),
        ("__get__(self, obj, /, owner=None)", "__get__(self, obj, owner=None, /)"),
        ("__pow__(self, a, b=1, *, c=2)", "__pow__(self, a, b=1, /, *, c=2)"),
        ("__eq__(self, other, /)", None),
        ("__hash__(self)", None),
        ("__init__(self, value)", None),
        ("__init_subclass__(cls, tag, **kwargs)", None),
        ("__replace__(self, value)", None),
        ("__prepare__(cls, name, bases, **kwargs)", None),
        ("__array__(self, dtype=None, copy=None)", None),
        ("__dataframe__(self, nan_as_null=False, allow_copy=True)", None),
    ],
)
def test_dunder_positional_only(
    tmp_path: Path, signature: str, fixed: str | None
) -> None:
    path = tmp_path / "example.py"
    template = "class Example:\n    def {}: ...\n"
    path.write_text(template.format(signature), encoding="utf8")

    assert check_file(path, options=replace(OPTIONS, fix=True)) == (fixed is not None)
    assert path.read_text(encoding="utf8") == template.format(fixed or signature)
    assert check_file(path, options=OPTIONS) == 0


@pytest.mark.parametrize(
    "signature",
    ["self, a, b, c, d", "self, a, b, c, d, /", "self, a, *args, **kwargs"],
)
def test_post_init_is_ignored(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], signature: str
) -> None:
    path = tmp_path / "example.py"
    path.write_text(
        f"class Example:\n    def __post_init__({signature}): ...\n",
        encoding="utf8",
    )

    assert check_file(path, options=OPTIONS) == 0
    assert not capsys.readouterr().out


@pytest.mark.parametrize(
    "source",
    [
        "class Example:\n    def fn(self, x, *args, **kwargs): ...\n",
        "class Example:\n    @staticmethod\n    def fn(x, *args, **kwargs): ...\n",
        "def fn(x, *args, **kwargs): ...\n",
        "def wrapper(self, *args, **kwargs): ...\n",
    ],
)
def test_varargs_with_regular_argument(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], source: str
) -> None:
    path = tmp_path / "example.py"
    path.write_text(source, encoding="utf8")
    assert check_file(path, options=OPTIONS) == 1
    assert "Arguments before *args should be positional-only" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("signature", "count"),
    [
        ("a, b, c", 0),
        ("a, b, /, c", 0),
        ("a, b, c, *, d", 0),
        ("a, b, c, d", 1),
        ("a, b, /, c, d", 1),
        ("a, b, c, d, /", 1),
    ],
)
def test_max_positional_args(tmp_path: Path, signature: str, count: int) -> None:
    path = tmp_path / "example.py"
    path.write_text(f"def fn({signature}): ...\n", encoding="utf8")
    assert check_file(path, options=OPTIONS) == count
    assert check_file(path, options=replace(OPTIONS, max_positional_args=4)) == 0


@pytest.mark.parametrize(
    "args",
    [
        [
            "--exclude-names",
            "__first__",
            "second",
            "--exclude-decorators",
            "jit.script",
            "cache",
            "--",
        ],
        [
            "--exclude-names=__first__",
            "--exclude-names=second",
            "--exclude-decorators=jit.script",
            "--exclude-decorators=cache",
        ],
    ],
)
def test_cli_excludes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], args: list[str]
) -> None:
    path = tmp_path / "example.py"
    path.write_text(
        "class Example:\n"
        "    def __first__(self, a): ...\n"
        "    def second(self, a, *args): ...\n"
        "    @jit.script\n"
        "    def third(self, a, *args): ...\n"
        "    @cache\n"
        "    def fourth(self, a, *args): ...\n"
        "    @other(1)\n"
        "    def fifth(self, a, *args): ...\n",
        encoding="utf8",
    )

    # The file follows the options directly, like in a pre-commit invocation.
    with pytest.raises(SystemExit):
        main([*args, str(path)])

    output = capsys.readouterr().out
    assert "method 'fifth'" in output
    assert "Found 1 violations." in output


def test_cli_rejects_singular_exclude_name(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc_info:
        main(["--exclude-name=forward", "example.py"])

    assert exc_info.value.code == 2
    assert "unrecognized arguments: --exclude-name=forward" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("imports", "overload_decorator", "override_decorator"),
    [
        ("from typing import overload, override", "overload", "override"),
        ("import typing as t", "t.overload", "t.override"),
        (
            (
                "from typing import overload as variant\n"
                "from typing_extensions import override as implements"
            ),
            "variant",
            "implements",
        ),
    ],
)
def test_exclude_overrides(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    imports: str,
    overload_decorator: str,
    override_decorator: str,
) -> None:
    path = tmp_path / "example.py"
    source = (
        f"{imports}\n"
        "class Example:\n"
        f"    @{overload_decorator}\n"
        "    def __getitem__(self, idx: slice) -> list[int]: ...\n"
        f"    @{overload_decorator}\n"
        "    def __getitem__(self, idx: int) -> int: ...\n"
        f"    @{override_decorator}\n"
        "    def __getitem__(self, idx: int | slice) -> int | list[int]: ...\n"
    )
    path.write_text(source, encoding="utf8")

    main(["--fix", str(path)])
    assert "Found 0 violations." in capsys.readouterr().out
    assert path.read_text(encoding="utf8") == source

    with pytest.raises(SystemExit):
        main(["--no-exclude-overrides", str(path)])
    assert "Found 3 violations." in capsys.readouterr().out

    with pytest.raises(SystemExit):
        main(["--no-exclude-overrides", "--ignore-overloads", str(path)])
    assert "Found 1 violations." in capsys.readouterr().out


def test_exclude_overrides_leaves_unrelated_decorator_and_method(
    tmp_path: Path,
) -> None:
    path = tmp_path / "example.py"
    path.write_text(
        "from other import override\n"
        "from typing import override as typing_override\n"
        "class Example:\n"
        "    @typing_override\n"
        "    def __getitem__(self, idx): ...\n"
        "class Other:\n"
        "    @override\n"
        "    def __getitem__(self, idx): ...\n",
        encoding="utf8",
    )
    assert check_file(path, options=OPTIONS) == 1


def test_cli_and_function_defaults_agree(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "example.py"
    path.write_text(
        "@overload\ndef fn(x, *args): ...\ndef _private(x, *args): ...\n",
        encoding="utf8",
    )
    # By default, overloads are checked and private functions are ignored.
    assert check_file(path, options=OPTIONS) == 1
    with pytest.raises(SystemExit):
        main([str(path)])
    assert "Found 1 violations." in capsys.readouterr().out

    assert check_file(path, options=replace(OPTIONS, ignore_overloads=True)) == 0
    main(["--ignore-overloads", str(path)])
    assert "Found 0 violations." in capsys.readouterr().out

    assert check_file(path, options=replace(OPTIONS, ignore_private=False)) == 2
    with pytest.raises(SystemExit):
        main(["--no-ignore-private", str(path)])
    assert "Found 2 violations." in capsys.readouterr().out


def test_fix_keeps_overloads_consistent(tmp_path: Path) -> None:
    path = tmp_path / "example.py"
    template = (
        "class Example:\n"
        "    @overload\n"
        "    def __add__(self, other: int{0}) -> int: ...\n"
        "    @overload\n"
        "    def __add__(self, other: str{0}) -> str: ...\n"
        "    def __add__(self, other{0}): ...\n"
    )
    path.write_text(template.format(""), encoding="utf8")
    assert check_file(path, options=replace(OPTIONS, fix=True)) == 3
    assert path.read_text(encoding="utf8") == template.format(", /")
    assert check_file(path, options=OPTIONS) == 0


def test_cli_disables_dunder_check(tmp_path: Path) -> None:
    path = tmp_path / "example.py"
    source = "class Example:\n    def __eq__(self, other): ...\n"
    path.write_text(source, encoding="utf8")
    main(["--no-check-dunder-positional-only", "--fix", str(path)])
    assert path.read_text(encoding="utf8") == source
