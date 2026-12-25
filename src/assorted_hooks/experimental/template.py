r"""Template for an AST-based Python check."""

__all__ = ["Options", "check_file", "main"]

import ast
import logging
import sys
from collections.abc import Generator, Sequence
from pathlib import Path
from typing import cast

from assorted_hooks.parser import arg, cli_options, parse_args
from assorted_hooks.utils import get_path_relative_to_cwd, get_python_files

from .abstract import ASTCheck, ErrorProtocol

_CHECKS: tuple[ASTCheck, ...] = ()


def check_file(filepath: str | Path, /) -> Generator[ErrorProtocol]:
    r"""Yield violations found in a Python file."""
    path = Path(filepath)
    filename = str(get_path_relative_to_cwd(path))
    tree = ast.parse(path.read_bytes(), filename=filename)

    for check in _CHECKS:
        yield from check(tree, filename=filename)


@cli_options
class Options:
    r"""Template for an AST-based Python check."""

    files: list[str] = arg(
        nargs="+",
        help="One or multiple files, folders or file patterns.",
    )
    debug: bool = arg(
        default=False,
        help="Print debug information.",
    )


def main(argv: Sequence[str] | None = None) -> int:
    r"""Run the check on the requested Python files and return its exit status."""
    try:
        options = parse_args(Options, argv)
    except SystemExit as exc:
        # argparse uses integer exit codes for help and usage errors.
        return cast("int", exc.code)

    if options.debug:
        logging.basicConfig(stream=sys.stdout, level=logging.DEBUG)

    logger = logging.getLogger(__name__)
    violations = 0
    exceptions: dict[Path, Exception] = {}
    for file in get_python_files(options.files):
        logger.debug('Checking "%s:0"', file)
        try:
            errors = list(check_file(file))
            for error in errors:
                print(f"{error.filename}:{error.lineno}: {error.code} {error.message}")
            violations += len(errors)
        except Exception as exc:
            exceptions[file] = exc

    print(f"{'-' * 79}\nFound {violations} violations.")
    if exceptions:
        details = "\n".join(f"{file}: {exc}" for file, exc in exceptions.items())
        msg = f"{'-' * 79}\nChecking the following files failed!\n{details}"
        raise ExceptionGroup(msg, list(exceptions.values()))

    return 1 if violations else 0


if __name__ == "__main__":
    raise SystemExit(main())
