r"""Check for clean interface.

By this, we mean that when a module is imported the `dir(mymodule)` should contain
only things listed in `mymodule.__all__`, with a few exceptions for convenience.
More specifically, usually a module contains a few pre-defined variables, such as
`__annotations__` or `__loader__`, which can be inspected by `dir()`.

For this purpose, we use the following defaults:

- `--check-modules`: True
- `--check-packages`: True
- `--check-private`: False
- `--ignore-imports-modules`: True
- `--ignore-imports-packages`: False
- `--ignore-imported-submodules`: False
- `--ignore-dunder-attributes`: True
- `--ignore-private-attributes`: True

That is, by default we check all modules and packages,
but ignore private modules and attributes, as well as dunder and private attributes.
Moreover, we are more lenient within modules by ignoring imported variables.
To satisfy this check, global variables that are not listed in `__all__`
should be made private or added to `__all__`.

Note:
    The modules are imported by the interpreter of the project, not by this process.
"""

__all__ = [
    "ModuleInterface",
    "check_files",
    "check_module",
    "get_imported_names",
    "get_python_files",
    "get_type_aliases",
    "get_type_variables",
    "is_class_private_var",
    "inspect_modules",
    "is_module",
    "is_package",
    "is_private_module",
    "is_private_var",
    "main",
    "should_check",
]

import argparse
import ast
import logging
import sys
from ast import AST, AnnAssign, Assign, Call, Import, ImportFrom, Name
from collections import deque
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path

from ._probes.inspect_modules import module_name_from_path
from .project_env import (
    ProjectEnvironmentError,
    add_python_argument,
    resolve_interpreter,
    run_probe,
)
from .utils import get_path_relative_to_cwd, is_dunder

__logger__ = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True, kw_only=True)
class ModuleInterface:
    r"""Describes the attributes of an imported module."""

    path: Path
    r"""The file from which the module was loaded."""
    is_package: bool
    names: frozenset[str]
    r"""The keys of `vars(module)`."""
    dir_names: frozenset[str]
    r"""The result of `dir(module)`."""
    exports: frozenset[str] | None
    r"""The contents of `__all__`, or `None` if it does not exist."""
    submodules: frozenset[str]
    r"""The names that refer to submodules of the current package."""


def is_private_module(path: Path, /) -> bool:
    r"""Checks if a module is considered private based on its file name."""
    module_name = module_name_from_path(path)
    parts = module_name.split(".")
    return any(is_private_var(part) for part in parts)


def is_private_var(s: str, /) -> bool:
    r"""Checks if variable name is considered private.

    References:
        https://stackoverflow.com/a/62865302/9318372
    """
    assert s.isidentifier(), f"{s!r} is not a valid identifier!"
    return (
        (len(s) > 1) and s.startswith("_") and not s.startswith("__")
    ) or is_class_private_var(s)


def is_class_private_var(s: str, /) -> bool:
    r"""Check if variable name is considered class-private."""
    assert s.isidentifier(), f"{s!r} is not a valid identifier!"
    return (
        (len(s) > 2)
        and s.startswith("__")
        and not s.startswith("___")
        and not s.endswith("__")
    )


def is_package(path: Path, /) -> bool:
    r"""True if the path belongs to a package."""
    return path.is_dir() or path.name == "__init__.py"


def is_module(path: Path, /) -> bool:
    r"""True if the path belongs to a non-package module."""
    return not is_package(path)


def _get_ast_names(
    tree: AST,
    /,
    *,
    imports: bool = False,
    type_variables: bool = False,
    type_aliases: bool = False,
) -> set[str]:
    r"""Collect names for the requested AST-based interface exclusions."""
    names: set[str] = set()
    queue = deque([tree])
    while queue:
        match node := queue.popleft():
            case Import(names=aliases) | ImportFrom(names=aliases) if imports:
                names.update(alias.asname or alias.name for alias in aliases)
            case Assign(
                targets=[Name(id=name)],
                value=Call(func=Name(id="TypeVar" | "ParamSpec" | "TypeVarTuple")),
            ) if type_variables:
                names.add(name)
            case (
                AnnAssign(target=Name(id=name), annotation=Name(id="TypeAlias"))
                | ast.TypeAlias(name=Name(id=name))
            ) if type_aliases:
                names.add(name)
            case ast.expr() | ast.pattern() | ast.arguments() | ast.type_param():
                # Expressions and signatures cannot contain these declarations.
                pass
            case _:
                # Traverse unfamiliar containers too, preserving ast.walk order.
                queue.extend(ast.iter_child_nodes(node))
    return names


def get_imported_names(tree: AST, /) -> set[str]:
    r"""Get all imports from AST."""
    return _get_ast_names(tree, imports=True)


