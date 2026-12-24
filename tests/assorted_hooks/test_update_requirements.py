r"""Tests for ``update_requirements``."""

from pathlib import Path
from textwrap import dedent

import pytest
from packaging.utils import canonicalize_name

from assorted_hooks import update_requirements


@pytest.mark.parametrize("autofix", [True, False])
def test_updates_only_standard_dependency_tables(
    tmp_path: Path, *, autofix: bool
) -> None:
    installed = {canonicalize_name("example"): "2.0"}
    standard = dedent("""\
        [project]
        name = "test-project"
        dependencies = ["example>=1.0"]

        [project.optional-dependencies]
        feature = ["example>=1.0"]

        [dependency-groups]
        test = ["example>=1.0", {include-group = "lint"}]
        lint = []

    """)
    tool = dedent("""\
        [tool.poetry.dependencies]
        example = ">=1.0"

        [tool.poetry.group.dev.dependencies]
        example = {version = ">=1.0"}

        [tool.pdm.dev-dependencies]
        test = ["example>=1.0"]

        [tool.other]
        requirement = "example>=1.0"
    """)
    path = tmp_path / "pyproject.toml"
    path.write_text(standard + tool, encoding="utf8")
    assert (
        update_requirements.check_file(path, installed=installed, autofix=autofix) == 1
    )
    expected = standard.replace("example>=1.0", "example>=2.0") if autofix else standard
    assert path.read_text(encoding="utf8") == expected + tool

    path.write_text(tool, encoding="utf8")
    assert (
        update_requirements.check_file(path, installed=installed, autofix=autofix) == 0
    )
    assert path.read_text(encoding="utf8") == tool


@pytest.mark.parametrize(
    ("declared_version", "installed_version", "expected_version"),
    [
        ("1.2.0", "1.3.0.dev2", "1.3.0.dev2"),
        ("1.3.0", "1.3.0.dev2", "1.3.0"),
        ("1.3.0a1", "1.3.0b1", "1.3.0b1"),
        ("1.2.0", "v1.3-dev2", "1.3.dev2"),
    ],
)
def test_update_requirement_uses_pep440_precedence(
    declared_version: str,
    installed_version: str,
    expected_version: str,
) -> None:
    result = update_requirements.update_requirement(
        f"example>={declared_version}",
        installed={canonicalize_name("example"): installed_version},
    )

    assert result == f"example>={expected_version}"


@pytest.mark.parametrize(
    ("requirement", "expected"),
    [
        # only the version is modified
        ("pkg2>=2", "pkg2>=2.5"),
        ("Pkg2[a, b] >= 2 , <3", "Pkg2[a, b] >= 2.5 , <3"),
        ("pkg2<3,>=2", "pkg2<3,>=2.5"),
        ("pkg2>=2; python_version>='2'", "pkg2>=2.5; python_version>='2'"),
        # nothing to update
        ("pkg2", "pkg2"),
        ("pkg2~=2.0", "pkg2~=2.0"),
        ("pkg2 @ https://example.com/pkg2.zip", "pkg2 @ https://example.com/pkg2.zip"),
        ("other>=2", "other>=2"),
        # the installed version is not allowed
        ("pkg2>=1,<2", "pkg2>=1,<2"),
        ("pkg2>=1,!=2.5", "pkg2>=1,!=2.5"),
    ],
)
def test_update_requirement(requirement: str, expected: str) -> None:
    installed = {canonicalize_name("pkg2"): "2.5"}
    result = update_requirements.update_requirement(requirement, installed=installed)
    assert result == expected


def test_local_version_is_removed() -> None:
    installed = {canonicalize_name("torch"): "2.5+cpu"}
    for old in ("torch>=2.0", "torch>=2.5"):
        result = update_requirements.update_requirement(old, installed=installed)
        assert result == "torch>=2.5"


def test_formatting_of_file_is_preserved(tmp_path: Path) -> None:
    text = dedent(r"""
        [project]  # comment
        name = "test"
        dependencies = [
            'a>=1.0',  # comment
            "a >= 1.0; python_version < \"4\"",
            "a>=1.0.1",
        ]
    """)
    path = tmp_path / "pyproject.toml"
    path.write_text(text)
    installed = {canonicalize_name("a"): "2.0"}
    assert update_requirements.check_file(path, installed=installed) == 1
    assert path.read_text() == text.replace("1.0.1", "2.0").replace("1.0", "2.0")
    assert update_requirements.check_file(path, installed=installed) == 0


@pytest.mark.parametrize(
    "text",
    [
        'project.dependencies = ["a>=1.0"]\n',
        'project = {dependencies = ["a>=1.0"]}\n',
        '["project"]\ndependencies = ["a>=1.0"]\n',
        '[project]\noptional-dependencies.x = ["a>=1.0"]\n',
        # tables that are defined out of order
        '[project]\nname = "x"\n[tool.y]\n[project.optional-dependencies]\nz = ["a>=1.0"]\n',
    ],
)
def test_alternative_layouts(tmp_path: Path, text: str) -> None:
    path = tmp_path / "pyproject.toml"
    path.write_text(text)
    installed = {canonicalize_name("a"): "2.0"}
    assert update_requirements.check_file(path, installed=installed) == 1
    assert path.read_text() == text.replace("1.0", "2.0")
    assert update_requirements.check_file(path, installed=installed) == 0


def test_other_strings_are_preserved(tmp_path: Path) -> None:
    other = '[project]\nkeywords = ["a>=1.0"]\n# "a>=1.0"\n'
    path = tmp_path / "pyproject.toml"
    path.write_text(other + 'dependencies = ["a>=1.0"]\n')
    installed = {canonicalize_name("a"): "2.0"}
    assert update_requirements.check_file(path, installed=installed) == 1
    assert path.read_text() == other + 'dependencies = ["a>=2.0"]\n'
