r"""Tests for ``check_requirements_used``."""

import ast
import runpy
from importlib.machinery import ModuleSpec
from pathlib import Path
from textwrap import dedent
from types import ModuleType

import pytest

from assorted_hooks import utils
from assorted_hooks.standalone import check_requirements_used as hook
from assorted_hooks.standalone.check_requirements_used import get_requirements_from_ast


@pytest.mark.parametrize("reader", [hook, utils])
def test_standard_dependency_configuration_only(reader: ModuleType) -> None:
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
    assert list(reader.yield_deps(config)) == ["runtime>=1", "optional>=1", "sphinx"]
    assert list(reader.yield_deps(config, "web")) == ["runtime>=1", "optional>=1"]
    assert list(reader.yield_dev_deps(config)) == ["pytest", "ruff"]
    assert list(reader.yield_dev_deps(config, "test")) == ["pytest"]
    assert list(reader.yield_deps({"tool": legacy})) == []
    assert list(reader.yield_dev_deps({"tool": legacy})) == []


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


def test_package_mappings_share_one_metadata_scan(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[None] = []

    def packages_distributions() -> dict[str, list[str]]:
        calls.append(None)
        # Preserve the inverse aliases even when import names normalize alike.
        return {"foo_bar": ["First"], "foo-bar": ["Second"], "shared": ["One", "Two"]}

    monkeypatch.setattr(
        "importlib.metadata.packages_distributions", packages_distributions
    )
    namespace = runpy.run_path(str(hook.__file__))
    assert len(calls) == 1
    assert namespace["PYPI_NAMES"] == {
        "foo-bar": frozenset({"second"}),
        "shared": frozenset({"one", "two"}),
    }
    assert namespace["IMPORT_NAMES"] == {
        "first": frozenset({"foo-bar"}),
        "second": frozenset({"foo-bar"}),
        "one": frozenset({"shared"}),
        "two": frozenset({"shared"}),
    }


def test_requirement_origins_are_cached_by_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = tmp_path / "project"
    project.mkdir()
    for name in ("first.py", "second.py"):
        (project / name).write_text("import third_party\n", encoding="utf8")
    installed = tmp_path / "site-packages" / "third_party.py"
    installed.parent.mkdir()
    installed.write_text("", encoding="utf8")
    calls = []

    def find_spec(name: str) -> ModuleSpec:
        calls.append(name)
        spec = ModuleSpec(name, None, origin=str(installed))
        spec.has_location = True
        return spec

    monkeypatch.setattr(hook, "find_spec", find_spec)
    hook.get_requirement_origin.cache_clear()
    try:
        result = hook.detect_dependencies(project, excluded=set())
        module = ModuleType("project.first")
        module.__file__ = str(project / "first.py")
        hook.GroupedRequirements.from_module(module)
    finally:
        hook.get_requirement_origin.cache_clear()
    assert {req.name for req in result.third_party} == {"third_party"}
    assert calls == ["third_party"]


def test_imports_in_unfamiliar_container() -> None:
    class Container(ast.AST):
        _fields = ("body",)

        def __init__(self, body: list[ast.stmt]) -> None:
            self.body = body

    tree = Container(body=ast.parse("import third_party").body)
    assert list(hook.yield_imports(tree)) == ["third_party"]


def test_get_requirements_from_ast_ignores_relative_imports() -> None:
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

    reqs = get_requirements_from_ast(tree)

    assert {req.name for req in reqs} == {"third_party", "requests"}
