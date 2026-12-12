#!/usr/bin/env python
r"""Checks that __all__ exists in modules."""

__all__ = [
    "check_file",
    "get_duplicate_keys",
    "get_non_identifier_keys",
    "get_private_keys",
    "is_at_top",
    "is_executable",
    "is_superfluous",
    "main",
]

import argparse
import ast
import logging
import os
import sys
from ast import AnnAssign, Assign, AugAssign, Constant, Expr, List, Module, Pass
from collections import Counter
from collections.abc import Sequence
from pathlib import Path
from stat import S_IXGRP, S_IXOTH, S_IXUSR

from assorted_hooks.utils import (
    get_git_root,
    get_python_files,
    is_private,
)

from .ast_utils import (
    is_dunder_all,
    is_dunder_main,
    is_future_import,
    is_literal_list,
    yield_dunder_all,
)

__logger__ = logging.getLogger(__name__)


def is_superfluous(tree: Module, /) -> bool:
    r"""Check whether __all__ is superfluous."""
    found_all = False
    superfluous = True
    for node in tree.body:
        # Ignore __main__ blocks, which do not define the module's public interface.
        if is_dunder_main(node):
            continue
        # Ignore only the first __all__ definition.
        if not found_all and is_dunder_all(node):
            found_all = True
        elif type(node) not in (Expr, Pass):
            superfluous = False
    return superfluous


def is_at_top(node: Assign | AnnAssign, /, *, module: Module) -> bool:
    r"""Check whether node is at the top of the module.

    The only things allowed before __all__ are:
        - module docstring
        - __future__ imports
    """
    body = module.body
    loc = body.index(node)

    # exclude docstring
    if len(body) <= 0:
        raise ValueError("Expected at least one node in the body.")

    start = isinstance(body[0], Expr)
    return all(is_future_import(n) for n in body[start:loc])


def get_duplicate_keys(keys: list[str], /) -> set[str]:
    r"""Check if __all__ node has duplicate keys."""
    return {key for key, count in Counter(keys).items() if count > 1}


def get_non_identifier_keys(keys: list[str], /) -> set[str]:
    r"""Get the string keys that are not valid Python identifiers."""
    return {k for k in keys if not k.isidentifier()}


def get_private_keys(keys: list[str], /) -> set[str]:
    r"""Get the string keys that are private identifiers."""
    return {k for k in keys if is_private(k)}


def is_executable(path: Path, /) -> bool:
    r"""Check whether a file is executable."""
    if not path.is_file():
        return False
    if os.name == "nt":
        text = path.read_text(encoding="utf8")
        tree = ast.parse(text, filename=str(path))
        return any(is_dunder_main(node) for node in ast.walk(tree))
    return bool(path.stat().st_mode & (S_IXUSR | S_IXGRP | S_IXOTH))


def check_file(
    filepath: str | Path,
    /,
    *,
    filename: str | None = None,
    warn_annotated: bool = True,
    warn_duplicate_keys: bool = True,
    warn_location: bool = True,
    warn_missing: bool = True,
    allow_missing_empty: bool = True,
    warn_multiple_definitions: bool = True,
    warn_not_identifier: bool = True,
    warn_non_literal: bool = True,
    warn_private_export: bool = True,
    warn_superfluous: bool = True,
    ignore_executables: bool = False,
) -> int:
    r"""Check a single file."""
    # Get the AST
    path = Path(filepath)
    if filename is None:
        filename = str(path)

    text = path.read_text(encoding="utf8")
    tree = ast.parse(text, filename=filename)

    if not isinstance(tree, Module):
        raise TypeError(f"Expected ast.Module, got {type(tree)}")

    violations = 0
    node_list: list[Assign | AnnAssign | AugAssign] = []

    match tree.body:
        case [] | [Expr()]:
            if allow_missing_empty:
                return 0
        case _:
            node_list.extend(yield_dunder_all(tree))

    match node_list:  # pyrefly: ignore[non-exhaustive-match-open-type]
        case []:
            if ignore_executables and is_executable(path):
                pass
            elif warn_missing and not is_superfluous(tree):
                violations += 1
                print(f"{filename}:0: No __all__ found.")

        case [node, *nodes]:
            if warn_superfluous and is_superfluous(tree):
                violations += 1
                print(f"{filename}:{node.lineno}: __all__ is superfluous.")

            if warn_multiple_definitions and nodes:
                violations += 1
                print(f"{filename}:{node.lineno}: Multiple __all__ found.")
                for n in nodes:
                    print(f"{filename}:{n.lineno}: additional __all__.")

            if not isinstance(node, Assign | AnnAssign):
                raise TypeError("Expected __all__ to be an assignment.")

            if warn_location and not is_at_top(node, module=tree):
                violations += 1
                print(f"{filename}:{node.lineno}: __all__ is not at the top.")

            # content based checks

            if warn_annotated and isinstance(node, AnnAssign):
                violations += 1
                print(f"{filename}:{node.lineno}: __all__ is annotated.")

            if warn_non_literal and not is_literal_list(node.value):
                violations += 1
                print(f"{filename}:{node.lineno}: __all__ is not a literal list.")

            match node.value:
                case List(elts=elts):
                    keys = [
                        e.value
                        for e in elts
                        if (isinstance(e, Constant) and isinstance(e.value, str))
                    ]
                case _:
                    keys = []

            if warn_duplicate_keys and (dup_keys := get_duplicate_keys(keys)):
                violations += 1
                print(f"{filename}:{node.lineno}: __all__ has duplicate {dup_keys=}.")

            if warn_not_identifier and (invalid_keys := get_non_identifier_keys(keys)):
                violations += 1
                print(
                    f"{filename}:{node.lineno}: "
                    f"__all__ contains non-identifier {invalid_keys=}."
                )

            if warn_private_export and (private_keys := get_private_keys(keys)):
                violations += 1
                print(
                    f"{filename}:{node.lineno}: "
                    f"__all__ contains private export {private_keys=}."
                )

    return violations


