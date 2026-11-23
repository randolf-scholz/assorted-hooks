r"""Tests for rewriting absolute imports within the current package."""

import ast
import tempfile
from pathlib import Path
from textwrap import dedent

import pytest

from assorted_hooks.ast.use_relative_imports import (
    check_file,
    fix_absolute_imports,
    get_candidates,
    get_package_parts,
    main,
)


def test_candidates_in_unfamiliar_container() -> None:
    class Container(ast.AST):
        _fields = ("body",)

        def __init__(self, body: list[ast.stmt]) -> None:
            self.body = body

    body = ast.parse("from pkg import Name").body
    tree = Container(body=body)
    assert get_candidates(tree, ("pkg",), current_module=None) == body


@pytest.mark.parametrize(
    ("module", "package", "current_module", "expected"),
    [
        ("notpkg.other", ("pkg",), None, None),
        ("pkg_other.mod", ("pkg",), None, None),
        ("pkg.sub.mod", ("pkg", "sub"), None, "mod"),
        ("outer.pkg.sub.mod", ("pkg", "sub"), None, "mod"),
        ("pkg.sub.pkg.sub.mod", ("pkg", "sub"), None, "mod"),
        ("pkg.pkg", ("pkg",), None, ""),
        ("pkg.pkg", ("pkg",), "pkg", "pkg"),
        ("a.a.a", ("a", "a"), None, ""),
        ("a.a.a", ("a", "a"), "a", "a"),
        ("pkg.mod", (), None, None),
    ],
)
def test_relative_matching_preserves_inputs(
    module: str,
    package: tuple[str, ...],
    current_module: str | None,
    expected: str | None,
) -> None:
    original = f"from {module} import symbol\n"
    lines = [original]
    tree = ast.parse(original)
    original_tree = ast.dump(tree, include_attributes=True)
    candidates = get_candidates(tree, package, current_module=current_module)
    result = fix_absolute_imports(
        lines, candidates, package, current_module=current_module
    )
    assert result == (
        [original] if expected is None else [f"from .{expected} import symbol\n"]
    )
    assert lines == [original]
    assert ast.dump(tree, include_attributes=True) == original_tree


def test_main_resolves_git_root_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    pkg = tmp_path / "pkg"
    pkg.mkdir()
    (pkg / "__init__.py").write_text("", encoding="utf8")
    files = [pkg / "first.py", pkg / "second.py"]
    for file in files:
        file.write_text("from pkg.other import name\n", encoding="utf8")
    calls = []

    def get_root(command: list[str], *, text: bool) -> str:
        calls.append(command)
        assert text
        return f"{tmp_path}\n"

    monkeypatch.setattr("assorted_hooks.utils.subprocess.check_output", get_root)
    with pytest.raises(SystemExit) as exc:
        main([str(file) for file in files])
    assert exc.value.code == 1
    assert calls == [["/usr/bin/git", "rev-parse", "--show-toplevel"]]
    assert capsys.readouterr().out.splitlines()[:2] == [
        f"pkg/{file.name}:1: absolute import within the current package should be relative"
        for file in files
    ]


def test_get_package_parts() -> None:
    with tempfile.TemporaryDirectory(dir=Path.cwd()) as tempdir:
        src = Path(tempdir) / "src"
        pkg = src / "assorted_hooks" / "ast"
        pkg.mkdir(parents=True)
        (src / "assorted_hooks" / "__init__.py").write_text("", encoding="utf8")
        (pkg / "__init__.py").write_text("", encoding="utf8")
        file = pkg / "module.py"
        file.write_text("", encoding="utf8")

        assert get_package_parts(file) == ("assorted_hooks", "ast")


