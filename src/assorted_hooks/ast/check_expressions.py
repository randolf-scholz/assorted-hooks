r"""Check Python expressions for possible rewrites."""

__all__ = ["check_file", "main"]

import argparse
import ast
import logging
import sys
from collections.abc import Generator, Sequence
from pathlib import Path
from typing import cast

from assorted_hooks.abstract import ASTCheck, ErrorProtocol
from assorted_hooks.utils import get_path_relative_to_cwd, get_python_files

_CHECKS: tuple[ASTCheck, ...] = ()


def check_file(filepath: str | Path, /) -> Generator[ErrorProtocol, None, None]:
    r"""Yield violations found in a Python file."""
    path = Path(filepath)
    filename = str(get_path_relative_to_cwd(path))
    tree = ast.parse(path.read_bytes(), filename=filename)

    for check in _CHECKS:
        yield from check(tree, filename=filename)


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
            errors = list(check_file(file))
            for error in errors:
                print(f"{error.filename}:{error.lineno}: {error.code} {error.message}")
            violations += len(errors)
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
