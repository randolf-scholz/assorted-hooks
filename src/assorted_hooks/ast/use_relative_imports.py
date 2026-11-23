r"""Rewrite absolute imports into relative ones for the current package."""

__all__ = [
    "check_file",
    "fix_absolute_imports",
    "get_candidates",
    "get_package_parts",
    "main",
]

import argparse
import ast
import logging
import sys
from collections import deque
from collections.abc import Sequence
from pathlib import Path

from assorted_hooks.utils import get_git_root, get_python_files

from .ast_utils import patch_node

__logger__ = logging.getLogger(__name__)


def get_package_parts(path: str | Path, /) -> tuple[str, ...]:
    r"""Return the dotted package path for a file based on ``__init__.py`` files."""
    current = Path(path).resolve().parent
    parts: list[str] = []

    while (current / "__init__.py").exists():
        parts.append(current.name)
        current = current.parent

    return tuple(reversed(parts))


def _relative_module_for_current_package(
    module: str,
    package_parts: tuple[str, ...],
    /,
    *,
    current_module: str | None,
) -> str | None:
    r"""Return the relative module inside the current package, if any."""
    if not package_parts:
        return None

    # Dot delimiters enforce whole package-component matches.
    package = f".{'.'.join(package_parts)}."
    padded_module = f".{module}."

    # Preserve self-imports when the module name repeats the package name.
    if current_module is not None and padded_module.endswith(
        f"{package}{current_module}."
    ):
        return current_module

    # The last occurrence gives the shortest relative module path.
    _, separator, remainder = padded_module.rpartition(package)
    return remainder.removesuffix(".") if separator else None


def fix_absolute_imports(
    lines: list[str],
    nodes: list[ast.ImportFrom],
    package_parts: tuple[str, ...],
    /,
    *,
    current_module: str | None,
) -> list[str]:
    r"""Rewrite absolute imports to relative imports within the current package."""
    patched_lines = lines.copy()

    for node in sorted(nodes, key=lambda n: (n.lineno, n.col_offset), reverse=True):
        if node.module is None or node.level != 0:
            continue

        relative_module = _relative_module_for_current_package(
            node.module, package_parts, current_module=current_module
        )
        if relative_module is None:
            continue

        new_node = ast.ImportFrom(
            module=relative_module or None, names=node.names, level=1
        )
        patched_lines = patch_node(patched_lines, node, new_node)

    return patched_lines


def get_candidates(
    tree: ast.AST, package_parts: tuple[str, ...], /, *, current_module: str | None
) -> list[ast.ImportFrom]:
    r"""Return absolute imports that can be rewritten for the current package."""
    candidates = []
    queue = deque([tree])
    while queue:
        node = queue.popleft()
        match node:
            case ast.ImportFrom(level=0, module=module) if module is not None:
                if (
                    _relative_module_for_current_package(
                        module, package_parts, current_module=current_module
                    )
                    is not None
                ):
                    candidates.append(node)
            case ast.expr() | ast.pattern() | ast.arguments() | ast.type_param():
                # These subtrees cannot contain import statements.
                pass
            case _:
                # Traverse unfamiliar containers too, preserving ast.walk order.
                queue.extend(ast.iter_child_nodes(node))
    return candidates


def check_file(
    filepath: str | Path,
    /,
    *,
    filename: str | None = None,
    fix: bool = False,
) -> int:
    r"""Check or rewrite absolute imports for the current package in a file."""
    path = Path(filepath)
    if filename is None:
        filename = str(path)
    package_parts = get_package_parts(path)
    current_module = None if path.name == "__init__.py" else path.stem
    if not package_parts:
        return 0

    original = path.read_text(encoding="utf8")
    tree = ast.parse(original, filename=filename)
    candidates = get_candidates(tree, package_parts, current_module=current_module)

    if not candidates:
        return 0

    for node in candidates:
        print(
            f"{filename}:{node.lineno}:"
            " absolute import within the current package should be relative"
        )

    if not fix:
        return len(candidates)

    new_lines = fix_absolute_imports(
        original.splitlines(keepends=True),
        candidates,
        package_parts,
        current_module=current_module,
    )
    new_text = "".join(new_lines)

    if new_text == original:
        return 0

    path.write_text(new_text, encoding="utf8")

    for node in candidates:
        __logger__.info('Rewrote "%s:%s"', filename, node.lineno)

    return len(candidates)


def main(argv: Sequence[str] | None = None) -> None:
    r"""Main program."""
    parser = argparse.ArgumentParser(
        description="Rewrite absolute imports into relative ones for the current package.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument(
        "files",
        nargs="+",
        type=str,
        help="One or multiple files, folders or file patterns.",
    )
    parser.add_argument(
        "--fix",
        action=argparse.BooleanOptionalAction,
        default=False,
        help="Rewrite the affected imports in-place.",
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
    violations = 0

    for file in get_python_files(args.files):
        __logger__.debug('Checking "%s:0"', file)
        try:
            violations += check_file(
                file,
                filename=str(file.relative_to(git_root)),
                fix=args.fix,
            )
        except Exception as exc:
            raise RuntimeError(f"{file!s}: Rewriting file failed!") from exc

    if violations:
        action = "Rewrote" if args.fix else "Found"
        subject = f"{violations} imports." if args.fix else f"{violations} violations."
        print(f"{'-' * 79}\n{action} {subject}")
        raise SystemExit(1)


if __name__ == "__main__":
    main()
