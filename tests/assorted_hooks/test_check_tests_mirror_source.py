r"""Tests for directory traversal when checking the test layout."""

import os
from pathlib import Path

import pytest

from assorted_hooks.check_tests_mirror_source import check_tests_mirror_source


@pytest.mark.parametrize("relative", [True, False])
def test_layout_checks_include_public_descendants(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, relative: bool
) -> None:
    monkeypatch.chdir(tmp_path)
    src = Path("src") if relative else tmp_path / "src"
    tests = Path("tests") if relative else tmp_path / "tests"
    (src / "pkg" / "visible" / "nested").mkdir(parents=True)
    (src / "pkg" / "_private" / "public").mkdir(parents=True)
    (tests / "pkg" / "extra").mkdir(parents=True)
    (tests / "pkg" / "module").mkdir()
    (src / "pkg" / "module.py").touch()
    # Missing visible/nested/private-public directories and one extra test directory.
    assert check_tests_mirror_source(src, tests) == 4
    assert check_tests_mirror_source(src, tests, disallow_extra_dirs=False) == 3


@pytest.mark.skipif(
    os.name == "nt", reason="Directory symlinks require Windows privileges."
)
def test_directory_symlinks_are_checked_without_recursing(tmp_path: Path) -> None:
    src, tests, target = (tmp_path / name for name in ("src", "tests", "target"))
    src.mkdir()
    tests.mkdir()
    (target / "nested").mkdir(parents=True)
    (src / "alias").symlink_to(target, target_is_directory=True)
    assert check_tests_mirror_source(src, tests) == 1