def get_type_variables(tree: AST, /) -> set[str]:
    r"""Get all type variables from AST (also included `ParamSpec` and `TypeVarTuple`).

    Example: If `U = TypeVar("U", **options)`, then `U` is a type variable.
    """
    return _get_ast_names(tree, type_variables=True)


def get_type_aliases(tree: AST, /) -> set[str]:
    r"""Get all type aliases from AST.

    Examples:
        - `PathLike: TypeAlias = str | Path` (pre 3.12)
        - `type PathLike = str | Path` (post 3.12)
    """
    return _get_ast_names(tree, type_aliases=True)


def get_python_files(
    files_or_pattern: Iterable[str],
    /,
    *,
    root: Path | None = None,
    raise_notfound: bool = True,
    relative_to_root: bool = True,
) -> list[Path]:
    r"""Get all python files from the given list of files or patterns."""
    root = (Path.cwd() if root is None else root).absolute()
    files: list[Path] = []

    for file_or_pattern in files_or_pattern:
        path = Path(file_or_pattern).absolute()
        if path.exists():
            if path.is_file():
                files.append(path)
            if path.is_dir():
                files.extend(path.glob("**/*.py"))
            continue

        # else: path does not exist
        matches = list(root.glob(file_or_pattern))
        if not matches and raise_notfound:
            raise FileNotFoundError(
                f"Pattern {file_or_pattern!r} did not match any files."
            )
        files.extend(matches)

    if relative_to_root:
        files = [file.relative_to(root) for file in files]

    return files


def inspect_modules(
    files: Sequence[Path], /, *, command: Sequence[str], load_silent: bool = False
) -> Iterator[ModuleInterface]:
    r"""Import files using the given interpreter command and describe the modules.

    All files are imported by a single process.
    """
    results = run_probe(
        command,
        "inspect_modules",
        request={"files": [str(file) for file in files]},
        silent=load_silent,
    )
    for file, result in zip(files, results, strict=True):
        if result["error"] is not None:
            raise ProjectEnvironmentError(
                f"{file!s}: Importing file failed!\n{result['error']}"
            )
        exports = result["exports"]
        yield ModuleInterface(
            path=Path(result["file"]),
            is_package=result["is_package"],
            names=frozenset(result["names"]),
            dir_names=frozenset(result["dir_names"]),
            exports=None if exports is None else frozenset(exports),
            submodules=frozenset(result["submodules"]),
        )


def check_module(
    module: ModuleInterface,
    /,
    *,
    erroron_dunder_all_missing: bool,
    ignore_imported_submodules: bool,
    ignore_dunder_variables: bool,
    ignore_imported_variables_module: bool,
    ignore_imported_variables_package: bool,
    ignore_private_variables: bool,
    ignore_type_aliases: bool,
    ignore_type_variables: bool,
) -> int:
    r"""Check a single module."""
    path = get_path_relative_to_cwd(module.path)

    # consistency check
    if module.names != module.dir_names:
        print(f"{path!s}:0 module vars() does not agree with dir() ???")
        return 1

    if erroron_dunder_all_missing and module.exports is None:
        print(f"{path!s}:0 module has no __all__!")
        return 1

    # get variables
    declared_vars: frozenset[str] = module.exports or frozenset()
    exported_vars: frozenset[str] = module.names
    excluded_vars: set[str] = set()

    # Runtime __all__ remains authoritative; AST inspection only supplies exclusions.
    ignore_imports = (
        ignore_imported_variables_package
        if module.is_package
        else ignore_imported_variables_module
    )
    if ignore_imports or ignore_type_variables or ignore_type_aliases:
        tree = ast.parse(path.read_text())
        excluded_vars |= _get_ast_names(
            tree,
            imports=ignore_imports,
            type_variables=ignore_type_variables,
            type_aliases=ignore_type_aliases,
        )
    if ignore_imported_submodules:
        excluded_vars |= module.submodules
    if ignore_private_variables:
        excluded_vars |= {key for key in exported_vars if is_private_var(key)}
    if ignore_dunder_variables:
        excluded_vars |= {key for key in exported_vars if is_dunder(key)}

    undeclared_vars = exported_vars - (declared_vars | excluded_vars)
    if undeclared_vars:
        kind = "package" if module.is_package else "module"
        print(
            f"{path!s}:0 ({kind}) exports {set(undeclared_vars)!r} not listed in __all__!"
        )
        return 1

    return 0


def should_check(
    path: Path, /, *, check_modules: bool, check_packages: bool, check_private: bool
) -> bool:
    r"""Determine whether a file is selected by the given options."""
    if not path.is_file() or path.suffix != ".py":
        raise FileNotFoundError(f"{path=} is not a python file!")

    if is_private_module(path) and not check_private:
        __logger__.debug('Skipped "%s:0" - Ignoring private module!', path)
        return False
    if is_package(path) and not check_packages:
        __logger__.debug('Skipped "%s:0" - Ignoring packages!', path)
        return False
    if is_module(path) and not check_modules:
        __logger__.debug('Skipped "%s:0" - Ignoring modules!', path)
        return False
    return True


