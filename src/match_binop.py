r"""Find multiline binary operations, Boolean operations, and comparisons."""

__all__ = [
    "match_binop",
    "is_binop_with_literal_or_comprehension",
    "check_file",
    "main",
]

import ast
from argparse import ArgumentParser
from ast import (
    AST,
    AnnAssign,
    Assign,
    AugAssign,
    BinOp,
    BoolOp,
    Compare,
    Constant,
    Dict,
    DictComp,
    If,
    List,
    ListComp,
    Return,
    Set,
    SetComp,
    Tuple,
    While,
    Yield,
    YieldFrom,
)
from pathlib import Path


def match_binop(node: AST, /) -> BinOp | BoolOp | Compare | None:
    r"""Return the root operator expression from a supported value or condition."""
    match node:
        case (
            Assign(value=binop)
            | AnnAssign(value=binop)
            | AugAssign(value=binop)
            | If(test=binop)
            | Return(value=binop)
            | While(test=binop)
            | Yield(value=binop)
            | YieldFrom(value=binop)
        ) if isinstance(binop, (BinOp, BoolOp, Compare)):
            return binop
        case _:
            return None


def is_binop_with_literal_or_comprehension(node: AST, /) -> bool:
    # possibly include ast.NAME as well.
    LITERALS = (Constant, ListComp, SetComp, DictComp, List, Set, Dict, Tuple)

    match node:
        case (
            BinOp(left=left, right=right)
            | BoolOp(values=[left, *_, right])
            | Compare(left=left, comparators=[*_, right])
        ):
            return isinstance(left, LITERALS) or isinstance(right, LITERALS)

        case _:
            raise TypeError


def check_file(path: Path, /) -> None:
    r"""Report multiline operators whose first operand starts on the statement line."""
    text = path.read_text(encoding="utf-8")
    tree = ast.parse(text, filename=path)
    source_lines = text.split("\n")

    for node in ast.walk(tree):
        if (
            isinstance(node, ast.stmt)
            and (binop := match_binop(node)) is not None
            # check that the binop is multiline
            and binop.end_lineno is not None
            and binop.lineno < binop.end_lineno
            # check that the first operand starts on the statement line
            and (binop.values[0] if isinstance(binop, BoolOp) else binop.left).lineno
            == node.lineno
            # optional: exclude binops with literals or comprehensions
            and not is_binop_with_literal_or_comprehension(binop)
        ):
            line = node.lineno
            column = node.col_offset + 1
            first_line = source_lines[line - 1]
            print(f"{path}:{line}:{column}: {first_line}")


def main() -> None:
    r"""Scan source files and directories passed on the command line."""
    parser = ArgumentParser(description=__doc__)
    parser.add_argument(
        "paths",
        nargs="+",
        metavar="PATH",
        help="Python file or directory to scan recursively for .py files",
        type=Path,
    )
    args = parser.parse_args()
    for path in args.paths:
        for filepath in path.rglob("*.py") if path.is_dir() else [path]:
            if filepath.is_file():
                check_file(filepath)


if __name__ == "__main__":
    main()
