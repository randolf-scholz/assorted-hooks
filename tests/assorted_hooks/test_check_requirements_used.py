r"""Tests for ``check_requirements_used``."""

import ast
import sys
from collections.abc import Sequence
from pathlib import Path
from textwrap import dedent
from typing import Literal

import pytest

from assorted_hooks import check_requirements_used as hook, project_env, utils
from assorted_hooks._probes.inspect_environment import EnvironmentResponse


def test_standard_dependency_configuration_only() -> None:
    legacy = {
        "poetry": {
            "name": "legacy",
            "dependencies": {"legacy-runtime": ">=1"},
            "group": {"test": {"dependencies": {"legacy-test": ">=1"}}},
        },
        "pdm": {"dev-dependencies": {"test": ["legacy-pdm>=1"]}},
    }
    config = {
        "project": {
            "dependencies": ["runtime>=1"],
            "optional-dependencies": {"web": ["optional>=1"], "docs": ["sphinx"]},
        },
        "dependency-groups": {
            "test": ["pytest", {"include-group": "lint"}],
            "lint": ["ruff"],
        },
        "tool": legacy,
    }
    assert list(utils.yield_deps(config)) == ["runtime>=1", "optional>=1", "sphinx"]
    assert list(utils.yield_deps(config, "web")) == ["runtime>=1", "optional>=1"]
    assert list(utils.yield_dev_deps(config)) == ["pytest", "ruff"]
    assert list(utils.yield_dev_deps(config, "test")) == ["pytest"]
    assert list(utils.yield_deps({"tool": legacy})) == []
    assert list(utils.yield_dev_deps({"tool": legacy})) == []


@pytest.mark.parametrize(
    ("config", "expected"),
    [
        (
            {"project": {"name": "standard"}, "tool": {"poetry": {"name": "legacy"}}},
            "standard",
        ),
        ({"tool": {"poetry": {"name": "legacy"}}}, None),
        ({"project": {"name": 42}}, None),
    ],
)
def test_project_name_uses_standard_metadata(
    config: dict, expected: str | None
) -> None:
    if expected is None:
        with pytest.raises(ValueError, match="No project name found"):
            hook.get_name_pyproject(config)
    else:
        assert hook.get_name_pyproject(config) == expected


def test_package_mappings_keep_aliases() -> None:
    # Preserve the inverse aliases even when import names normalize alike.
    packages = {"foo_bar": ["First"], "foo-bar": ["Second"], "shared": ["One", "Two"]}
    assert hook.get_packages(packages) == {
        "foo-bar": frozenset({"second"}),
        "shared": frozenset({"one", "two"}),
    }
    assert hook.get_packages_inverse(packages) == {
        "first": frozenset({"foo-bar"}),
        "second": frozenset({"foo-bar"}),
        "one": frozenset({"shared"}),
        "two": frozenset({"shared"}),
    }


@pytest.mark.parametrize(
    ("module_dir", "expected"),
    [("src", {"package", "module"}), ("src/package", {"package"})],
)
def test_local_modules(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, module_dir: str, expected: set[str]
) -> None:
    package = tmp_path / "src" / "package"
    package.mkdir(parents=True)
    (tmp_path / "src" / "data").mkdir()
    (tmp_path / "src" / "module.py").touch()
    (package / "__init__.py").touch()
    # Does not shadow the third-party package of the same name.
    (package / "numpy.py").touch()
    monkeypatch.chdir(tmp_path)
    assert hook.get_local_modules(module_dir) == expected
    assert hook.get_local_modules(tmp_path / module_dir) == expected


@pytest.mark.parametrize(
    ("metadata", "expected"),
    [
        ({}, {"my-project"}),
        (
            {"import-names": ["foo", "_bar; private", "baz ;private"]},
            {"foo", "-bar", "baz"},
        ),
        ({"import-names": []}, set()),
        ({"import-namespaces": ["space"]}, {"space"}),
    ],
)
def test_local_deps(metadata: dict, expected: set[str]) -> None:
    config = {"project": {"name": "My_Project"} | metadata}
    assert hook.get_local_deps(config) == expected


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    r"""Create a project with undeclared dependencies in both modules and tests."""
    for name, source in {
        "src/first/__init__.py": "import second, packaging, missing_module\n",
        "src/second.py": "",
        "tests/test_first.py": "import first, second, pytest, missing_module\n",
        "pyproject.toml": '[project]\nname = "first"\ndependencies = ["tomlkit"]\n'
        '[dependency-groups]\ntest = ["ruff"]\n',
    }.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(source)
    monkeypatch.chdir(tmp_path)
    return tmp_path


def test_problems_are_reported_once(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    pyproject = project / "pyproject.toml"
    assert (
        hook.check_pyproject(
            pyproject, command=[sys.executable], options=hook.Options()
        )
        == 4
    )
    assert capsys.readouterr().out.splitlines() == [
        "Detected undeclared dependencies: ['missing-module', 'packaging']",
        "Detected unused dependencies: ['tomlkit']",
        "Detected unknown imports: ['missing-module']",
        "Detected undeclared dependencies: ['pytest']",
    ]


def test_problems_ignored_for_modules_are_reported_for_tests(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    violations = hook.check_pyproject(
        project / "pyproject.toml",
        command=[sys.executable],
        options=hook.Options(
            error_on_undeclared_deps=False,
            error_on_unimported_deps=False,
            error_on_unknown_imported=False,
        ),
    )
    assert violations == 2
    assert capsys.readouterr().out.splitlines() == [
        "Detected undeclared dependencies: ['missing-module', 'packaging', 'pytest']",
        "Detected unknown imports: ['missing-module']",
    ]


def test_environment_is_queried_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "tests").mkdir()
    # The code is only parsed, never executed.
    (tmp_path / "src" / "first.py").write_text("import packaging\nraise SystemExit\n")
    (tmp_path / "tests" / "test_first.py").write_text("import pytest\n")
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "first"\ndependencies = ["packaging"]\n'
        '[dependency-groups]\ntest = ["pytest"]\n'
    )
    monkeypatch.chdir(tmp_path)
    probes: list[str] = []

    def run_probe(
        command: Sequence[str],
        probe: Literal["inspect_environment"],
        /,
    ) -> EnvironmentResponse:
        probes.append(probe)
        return project_env.run_probe(command, probe)

    monkeypatch.setattr(hook, "run_probe", run_probe)
    assert (
        hook.check_pyproject(
            "pyproject.toml", command=[sys.executable], options=hook.Options()
        )
        == 0
    )
    assert probes == ["inspect_environment"]


def test_imports_in_unfamiliar_container() -> None:
    class Container(ast.AST):
        _fields = ("body",)

        def __init__(self, body: list[ast.stmt]) -> None:
            self.body = body

    tree = Container(body=ast.parse("import third_party").body)
    assert list(hook.yield_imports(tree)) == ["third_party"]


def test_get_imports_from_ast_ignores_relative_imports() -> None:
    tree = ast.parse(
        dedent(
            """
        from . import local_module
        from ..subpackage import sibling
        from third_party.lib import thing
        import requests
        """
        )
    )

    assert hook.get_imports_from_ast(tree) == {"third_party", "requests"}
