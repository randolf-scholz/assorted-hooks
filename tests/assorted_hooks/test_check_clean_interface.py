r"""Tests for runtime interface inspection and AST-based exclusions."""

import ast
import sys
from pathlib import Path
from typing import Any

import pytest

from assorted_hooks import check_clean_interface as hook
from assorted_hooks.project_env import ProjectEnvironmentError

MODULE_OPTIONS: dict[str, Any] = {
    "erroron_dunder_all_missing": True,
    "ignore_imported_submodules": True,
    "ignore_dunder_variables": True,
    "ignore_imported_variables_module": True,
    "ignore_imported_variables_package": False,
    "ignore_private_variables": True,
    "ignore_type_aliases": True,
    "ignore_type_variables": True,
}
FILE_OPTIONS: dict[str, Any] = {
    **MODULE_OPTIONS,
    "check_modules": True,
    "check_packages": True,
    "check_private": False,
    "command": [sys.executable],
}


@pytest.fixture
def package(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    pkg = tmp_path / "clean_interface_fixture"
    pkg.mkdir()
    (pkg / "__init__.py").write_text("__all__ = []\n")
    monkeypatch.chdir(tmp_path)
    return pkg


def test_uses_runtime_exports_from_submodule(package: Path) -> None:
    (package / "child.py").write_text('__all__ = ["public"]\npublic = 42\n')
    path = package / "__init__.py"
    path.write_text(
        "from . import child\nfrom .child import *\n"
        "__all__ = []\n__all__ += child.__all__\n"
    )
    assert hook.check_files([path], **FILE_OPTIONS) == 0
    (module,) = hook.inspect_modules([path], command=[sys.executable])
    assert module.exports == {"public"}


@pytest.mark.parametrize("imports", [True, False])
@pytest.mark.parametrize("type_variables", [True, False])
@pytest.mark.parametrize("type_aliases", [True, False])
def test_independent_ast_exclusions(
    package: Path, *, imports: bool, type_variables: bool, type_aliases: bool
) -> None:
    path = package / "module.py"
    path.write_text(
        "from typing import TypeVar, TypeAlias\nimport math as imported\n"
        'T = TypeVar("T")\nLegacy: TypeAlias = str\ntype Alias = int\n__all__ = []\n'
    )
    options: dict[str, Any] = FILE_OPTIONS | {
        "ignore_imported_variables_module": imports,
        "ignore_type_variables": type_variables,
        "ignore_type_aliases": type_aliases,
    }
    assert hook.check_files([path], **options) == (
        0 if all((imports, type_variables, type_aliases)) else 1
    )


def test_skips_source_when_ast_exclusions_disabled(
    package: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = package / "module.py"
    path.write_text('__all__ = ["answer"]\nanswer = 42\n')

    def fail(*_args: object, **_kwargs: object) -> str:
        raise AssertionError("Source inspection should not be needed")

    monkeypatch.setattr(Path, "read_text", fail)
    monkeypatch.setattr("ast.parse", fail)
    options: dict[str, Any] = FILE_OPTIONS | {
        "ignore_imported_variables_module": False,
        "ignore_type_variables": False,
        "ignore_type_aliases": False,
    }
    assert hook.check_files([path], **options) == 0


def test_modules_share_one_process(package: Path) -> None:
    paths = [package / "first.py", package / "second.py"]
    paths[0].write_text("import sys\nsys.shared = True\n__all__ = []\n")
    paths[1].write_text("import sys\nassert sys.shared\n__all__ = []\n")
    assert hook.check_files(paths, **FILE_OPTIONS) == 0


@pytest.mark.parametrize("load_silent", [True, False])
def test_output_of_modules_is_separated(
    package: Path, capfd: pytest.CaptureFixture[str], *, load_silent: bool
) -> None:
    path = package / "noisy.py"
    path.write_text(
        "import atexit, os, subprocess, sys\n__all__ = []\nprint('python')\nos.write(1, b'raw')\n"
        "subprocess.run([sys.executable, '-c', 'print(\"child\")'], check=True)\n"
        "atexit.register(print, 'shutdown')\n"
    )
    options: dict[str, Any] = FILE_OPTIONS | {"load_silent": load_silent}
    assert hook.check_files([path], **options) == 0
    out, err = capfd.readouterr()
    assert not out
    for text in ("python", "raw", "child", "shutdown"):
        assert (text in err) is not load_silent


@pytest.mark.parametrize(
    ("source", "message"),
    [
        ("import does_not_exist", "No module named 'does_not_exist'"),
        ("raise SystemExit(0)", "SystemExit"),
        ("import os\nos._exit(0)", "Inspecting the project"),
    ],
)
def test_failing_imports_are_reported(package: Path, source: str, message: str) -> None:
    path = package / "broken.py"
    path.write_text(source)
    with pytest.raises(ProjectEnvironmentError, match=message):
        hook.check_files([path], **FILE_OPTIONS)


@pytest.mark.parametrize("ignored", [True, False])
@pytest.mark.parametrize("keyword", ["", "lazy "])
def test_imported_submodules(package: Path, *, keyword: str, ignored: bool) -> None:
    (package / "child.py").write_text("")
    path = package / "__init__.py"
    path.write_text(f"{keyword}from . import child\n__all__ = []\n")
    options: dict[str, Any] = FILE_OPTIONS | {"ignore_imported_submodules": ignored}
    assert hook.check_files([path], **options) == (0 if ignored else 1)


def test_lazy_imports_of_other_packages_are_not_resolved(package: Path) -> None:
    path = package / "__init__.py"
    path.write_text("lazy import does_not_exist\n__all__ = []\n")
    assert hook.check_files([path], **FILE_OPTIONS) == 1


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
    path.write_text('raise AssertionError("Should not import")\n')
    options: dict[str, Any] = FILE_OPTIONS | {flag: False}
    assert hook.check_files([path], **options) == 0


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