def check_files(
    files: Iterable[Path],
    /,
    *,
    command: Sequence[str],
    check_modules: bool,
    check_packages: bool,
    check_private: bool,
    erroron_dunder_all_missing: bool,
    ignore_imported_submodules: bool,
    ignore_dunder_variables: bool,
    ignore_imported_variables_module: bool,
    ignore_imported_variables_package: bool,
    ignore_private_variables: bool,
    ignore_type_aliases: bool,
    ignore_type_variables: bool,
    load_silent: bool = True,
) -> int:
    r"""Check multiple files, using the given command to start the interpreter."""
    # Filter first, skipped files must not be imported.
    selected = [
        file
        for file in files
        if should_check(
            file,
            check_modules=check_modules,
            check_packages=check_packages,
            check_private=check_private,
        )
    ]
    if not selected:
        return 0

    violations = 0
    for module in inspect_modules(selected, command=command, load_silent=load_silent):
        __logger__.debug('Checking "%s:0"', module.path)
        try:
            violations += check_module(
                module,
                erroron_dunder_all_missing=erroron_dunder_all_missing,
                ignore_imported_submodules=ignore_imported_submodules,
                ignore_imported_variables_module=ignore_imported_variables_module,
                ignore_imported_variables_package=ignore_imported_variables_package,
                ignore_dunder_variables=ignore_dunder_variables,
                ignore_private_variables=ignore_private_variables,
                ignore_type_variables=ignore_type_variables,
                ignore_type_aliases=ignore_type_aliases,
            )
        except Exception as exc:
            raise RuntimeError(f"{module.path!s}: Checking file failed!") from exc
    return violations


def main(argv: Sequence[str] | None = None) -> None:
    r"""Main program."""
    parser = argparse.ArgumentParser(
        description="Check that __all__ holds all exported variables.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument(
        "files",
        nargs="+",
        type=str,
        help="One or multiple files, folders or file patterns.",
    )
    add_python_argument(parser)
    parser.add_argument(
        "--check-modules",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Whether to check modules, otherwise only checks packages (`__init__.py`-files).",
    )
    parser.add_argument(
        "--check-packages",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Whether to check packages (`__init__.py`-files).",
    )
    parser.add_argument(
        "--check-private",
        action=argparse.BooleanOptionalAction,
        default=False,
        help="Whether to check 'private' modules/packages, i.e. files starting with a single underscore.",
    )
    parser.add_argument(
        "--erroron-dunder-all-missing",
        action=argparse.BooleanOptionalAction,
        default=False,
        help="Skip files that do not contain an __all__ attribute.",
    )
    parser.add_argument(
        "--ignore-imported-variables-module",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Ignore imported variables in (non-package) modules.",
    )
    parser.add_argument(
        "--ignore-imported-variables-package",
        action=argparse.BooleanOptionalAction,
        default=False,
        help="Ignore imported variables in packages (__init__.py).",
    )
    parser.add_argument(
        "--ignore-imported-submodules",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Ignore imported submodules in the current package.",
    )
    parser.add_argument(
        "--ignore-dunder-variables",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Ignore 'dunder' variables, i.e. attributes starting and ending in double underscores.",
    )
    parser.add_argument(
        "--ignore-private-variables",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Ignore 'private' variables, i.e. attributes starting with a single underscore.",
    )
    parser.add_argument(
        "--ignore-type-variables",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Ignore type variables.",
    )
    parser.add_argument(
        "--ignore-type-aliases",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Ignore type aliases.",
    )
    parser.add_argument(
        "--load-silent",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Load modules silently.",
    )
    # region default disabled options --------------------------------------------------
    # endregion default disabled options -----------------------------------------------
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

    # find all files
    files: list[Path] = get_python_files(args.files)

    # apply script to all files
    violations = check_files(
        files,
        command=resolve_interpreter(args.python, root=Path.cwd()),
        check_modules=args.check_modules,
        check_packages=args.check_packages,
        check_private=args.check_private,
        erroron_dunder_all_missing=args.erroron_dunder_all_missing,
        ignore_imported_submodules=args.ignore_imported_submodules,
        ignore_imported_variables_module=args.ignore_imported_variables_module,
        ignore_imported_variables_package=args.ignore_imported_variables_package,
        ignore_dunder_variables=args.ignore_dunder_variables,
        ignore_private_variables=args.ignore_private_variables,
        ignore_type_aliases=args.ignore_type_aliases,
        ignore_type_variables=args.ignore_type_variables,
        load_silent=args.load_silent,
    )

    if violations:
        print(f"{'-' * 79}\nFound {violations} violations.")
        raise SystemExit(1)


if __name__ == "__main__":
    main()
