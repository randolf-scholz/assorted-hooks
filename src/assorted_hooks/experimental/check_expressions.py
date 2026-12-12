r"""Check Python expressions for possible rewrites."""

__all__ = [
    "check_file",
    "check_kwargs_last",
    "get_path_relative_to_cwd",
    "get_python_files",
    "main",
]

import argparse
import ast
import logging
import sys
from collections.abc import Callable, Generator, Iterable, Sequence
from pathlib import Path
from typing import Optional, cast

from .abstract import Error, ErrorProtocol

type _NodeCheck = Callable[[ast.AST, str], Generator[ErrorProtocol]]


def get_python_files(
    files_or_pattern: Iterable[str],
    /,
    *,
    root: Optional[Path] = None,
    raise_notfound: bool = True,
    relative_to_root: bool = False,
) -> list[Path]:
    r"""Get all python files from the given list of files or patterns."""
    paths: list[Path] = [Path(item).absolute() for item in files_or_pattern]

    # determine the root directory
    if root is None:
        root = (
            paths[0] if len(paths) == 1 and paths[0].is_dir() else Path.cwd().absolute()
        )

    files: list[Path] = []
    for path in paths:
        if path.exists():
            if path.is_file():
                files.append(path)
            if path.is_dir():
                files.extend(path.glob("**/*.py"))
            continue

        # else: path does not exist
        matches = list(root.glob(path.name))
        if not matches and raise_notfound:
            raise FileNotFoundError(f"Pattern {path!r} did not match any files.")
        files.extend(matches)

    if relative_to_root:
        files = [file.relative_to(root) for file in files]

    return files


def get_path_relative_to_cwd(path: Path, /) -> Path:
    r"""Get the relative path to the current working directory."""
    if path.is_relative_to(Path.cwd()):
        return path.relative_to(Path.cwd())
    return path


def _check_kwargs_last_node(node: ast.AST, filename: str, /) -> Generator[Error]:
    match node:
        case ast.Call(keywords=keywords):
            seen_unpacking = False
            for keyword in keywords:
                if keyword.arg is None:
                    seen_unpacking = True
                elif seen_unpacking:
                    yield Error(
                        filename=filename,
                        lineno=keyword.lineno,
                        code="EX001",
                        message=f"Keyword argument {keyword.arg!r} follows a ** unpacking.",
                    )


def check_kwargs_last(tree: ast.AST, /, *, filename: str) -> Generator[Error]:
    r"""Flag explicit keyword arguments that follow a `**` unpacking in a call."""
    for node in ast.walk(tree):
        yield from _check_kwargs_last_node(node, filename)


_NODE_CHECKS: dict[type[ast.AST], tuple[_NodeCheck, ...]] = {
    ast.Call: (_check_kwargs_last_node,),
}


def check_file(filepath: str | Path, /) -> Generator[ErrorProtocol]:
    r"""Yield violations found in a Python file."""
    path = Path(filepath)
    filename = str(get_path_relative_to_cwd(path))
    tree = ast.parse(path.read_bytes(), filename=filename)

    for node in ast.walk(tree):
        for check in _NODE_CHECKS.get(type(node), ()):
            yield from check(node, filename)


def main(argv: Sequence[str] | None = None) -> int:
    r"""Run the check on the requested Python files and return its exit status."""
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument(
        "files",
        nargs="+",
        help="Python files, directories, or filename patterns in the current directory.",
    )
    parser.add_argument(
        "--debug",
        action=argparse.BooleanOptionalAction,
        default=False,
        help="Print debug information.",
    )
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        # argparse uses integer exit codes for help and usage errors.
        return cast("int", exc.code)

    if args.debug:
        logging.basicConfig(stream=sys.stdout, level=logging.DEBUG)

    logger = logging.getLogger(__name__)
    violations = 0
    exceptions: dict[Path, Exception] = {}
    for file in get_python_files(args.files):
        logger.debug('Checking "%s:0"', file)
        try:
            for error in check_file(file):
                print(f"{error.filename}:{error.lineno}: {error.code} {error.message}")
                violations += 1
        except Exception as exc:  # ruff: ignore[BLE001]
            exceptions[file] = exc

    print(f"{'-' * 79}\nFound {violations} violations.")
    if exceptions:
        details = "\n".join(f"{file}: {exc}" for file, exc in exceptions.items())
        msg = f"{'-' * 79}\nChecking the following files failed!\n{details}"
        raise ExceptionGroup(msg, list(exceptions.values()))

    return 1 if violations else 0


if __name__ == "__main__":
    raise SystemExit(main())
