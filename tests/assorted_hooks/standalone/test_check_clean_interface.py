r"""Tests for runtime interface inspection and AST-based exclusions."""

import ast
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

from assorted_hooks.standalone import check_clean_interface as hook

MODULE_OPTIONS = {
    "erroron_dunder_all_missing": True,
    "ignore_imported_submodules": True,
    "ignore_dunder_variables": True,
    "ignore_imported_variables_module": True,
    "ignore_imported_variables_package": False,
    "ignore_private_variables": True,
    "ignore_type_aliases": True,
    "ignore_type_variables": True,
}
FILE_OPTIONS = {
    **MODULE_OPTIONS,
    "check_modules": True,
    "check_packages": True,
    "check_private": False,
}


@pytest.fixture
def package(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    pkg = tmp_path / "clean_interface_fixture"
    pkg.mkdir()
    (pkg / "__init__.py").write_text("__all__ = []\n", encoding="utf8")
    monkeypatch.chdir(tmp_path)
    try:
        yield pkg
    finally:
        for name in list(sys.modules):
            if name == pkg.name or name.startswith(f"{pkg.name}."):
                del sys.modules[name]


def test_uses_runtime_exports_from_submodule(package: Path) -> None:
    (package / "child.py").write_text(
        '__all__ = ["public"]\npublic = 42\n', encoding="utf8"
    )
    path = package / "__init__.py"
    path.write_text(
        "from . import child\nfrom .child import *\n"
        "__all__ = []\n__all__ += child.__all__\n",
        encoding="utf8",
    )
    assert hook.check_file(path, **FILE_OPTIONS) == 0
    assert sys.modules[package.name].__all__ == ["public"]


@pytest.mark.parametrize("imports", [True, False])
@pytest.mark.parametrize("type_variables", [True, False])
@pytest.mark.parametrize("type_aliases", [True, False])
def test_independent_ast_exclusions(
    package: Path, *, imports: bool, type_variables: bool, type_aliases: bool
) -> None:
    path = package / "module.py"
    path.write_text(
        "from typing import TypeVar, TypeAlias\nimport math as imported\n"
        'T = TypeVar("T")\nLegacy: TypeAlias = str\ntype Alias = int\n__all__ = []\n',
        encoding="utf8",
    )
    options = FILE_OPTIONS | {
        "ignore_imported_variables_module": imports,
        "ignore_type_variables": type_variables,
        "ignore_type_aliases": type_aliases,
    }
    assert hook.check_file(path, **options) == (
        0 if all((imports, type_variables, type_aliases)) else 1
    )


def test_skips_source_when_ast_exclusions_disabled(
    package: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = package / "module.py"
    path.write_text('__all__ = ["answer"]\nanswer = 42\n', encoding="utf8")

    def fail(*_args: object, **_kwargs: object) -> str:
        raise AssertionError("Source inspection should not be needed")

    monkeypatch.setattr(Path, "read_text", fail)
    monkeypatch.setattr("ast.parse", fail)
    options = FILE_OPTIONS | {
        "ignore_imported_variables_module": False,
        "ignore_type_variables": False,
        "ignore_type_aliases": False,
    }
    assert hook.check_file(path, **options) == 0


@pytest.mark.parametrize(
    ("filename", "flag"),
    [
        ("_private.py", "check_private"),
        ("__init__.py", "check_packages"),
        ("module.py", "check_modules"),
    ],
)
def test_skipped_files_are_not_imported(
    package: Path, filename: str, flag: str
) -> None:
    path = package / filename
    path.write_text('raise AssertionError("Should not import")\n', encoding="utf8")
    assert hook.check_file(path, **(FILE_OPTIONS | {flag: False})) == 0


def test_ast_helpers_traverse_unfamiliar_containers() -> None:
    class Container(ast.AST):
        _fields = ("body",)

        def __init__(self, body: list[ast.stmt]) -> None:
            self.body = body

    tree = Container(
        body=ast.parse(
            "import math as imported\ndef nested():\n    import nested_import\n"
            'T = TypeVar("T")\nP = ParamSpec("P")\nTs = TypeVarTuple("Ts")\n'
            "Legacy: TypeAlias = str\ntype Alias = int\n"
            'other = typing.TypeVar("other")\n'
        ).body
    )
    assert hook.get_imported_names(tree) == {"imported", "nested_import"}
    assert hook.get_type_variables(tree) == {"T", "P", "Ts"}
    assert hook.get_type_aliases(tree) == {"Legacy", "Alias"}
