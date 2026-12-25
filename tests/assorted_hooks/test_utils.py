r"""Tests for `assorted_hooks.utils`."""

from pathlib import Path

import pytest

from assorted_hooks.utils import get_python_files


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    r"""Create a project whose path contains special characters."""
    root = tmp_path / "project[1]"
    for name in ["top.py", "src/a.py", "src/b.txt", "src/pkg/c.py", "src/pkg/d.py"]:
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
    monkeypatch.chdir(root)
    return root


@pytest.mark.parametrize(
    ("items", "expected"),
    [
        (["*.py"], ["top.py"]),
        (["src/*.py"], ["src/a.py"]),
        (["./src/*.py"], ["src/a.py"]),
        (["src/*/c.py"], ["src/pkg/c.py"]),
        (["src/**/*.py"], ["src/a.py", "src/pkg/c.py", "src/pkg/d.py"]),
        (["src/pkg/[!c].py"], ["src/pkg/d.py"]),
        # explicitly matched files can have any suffix
        (["src/*.txt"], ["src/b.txt"]),
        # matching folders are searched
        (["s*"], ["src/a.py", "src/pkg/c.py", "src/pkg/d.py"]),
        # exact paths, and overlapping items
        (["top.py", "src/pkg"], ["src/pkg/c.py", "src/pkg/d.py", "top.py"]),
        (["src/a.py", "src/*.py", "src/a.py"], ["src/a.py"]),
    ],
)
def test_get_python_files(root: Path, items: list[str], expected: list[str]) -> None:
    files = get_python_files(items)
    assert sorted(files) == [root / name for name in expected]
    assert get_python_files(items, root=root, relative_to_root=True) == [
        file.relative_to(root) for file in files
    ]


def test_absolute_pattern(tmp_path: Path) -> None:
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "a.py").touch()
    assert get_python_files([f"{tmp_path}/*/*.py"]) == [tmp_path / "pkg" / "a.py"]


@pytest.mark.usefixtures("root")
def test_pattern_does_not_match_other_folders() -> None:
    # `top.py` exists, but not in `src`
    with pytest.raises(FileNotFoundError, match=r"src/top\*\.py"):
        get_python_files(["src/top*.py"])
    assert get_python_files(["src/top*.py"], raise_notfound=False) == []
