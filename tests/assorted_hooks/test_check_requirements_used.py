r"""Tests for ``check_requirements_used``."""

import ast
import sys
from collections.abc import Sequence
from pathlib import Path
from textwrap import dedent
from typing import Literal

import pytest

from assorted_hooks import check_requirements_used as hook, project_env, utils
from assorted_hooks._probes.inspect_environment import (
    EnvironmentRequest,
    EnvironmentResponse,
)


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


def test_imports_are_grouped(tmp_path: Path) -> None:
    project = tmp_path / "project"
    env = hook.ProjectEnvironment(
        stdlib=frozenset({"os"}),
        pypi_names=frozendict(),
        import_names=frozendict(),
        origins=frozendict({"project": project, "installed": tmp_path / "venv"}),
    )
    names = frozenset({"os", "project", "installed", "missing"})
    result = hook.GroupedImports.from_imports({project / "file.py": names}, env=env)
    assert result.stdlib == {"os"}
    assert result.first_party == {"project"}
    assert result.third_party == {"installed", "missing"}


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
    requests: list[object] = []

    def run_probe(
        command: Sequence[str],
        probe: Literal["inspect_environment"],
        /,
        request: EnvironmentRequest,
    ) -> EnvironmentResponse:
        requests.append(request)
        return project_env.run_probe(command, probe, request=request)

    monkeypatch.setattr(hook, "run_probe", run_probe)
    assert hook.check_pyproject("pyproject.toml", command=[sys.executable]) == 0
    assert requests == [{"modules": ["packaging", "pytest"]}]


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
