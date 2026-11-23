r"""Tests for ``update_requirements``."""

from pathlib import Path
from textwrap import dedent

import pytest

from assorted_hooks.standalone import update_requirements


@pytest.mark.parametrize("autofix", [True, False])
def test_updates_only_standard_dependency_tables(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, autofix: bool
) -> None:
    monkeypatch.setattr(update_requirements, "PKG_DICT", {"example": "2.0"})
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
    assert update_requirements.check_file(path, autofix=autofix) == 1
    expected = standard.replace("example>=1.0", "example>=2.0") if autofix else standard
    assert path.read_text(encoding="utf8") == expected + tool

    path.write_text(tool, encoding="utf8")
    assert update_requirements.check_file(path, autofix=autofix) == 0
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
def test_update_versions_uses_pep440_precedence(
    monkeypatch: pytest.MonkeyPatch,
    declared_version: str,
    installed_version: str,
    expected_version: str,
) -> None:
    monkeypatch.setattr(
        update_requirements,
        "PKG_DICT",
        {update_requirements.canonicalize_name("example"): installed_version},
    )

    result = update_requirements.update_versions(
        f'"example>={declared_version}"',
        dependency_pattern=update_requirements.RE_PROJECT_DEP_GROUP,
    )

    assert result == f'"example>={expected_version}"'
