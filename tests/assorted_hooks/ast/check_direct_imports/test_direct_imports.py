r"""Test that direct imports are not used."""

import ast
from pathlib import Path
from textwrap import dedent

import pytest

from assorted_hooks.ast.check_direct_imports import check_direct_imports, main


def test_match_value_passes() -> None:
    code = r"""
    import builtins
    from builtins import str

    match "foo":
        case builtins.str:
             raise ValueError
    """
    tree = ast.parse(dedent(code))
    assert check_direct_imports(tree, "test.py") == 0


def test_import() -> None:
    code = r"""
    import builtins
    from builtins import str

    x = builtins.str('foo')
    """
    tree = ast.parse(dedent(code))
    assert check_direct_imports(tree, "test.py") == 1


@pytest.mark.parametrize(
    ("imports", "expression", "expected"),
    [
        ("import collections as c\nfrom collections import deque", "c.deque()", 1),
        ("from collections import deque", "collections.deque()", 1),
        ("from collections import deque as queue", "collections.deque()", 0),
        ("from other import deque", "collections.deque()", 0),
        ("from collections import deque", "collections.deque.copy", 0),
        ("from collections import deque", "factory().deque", 0),
        ("from collections import deque", "items[collections.deque].deque", 0),
        ("", "collections.deque()", 0),
    ],
)
def test_attribute_matching(imports: str, expression: str, expected: int) -> None:
    tree = ast.parse(f"{imports}\n{expression}")
    assert check_direct_imports(tree, "test.py") == expected


def test_diagnostic_order(capsys: pytest.CaptureFixture[str]) -> None:
    code = """\
from collections import deque

def nested():
    return collections.deque()

collections.deque()
"""
    assert check_direct_imports(ast.parse(code), "test.py") == 2
    assert capsys.readouterr().out.splitlines() == [
        "test.py:4 use directly imported 'deque' instead of 'collections.deque'",
        "test.py:6 use directly imported 'deque' instead of 'collections.deque'",
    ]


def test_git_root_resolved_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    files = [tmp_path / "first.py", tmp_path / "second.py"]
    for file in files:
        file.write_text("x = 1\n", encoding="utf8")

    calls = []

    def get_root(command: list[str], *, text: bool) -> str:
        calls.append(command)
        assert text
        return f"{tmp_path}\n"

    monkeypatch.setattr("assorted_hooks.utils.subprocess.check_output", get_root)
    main([str(file) for file in files])
    assert calls == [["/usr/bin/git", "rev-parse", "--show-toplevel"]]


@pytest.mark.parametrize(
    "statement",
    [
        "if TYPE_CHECKING:\n    from collections import deque",
        "def foo():\n    from collections import deque",
        "async def foo():\n    from collections import deque",
        "class Foo:\n    from collections import deque",
        "try:\n    pass\nexcept ImportError:\n    from collections import deque",
        "try:\n    pass\nfinally:\n    from collections import deque",
        "match value:\n    case 1:\n        from collections import deque",
    ],
)
def test_nested_imports(statement: str) -> None:
    tree = ast.parse(f"{statement}\ncollections.deque()")
    assert check_direct_imports(tree, "test.py") == 1


def test_repeated_import_breadth_first_order() -> None:
    code = """\
if TYPE_CHECKING:
    from collections import deque
from other import deque
collections.deque()
"""
    assert check_direct_imports(ast.parse(code), "test.py") == 1
