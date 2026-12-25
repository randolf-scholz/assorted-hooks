#!/usr/bin/env python
r"""Checks for function signatures.

1. Checks that arguments before `*args` are positional-only.
2. Checks that functions do not have too many positional arguments.
3. Checks that `__dunder__` methods use positional-only arguments.

In methods, `self` and `cls` are treated as if they were positional-only.

`__post_init__` is never checked, since dataclasses pass `InitVar` values positionally.
Its signature is best validated by type checkers.

Rationale:

1. Given `def foo(x, *args)`, one cannot use `x` as a keyword argument together with `*args`.
   For instance, `foo(1, 2, 3, x=4)` raises
   `TypeError: foo() got multiple values for argument 'x'`
2. Too many positional arguments can lead to confusion and make the code less readable.
   Use keyword-only arguments instead.
3. Python passes arguments to most dunder methods by position. Parameter names often
   differ between implementations, so callers should not rely on them.
"""

__all__ = [
    # Classes
    "Options",
    # Functions
    "check_file",
    "fix_dunder_positional_only",
    "main",
]

import ast
import logging
import sys
from collections.abc import Iterator, Sequence
from copy import copy
from pathlib import Path

from assorted_hooks.parser import arg, cli_options, parse_args
from assorted_hooks.utils import get_python_files, is_dunder, is_private

from .ast_utils import (
    Func,
    FunctionCTX,
    get_imported_symbols,
    has_typing_decorator,
    is_decorated_with,
    is_staticmethod,
    patch_node,
    yield_overloads_and_context,
)

__logger__ = logging.getLogger(__name__)

_DUNDER_BLACKLIST: frozenset[str] = frozenset({
    "__init__",
    "__new__",
    "__call__",
    "__init_subclass__",
    "__prepare__",
    "__replace__",
    # third-party protocols
    "__array__",  # numpy
    "__dataframe__",  # dataframe interchange protocol
})
r"""Dunder methods that need not use positional-only arguments."""

# Dataclasses pass InitVar values positionally to __post_init__.
_ALWAYS_IGNORED: frozenset[str] = frozenset({"__post_init__"})
r"""Functions that are never checked."""


def _yield_signatures_to_check(
    tree: ast.Module, options: Options, /
) -> Iterator[FunctionCTX]:
    r"""Yield signatures from overload groups that are eligible for checking."""
    imported_symbols = get_imported_symbols(tree)

    for group in yield_overloads_and_context(tree, imported_symbols=imported_symbols):
        members = (
            group.overloads
            if group.implementation is None
            else [*group.overloads, group.implementation]
        )
        if options.exclude_overrides and any(
            has_typing_decorator(func, "override", imported_symbols) for func in members
        ):
            continue
        for func in members:
            if not options.ignore_overloads or func is group.implementation:
                yield FunctionCTX(func, context=group.context)


def fix_dunder_positional_only(lines: list[str], nodes: list[Func], /) -> list[str]:
    patched_lines = lines.copy()

    for fn in sorted(
        nodes,
        key=lambda n: (n.lineno, n.col_offset),
        reverse=True,
    ):
        # Only the argument lists change; annotations and function bodies are untouched.
        new_args = copy(fn.args)
        new_args.posonlyargs = fn.args.posonlyargs + fn.args.args
        new_args.args = []
        patched_lines = patch_node(patched_lines, fn.args, new_args)
    return patched_lines