def test_check_file_rewrites_same_package_imports(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with tempfile.TemporaryDirectory(dir=Path.cwd()) as tempdir:
        src = Path(tempdir) / "src"
        pkg = src / "pkg"
        pkg.mkdir(parents=True)
        (pkg / "__init__.py").write_text("", encoding="utf8")

        file = pkg / "module_a.py"
        file.write_text(
            dedent(
                """
                from lib.sublib.pkg.module_b import foo
                from lib.sublib.pkg.subpkg.module_c import bar
                from lib.sublib.other.module_d import baz
                """
            ).lstrip(),
            encoding="utf8",
        )

        assert check_file(file) == 2
        assert (
            file.read_text(encoding="utf8")
            == dedent(
                """
            from lib.sublib.pkg.module_b import foo
            from lib.sublib.pkg.subpkg.module_c import bar
            from lib.sublib.other.module_d import baz
            """
            ).lstrip()
        )
        captured = capsys.readouterr()
        assert "module_a.py:1:" in captured.out
        assert "module_a.py:2:" in captured.out

        assert check_file(file, fix=True) == 2
        assert (
            file.read_text(encoding="utf8")
            == dedent(
                """
            from .module_b import foo
            from .subpkg.module_c import bar
            from lib.sublib.other.module_d import baz
            """
            ).lstrip()
        )


def test_check_file_does_not_rewrite_parent_package_imports(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with tempfile.TemporaryDirectory(dir=Path.cwd()) as tempdir:
        src = Path(tempdir) / "src"
        pkg = src / "pkg" / "subpkg"
        pkg.mkdir(parents=True)
        (src / "pkg" / "__init__.py").write_text("", encoding="utf8")
        (pkg / "__init__.py").write_text("", encoding="utf8")

        file = pkg / "module_a.py"
        original = dedent(
            """
            from lib.sublib.pkg.module_b import foo
            from lib.sublib.pkg.subpkg.module_c import bar
            """
        ).lstrip()
        file.write_text(original, encoding="utf8")

        assert check_file(file) == 1
        assert file.read_text(encoding="utf8") == original
        captured = capsys.readouterr()
        assert "module_a.py:2:" in captured.out

        assert check_file(file, fix=True) == 1
        assert (
            file.read_text(encoding="utf8")
            == dedent(
                """
            from lib.sublib.pkg.module_b import foo
            from .module_c import bar
            """
            ).lstrip()
        )


def test_check_file_rewrites_package_root_import(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with tempfile.TemporaryDirectory(dir=Path.cwd()) as tempdir:
        src = Path(tempdir) / "src"
        pkg = src / "pkg"
        pkg.mkdir(parents=True)
        (pkg / "__init__.py").write_text("", encoding="utf8")

        file = pkg / "module_a.py"
        file.write_text("from lib.sublib.pkg import module_b\n", encoding="utf8")

        assert check_file(file) == 1
        assert (
            file.read_text(encoding="utf8") == "from lib.sublib.pkg import module_b\n"
        )
        captured = capsys.readouterr()
        assert "module_a.py:1:" in captured.out

        assert check_file(file, fix=True) == 1
        assert file.read_text(encoding="utf8") == "from . import module_b\n"


def test_check_init_file_rewrites_package_import(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with tempfile.TemporaryDirectory(dir=Path.cwd()) as tempdir:
        src = Path(tempdir) / "src"
        pkg = src / "pkg"
        pkg.mkdir(parents=True)
        (pkg / "__init__.py").write_text(
            "from lib.sublib.pkg import module_a, module_b\n", encoding="utf8"
        )

        file = pkg / "__init__.py"

        assert check_file(file) == 1
        assert file.read_text(encoding="utf8") == (
            "from lib.sublib.pkg import module_a, module_b\n"
        )
        captured = capsys.readouterr()
        assert "__init__.py:1:" in captured.out

        assert check_file(file, fix=True) == 1
        assert file.read_text(encoding="utf8") == "from . import module_a, module_b\n"


def test_check_file_keeps_module_named_like_package(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with tempfile.TemporaryDirectory(dir=Path.cwd()) as tempdir:
        src = Path(tempdir) / "src"
        pkg = src / "pkg"
        pkg.mkdir(parents=True)
        (pkg / "__init__.py").write_text("", encoding="utf8")

        file = pkg / "pkg.py"
        file.write_text("from lib.sublib.pkg.pkg import symbol\n", encoding="utf8")

        assert check_file(file) == 1
        assert file.read_text(encoding="utf8") == (
            "from lib.sublib.pkg.pkg import symbol\n"
        )
        captured = capsys.readouterr()
        assert "pkg.py:1:" in captured.out

        assert check_file(file, fix=True) == 1
        assert file.read_text(encoding="utf8") == "from .pkg import symbol\n"


def test_check_file_uses_shortest_relative_match(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with tempfile.TemporaryDirectory(dir=Path.cwd()) as tempdir:
        root = Path(tempdir) / "lib" / "pkg" / "sublib" / "pkg"
        root.mkdir(parents=True)
        (Path(tempdir) / "lib" / "__init__.py").write_text("", encoding="utf8")
        (Path(tempdir) / "lib" / "pkg" / "__init__.py").write_text("", encoding="utf8")
        (Path(tempdir) / "lib" / "pkg" / "sublib" / "__init__.py").write_text(
            "", encoding="utf8"
        )
        (root / "__init__.py").write_text("", encoding="utf8")

        file = root / "module_b.py"
        file.write_text(
            "from lib.pkg.sublib.pkg.module_a import symbol\n", encoding="utf8"
        )

        assert check_file(file) == 1
        assert file.read_text(encoding="utf8") == (
            "from lib.pkg.sublib.pkg.module_a import symbol\n"
        )
        captured = capsys.readouterr()
        assert "module_b.py:1:" in captured.out

        assert check_file(file, fix=True) == 1
        assert file.read_text(encoding="utf8") == "from .module_a import symbol\n"