def main(argv: Sequence[str] | None = None) -> None:
    r"""Main program."""
    parser = argparse.ArgumentParser(
        description="Check that __all__ exists.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument(
        "files",
        nargs="+",
        type=str,
        help="One or multiple files, folders or file patterns.",
    )
    parser.add_argument(
        "--warn-missing",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Warn if __all__ is missing.",
    )
    parser.add_argument(
        "--allow-missing-empty",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Allow missing __all__ if files is essentially empty.",
    )
    parser.add_argument(
        "--warn-non-literal",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Check that __all__ is a literal list of strings.",
    )
    parser.add_argument(
        "--warn-not-identifier",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Warn if __all__ contains a value that is not a valid identifier.",
    )
    parser.add_argument(
        "--warn-private-export",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Warn if __all__ exports a private identifier.",
    )
    parser.add_argument(
        "--warn-annotated",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Warn if __all__ is annotated.",
    )
    parser.add_argument(
        "--warn-location",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Warn if __all__ is not at the top of the file.",
    )
    parser.add_argument(
        "--warn-superfluous",
        action=argparse.BooleanOptionalAction,
        default=False,
        help="Warn if __all__ is superfluous.",
    )
    parser.add_argument(
        "--warn-multiple-definitions",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Warn if multiple __all__ definitions are present.",
    )
    parser.add_argument(
        "--warn-duplicate-keys",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Warn if __all__ contains the same key twice.",
    )
    parser.add_argument(
        "--ignore-executables",
        action=argparse.BooleanOptionalAction,
        default=False,
        help=(
            "Allow missing __all__ in executable files "
            '(on Windows checks for the presence of `if __name__ == "__main__"`).'
        ),
    )
    parser.add_argument(
        "--debug",
        action=argparse.BooleanOptionalAction,
        default=False,
        help="Print debug information.",
    )
    args = parser.parse_args(argv)

    if args.debug:
        logging.basicConfig(stream=sys.stdout, level=logging.DEBUG)
        __logger__.debug("args: %s", vars(args))

    git_root = get_git_root()

    # apply script to all files
    violations = 0
    for file in get_python_files(args.files):
        __logger__.debug('Checking "%s:0"', file)
        try:
            violations += check_file(
                file,
                filename=str(file.relative_to(git_root)),
                allow_missing_empty=args.allow_missing_empty,
                warn_annotated=args.warn_annotated,
                warn_duplicate_keys=args.warn_duplicate_keys,
                warn_location=args.warn_location,
                warn_missing=args.warn_missing,
                warn_multiple_definitions=args.warn_multiple_definitions,
                warn_not_identifier=args.warn_not_identifier,
                warn_non_literal=args.warn_non_literal,
                warn_private_export=args.warn_private_export,
                warn_superfluous=args.warn_superfluous,
                ignore_executables=args.ignore_executables,
            )
        except Exception as exc:
            exc.add_note(f"{file!s}:0 Checking file failed!")
            raise

    if violations:
        print(f"{'-' * 79}\nFound {violations} violations.")
        raise SystemExit(1)


if __name__ == "__main__":
    main()