def check_file(
    filepath: str | Path,
    /,
    *,
    options: Options,
) -> int:
    r"""Check a Python file for function signature violations."""
    # Get the AST
    violations = 0
    path = Path(filepath)
    # get file name relative to the current working directory
    filename = str(
        path if not path.is_relative_to(Path.cwd()) else path.relative_to(Path.cwd())
    )

    text = path.read_text(encoding="utf8")
    tree = ast.parse(text, filename=filename)
    fixable_dunders = []

    def is_ignorable(func: Func, /) -> bool:
        r"""Checks if the func can be ignored."""
        return (
            func.name in _ALWAYS_IGNORED
            or func.name in options.exclude_names
            or any(is_decorated_with(func, name) for name in options.exclude_decorators)
            or (options.ignore_private and is_private(func.name))
        )

    for fn_ctx in _yield_signatures_to_check(tree, options):
        node = fn_ctx.node
        kind = fn_ctx.kind
        fn_repr = f"{kind.value} {node.name!r}"
        if is_ignorable(node):
            continue
        match kind:
            case "function":
                pk_args = node.args.args
                po_args = node.args.posonlyargs
            case "method":
                pk_args = (
                    node.args.args
                    if (is_staticmethod(node) or node.args.posonlyargs)
                    else node.args.args[1:]  # exclude self/cls
                )
                po_args = (
                    node.args.posonlyargs
                    if is_staticmethod(node)
                    else node.args.posonlyargs[1:]  # exclude self/cls
                )
            case _:
                raise TypeError(f"Unknown function kind: {fn_repr}")

        if pk_args and (node.args.vararg is not None):
            violations += 1
            print(
                f"{filename}:{node.lineno}:"
                f" Arguments before *args should be positional-only in {fn_repr}"
            )
        if len(po_args) + len(pk_args) > options.max_positional_args:
            violations += 1
            print(
                f"{filename}:{node.lineno}: Too many positional arguments in {fn_repr}"
                f" (max {options.max_positional_args})"
            )
        if (
            options.check_dunder_positional_only
            and is_dunder(node.name)
            and pk_args  # does not include self/cls
            and node.name not in _DUNDER_BLACKLIST
        ):
            violations += 1
            print(
                f"{filename}:{node.lineno}: Dunder method {node.name!r} should use"
                " positional-only arguments."
            )
            fixable_dunders.append(node)

    if options.fix and fixable_dunders:
        original = text.splitlines(keepends=True)
        new_lines = fix_dunder_positional_only(original, fixable_dunders)
        # write back
        with open(filename, "w", encoding="utf8") as f:
            f.writelines(new_lines)

    return violations


@cli_options
class Options:
    r"""Check function signatures."""

    files: list[str] = arg(
        nargs="+",
        help="One or multiple files, folders or file patterns.",
    )
    max_positional_args: int = arg(
        default=3,
        help="Allow this many arguments that can be passed by position, not counting self/cls.",
    )
    check_dunder_positional_only: bool = arg(
        default=True,
        help=(
            "Check that dunder methods use positional-only arguments. Exceptions:"
            f" {', '.join(sorted(_DUNDER_BLACKLIST))}."
        ),
    )
    exclude_names: list[str] = arg(
        default_factory=list,
        nargs="+",
        action="extend",
        metavar="NAME",
        help="Skip functions/methods with these names. Use -- before trailing files.",
    )
    exclude_decorators: list[str] = arg(
        default_factory=list,
        nargs="+",
        action="extend",
        metavar="NAME",
        help="Skip functions/methods with any of these decorators. Use -- before trailing files.",
    )
    ignore_overloads: bool = arg(
        default=False,
        help="Skip functions/methods that are decorated with @overload.",
    )
    exclude_overrides: bool = arg(
        default=True,
        help=(
            "Skip functions/methods marked with typing.override or typing_extensions.override, "
            "including their overloads."
        ),
    )
    ignore_private: bool = arg(
        default=True,
        help="Skip private functions/methods (e.g. _method).",
    )
    fix: bool = arg(
        default=False,
        help="Make the arguments of dunder methods positional-only.",
    )
    debug: bool = arg(
        default=False,
        help="Print debug information.",
    )


def main(argv: Sequence[str] | None = None) -> None:
    r"""Main program."""
    options = parse_args(Options, argv, allow_abbrev=False)

    if options.debug:
        logging.basicConfig(stream=sys.stdout, level=logging.DEBUG)
    __logger__.debug("args: %s", options)

    violations = 0
    exceptions: dict[Path, Exception] = {}
    for file in get_python_files(options.files):
        __logger__.debug('Checking "%s:0"', file)
        try:
            violations += check_file(file, options=options)
        except Exception as exc:
            exceptions[file] = exc

    print(f"{'-' * 79}\nFound {violations} violations.")
    if exceptions:
        details = "\n".join(f"{file}: {exc}" for file, exc in exceptions.items())
        msg = f"{'-' * 79}\nChecking the following files failed!\n{details}"
        raise ExceptionGroup(msg, list(exceptions.values()))

    if violations:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
