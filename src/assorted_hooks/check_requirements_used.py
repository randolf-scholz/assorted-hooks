r"""Check that declared dependencies are used in the project.

Note:
    Information about installed packages is obtained by running the interpreter
    of the target project. The project's code is only parsed, never imported.

References:
    - https://peps.python.org/pep-0503/
    - https://peps.python.org/pep-0508/
    - https://peps.python.org/pep-0621/
    - https://packaging.python.org/en/latest/specifications/
    - https://packaging.python.org/en/latest/specifications/declaring-project-metadata/#declaring-project-metadata
"""

__all__ = [
    # Types
    "ImportName",
    "PypiName",
    # Classes
    "ProjectEnvironment",
    # Functions
    "check_deps",
    "check_pyproject",
    "collect_imports",
    "get_import_names",
    "get_imports_from_ast",
    "get_local_deps",
    "get_local_modules",
    "get_name_pyproject",
    "get_packages",
    "get_packages_inverse",
    "get_pypi_names",
    "main",
    "report_problems",
    "yield_imports",
]

import argparse
import ast
import logging
import sys
import tomllib
from ast import Import, ImportFrom
from collections import defaultdict, deque
from collections.abc import Iterable, Iterator, Mapping, Sequence, Set as AbstractSet
from dataclasses import dataclass
from pathlib import Path
from typing import Any, NewType, Self

from packaging.requirements import Requirement
from packaging.utils import NormalizedName, canonicalize_name

from .project_env import add_python_argument, resolve_interpreter, run_probe
from .utils import (
    get_canonical_names,
    get_dev_requirements_from_pyproject,
    get_requirements_from_pyproject,
)

__logger__ = logging.getLogger(__name__)

ImportName = NewType("ImportName", NormalizedName)
r"""A type hint for the normalized name of a top-level module."""
PypiName = NewType("PypiName", NormalizedName)
r"""A type hint for the normalized name of a PyPI package."""


def get_import_names(names: Iterable[str], /) -> frozenset[ImportName]:
    r"""Normalize the names of modules."""
    return frozenset(ImportName(canonicalize_name(name)) for name in names)


def get_pypi_names(reqs: Iterable[str | Requirement], /) -> frozenset[PypiName]:
    r"""Get the normalized names of packages."""
    return frozenset(PypiName(name) for name in get_canonical_names(reqs))


def get_packages(
    packages: Mapping[str, Sequence[str]], /
) -> frozendict[ImportName, frozenset[PypiName]]:
    r"""Map module names to the packages that provide them."""
    return frozendict({
        ImportName(canonicalize_name(module)): get_pypi_names(dists)
        for module, dists in packages.items()
    })


def get_packages_inverse(
    packages: Mapping[str, Sequence[str]], /
) -> frozendict[PypiName, frozenset[ImportName]]:
    r"""Map package names to the modules they provide."""
    modules: dict[PypiName, set[ImportName]] = defaultdict(set)
    for module, dists in packages.items():
        for dist in get_pypi_names(dists):
            modules[dist].add(ImportName(canonicalize_name(module)))
    return frozendict({dist: frozenset(names) for dist, names in modules.items()})


@dataclass(frozen=True, slots=True, kw_only=True)
class ProjectEnvironment:
    r"""Describes the packages that are available to the project."""

    stdlib: frozenset[str]
    r"""The names of all standard library modules."""
    pypi_names: frozendict[ImportName, frozenset[PypiName]]
    r"""Maps module names to the packages that provide them."""
    import_names: frozendict[PypiName, frozenset[ImportName]]
    r"""Maps package names to the modules they provide."""

    @classmethod
    def from_command(cls, command: Sequence[str], /) -> Self:
        r"""Query the environment of the given interpreter command."""
        response = run_probe(command, "inspect_environment")
        return cls(
            stdlib=frozenset(response["stdlib"]),
            pypi_names=get_packages(response["packages"]),
            import_names=get_packages_inverse(response["packages"]),
        )


def yield_imports(tree: ast.AST, /) -> Iterator[str]:
    r"""Yield all imports from the tree."""
    queue = deque([tree])
    while queue:
        match node := queue.popleft():
            case Import(names=aliases):
                yield from (alias.name for alias in aliases)
            case ImportFrom(level=0, module=str(module)):
                yield module
            case ast.expr() | ast.pattern() | ast.arguments():
                # Imports cannot occur in expressions, patterns, or signatures.
                pass
            case _:
                # Traverse unfamiliar containers too, preserving ast.walk order.
                queue.extend(ast.iter_child_nodes(node))


def get_imports_from_ast(
    tree: ast.AST, /, *, ignore_private: bool = True
) -> frozenset[str]:
    r"""Extract the names of all imported top-level modules."""
    names = {name.split(".")[0] for name in yield_imports(tree)}
    return frozenset(
        name for name in names if not (ignore_private and name.startswith("_"))
    )


def collect_imports(
    path: str | Path, /, *, excluded: AbstractSet[str] = frozenset()
) -> frozenset[str]:
    r"""Collect the top-level modules imported by the files in the given path.

    Files are skipped if any part of their path is excluded.
    """
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"Invalid path: {path}")

    files = [path] if path.is_file() else path.rglob("*.py")
    return frozenset().union(
        *(
            get_imports_from_ast(ast.parse(file.read_bytes(), filename=str(file)))
            for file in files
            if excluded.isdisjoint(file.parts)
        )
    )


def get_local_modules(module_dir: str | Path, /) -> frozenset[str]:
    r"""Get the names of the top-level modules in the given directory.

    If the directory is itself a package, only the package is a top-level module.
    """
    path = Path(module_dir)
    if (path / "__init__.py").is_file():
        return frozenset({path.resolve().name})
    return frozenset({
        *(file.stem for file in path.glob("*.py")),
        *(file.parent.name for file in path.glob("*/__init__.py")),
    })


def get_name_pyproject(config: dict, /) -> str:
    r"""Get the name of the project from pyproject.toml."""
    match config.get("project", {}).get("name"):
        case str(name):
            return name
        case _:
            raise ValueError("No project name found in [project].")


def _lookup[K, V](mapping: Mapping[K, AbstractSet[V]], keys: Iterable[K], /) -> set[V]:
    r"""Combine the values of all given keys, ignoring missing keys."""
    # NOTE: pyrefly does not support unpacking in comprehensions (PEP 798) yet.
    return {*mapping.get(key, ()) for key in keys}  # pyrefly: ignore[bad-return, invalid-annotation]


def check_deps(
    *,
    env: ProjectEnvironment,
    imported_deps: frozenset[ImportName],
    declared_deps: frozenset[PypiName],
    local_deps: frozenset[Any],
    known_undeclared_deps: frozenset[Any],
    known_unimported_deps: frozenset[Any],
    # flags
    error_on_undeclared_deps: bool = True,
    error_on_unimported_deps: bool = True,
    error_on_unknown_imported: bool = True,
    error_on_unknown_declared: bool = True,
) -> dict[str, AbstractSet[str]]:
    r"""Compare the imported dependencies with the declared dependencies.

    Args:
        env: The environment of the project.
        imported_deps: The imported dependencies.
        declared_deps: The declared dependencies.
        local_deps: The modules that belong to the project itself.
        known_undeclared_deps: Dependencies to exclude from the imported dependencies.
        known_unimported_deps: Dependencies to exclude from the declared dependencies.
        error_on_undeclared_deps: Report imported, but undeclared dependencies.
        error_on_unimported_deps: Report declared, but unimported dependencies.
        error_on_unknown_imported: Report imported dependencies that are not installed.
        error_on_unknown_declared: Report declared dependencies that are not installed.

    Returns:
        The names of the offending dependencies for each kind of problem.
    """
    # Exclusions can be given as the name of either the module or the package.
    imported = imported_deps - {
        *(known_undeclared_deps & env.pypi_names.keys()),
        *_lookup(env.import_names, known_undeclared_deps),
    }
    declared = declared_deps - {
        *(known_unimported_deps & env.import_names.keys()),
        *_lookup(env.pypi_names, known_unimported_deps),
    }
    # NOTE: multiple packages can provide the same module, and vice versa.
    imported_packages = _lookup(env.pypi_names, imported)
    declared_modules = _lookup(env.import_names, declared)

    __logger__.debug(
        f"\n\tlocal:             {sorted(local_deps)}"
        f"\n\timported:          {sorted(imported)}"
        f"\n\timported packages: {sorted(imported_packages)}"
        f"\n\tdeclared:          {sorted(declared)}"
        f"\n\tdeclared modules:  {sorted(declared_modules)}"
        f"\n\tknown undeclared:  {sorted(known_undeclared_deps)}"
        f"\n\tknown unimported:  {sorted(known_unimported_deps)}"
    )

    problems: dict[str, AbstractSet[str]] = {}
    if error_on_undeclared_deps:
        problems["undeclared dependencies"] = imported - declared_modules - local_deps
    if error_on_unimported_deps:
        problems["unused dependencies"] = declared - imported_packages - local_deps
    if error_on_unknown_imported:
        problems["unknown imports"] = imported - env.pypi_names.keys() - local_deps
    if error_on_unknown_declared:
        problems["unknown declarations"] = (
            declared - env.import_names.keys() - local_deps
        )
    return problems


def get_local_deps(config: dict, /) -> frozenset[NormalizedName]:
    r"""Get the local dependencies from pyproject.toml.

    If `import-names` or `import-namespaces` is defined, these are used,
    otherwise the project name is used.

    References:
        PEP 794 – Import Name Metadata: https://peps.python.org/pep-0794/
    """
    project = config.get("project", {})
    for key in ("import-names", "import-namespaces"):
        if (names := project.get(key)) is not None:
            assert isinstance(names, list), f"Expected {key!r} to be a list."
            # Names can be marked as private, for example "_module; private".
            return get_canonical_names(name.split(";")[0].strip() for name in names)
    return get_canonical_names([get_name_pyproject(config)])


def report_problems(problems: Mapping[str, AbstractSet[str]], /) -> int:
    r"""Print all problems and return the number of violations."""
    violations = 0
    for kind, names in problems.items():
        if names:
            violations += 1
            print(f"Detected {kind}: {sorted(names)}")
    return violations


def check_pyproject(
    pyproject_file: str | Path,
    /,
    *,
    command: Sequence[str],
    module_dir: str = "src/",
    tests_dir: str | None = "tests/",
    exclude: Sequence[str] = (),
    known_unimported: Sequence[str] = (),
    known_unimported_test: Sequence[str] = (),
    known_undeclared: Sequence[str] = (),
    known_undeclared_test: Sequence[str] = (),
    error_on_superfluous_test_deps: bool = True,
    error_on_undeclared_deps: bool = True,
    error_on_undeclared_test_deps: bool = True,
    error_on_unimported_deps: bool = True,
    error_on_unimported_test_deps: bool = False,
    error_on_unknown_imported: bool = True,
    error_on_unknown_declared: bool = True,
    error_on_unknown_test_imported: bool = True,
    error_on_unknown_test_declared: bool = True,
) -> int:
    r"""Check a single file.

    The command must start the interpreter of the project, see `resolve_interpreter`.
    """
    if not Path(module_dir).is_dir():
        raise FileNotFoundError(f"{module_dir} is not a directory.")
    if not (tests_dir is None or Path(tests_dir).is_dir()):
        raise FileNotFoundError(f"{tests_dir} is not a directory.")

    with open(pyproject_file, "rb") as file:
        config = tomllib.load(file)

    project_name = canonicalize_name(get_name_pyproject(config))
    testdir_name = canonicalize_name(Path(tests_dir).stem) if tests_dir else None
    env = ProjectEnvironment.from_command(command)

    # check project dependencies -------------------------------------------------------
    __logger__.debug("----- Checking MODULE DIR %s -----", module_dir)

    excluded_subdirs = set() if testdir_name is None else {testdir_name}
    module_imports = collect_imports(module_dir, excluded=excluded_subdirs)
    imported_deps = get_import_names(module_imports - env.stdlib)
    declared_deps = get_pypi_names(get_requirements_from_pyproject(config))
    local_deps = get_local_deps(config) | get_import_names(
        get_local_modules(module_dir)
    )
    known_undeclared_deps = get_canonical_names([*exclude, *known_undeclared])
    known_unimported_deps = get_canonical_names([*exclude, *known_unimported])

    problems = check_deps(
        env=env,
        imported_deps=imported_deps,
        declared_deps=declared_deps,
        local_deps=local_deps,
        known_undeclared_deps=known_undeclared_deps,
        known_unimported_deps=known_unimported_deps,
        # flags
        error_on_undeclared_deps=error_on_undeclared_deps,
        error_on_unimported_deps=error_on_unimported_deps,
        error_on_unknown_imported=error_on_unknown_imported,
        error_on_unknown_declared=error_on_unknown_declared,
    )
    violations = report_problems(problems)

    # check test dependencies ----------------------------------------------------------
    if tests_dir is None:
        return violations

    __logger__.debug("----- Checking TEST DIR %s -----", testdir_name)

    imported_test_deps = get_import_names(collect_imports(tests_dir) - env.stdlib)
    declared_test_deps = get_pypi_names(
        get_dev_requirements_from_pyproject(config, "test")
    )

    # check for superfluous test dependencies
    if error_on_superfluous_test_deps:
        superfluous = (declared_test_deps & declared_deps) - {project_name}
        violations += report_problems({"superfluous dependencies": superfluous})

    # NOTE: tests can also use the dependencies of the project.
    test_problems = check_deps(
        env=env,
        imported_deps=imported_test_deps | imported_deps,
        declared_deps=declared_test_deps | declared_deps,
        local_deps=local_deps | excluded_subdirs,
        known_undeclared_deps=known_undeclared_deps
        | get_canonical_names(known_undeclared_test),
        known_unimported_deps=known_unimported_deps
        | get_canonical_names(known_unimported_test),
        # flags
        error_on_undeclared_deps=error_on_undeclared_test_deps,
        error_on_unimported_deps=error_on_unimported_test_deps,
        error_on_unknown_imported=error_on_unknown_test_imported,
        error_on_unknown_declared=error_on_unknown_test_declared,
    )
    # Do not repeat the problems that were already reported for the project.
    return violations + report_problems({
        kind: names - problems.get(kind, frozenset())
        for kind, names in test_problems.items()
    })


def main(argv: Sequence[str] | None = None) -> None:
    r"""Print the third-party dependencies of a module."""
    parser = argparse.ArgumentParser(
        description="Print the third-party dependencies of a module.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument(
        "pyproject_file",
        nargs="?",
        default="pyproject.toml",
        type=str,
        help="The path to the pyproject.toml file.",
    )
    add_python_argument(parser)
    parser.add_argument(
        "--module-dir",
        default="src/",
        type=str,
        help="The folder of the module to check.",
    )
    parser.add_argument(
        "--tests-dir",
        default="tests/",
        type=str,
        help="The path to the test directories.",
    )
    parser.add_argument(
        "--exclude",
        nargs="*",
        default=[],
        type=str,
        help="List of dependencies to exclude no matter what.",
    )
    parser.add_argument(
        "--known-unimported",
        default=[],
        nargs="*",
        type=str,
        help="List of used project dependencies to ignore.",
    )
    parser.add_argument(
        "--known-unimported-test",
        default=[],
        nargs="*",
        type=str,
        help="List of used test dependencies to ignore.",
    )
    parser.add_argument(
        "--known-undeclared",
        default=[],
        nargs="*",
        type=str,
        help="List of undeclared project dependencies to ignore.",
    )
    parser.add_argument(
        "--known-undeclared-test",
        default=[],
        nargs="*",
        type=str,
        help="List of undeclared test dependencies to ignore.",
    )
    # flags ----------------------------------------------------------------------------
    parser.add_argument(
        "--error-on-undeclared-deps",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Raise error if project dependency is undeclared.",
    )
    parser.add_argument(
        "--error-on-undeclared-test-deps",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Raise error if test dependency is undeclared.",
    )
    parser.add_argument(
        "--error-on-unimported-deps",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Raise error if project dependency is unused.",
    )
    parser.add_argument(
        "--error-on-unimported-test-deps",
        action=argparse.BooleanOptionalAction,
        default=False,
        help="Raise error if test dependency is unused.",
    )
    parser.add_argument(
        "--error-on-unknown-imported",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Raise error if imported project dependency is missing (not installed).",
    )
    parser.add_argument(
        "--error-on-unknown-test-imported",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Raise error if imported test dependency is missing (not installed).",
    )
    parser.add_argument(
        "--error-on-unknown-declared",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Raise error if declared project dependency is missing (not installed).",
    )
    parser.add_argument(
        "--error-on-unknown-test-declared",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Raise error if declared test dependency is not missing (not installed).",
    )
    # other
    parser.add_argument(
        "--error-on-superfluous-test-deps",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Raise error if test dependency is superfluous.",
    )
    parser.add_argument(
        "--debug",
        action=argparse.BooleanOptionalAction,
        default=False,
        help="Print debug information.",
    )
    parser.add_argument(
        "--silent",
        action=argparse.BooleanOptionalAction,
        default=False,
        help="Deprecated, has no effect: modules are no longer loaded.",
    )
    args = parser.parse_args(argv)

    if args.debug:
        logging.basicConfig(
            stream=sys.stdout, level=logging.DEBUG, format="%(message)s"
        )

    try:
        violations = check_pyproject(
            args.pyproject_file,
            command=resolve_interpreter(
                args.python, root=Path(args.pyproject_file).parent
            ),
            module_dir=args.module_dir,
            tests_dir=args.tests_dir,
            exclude=args.exclude,
            known_unimported=args.known_unimported,
            known_unimported_test=args.known_unimported_test,
            known_undeclared=args.known_undeclared,
            known_undeclared_test=args.known_undeclared_test,
            # error selection
            error_on_unimported_deps=args.error_on_unimported_deps,
            error_on_unimported_test_deps=args.error_on_unimported_test_deps,
            error_on_undeclared_deps=args.error_on_undeclared_deps,
            error_on_undeclared_test_deps=args.error_on_undeclared_test_deps,
            error_on_unknown_imported=args.error_on_unknown_imported,
            error_on_unknown_declared=args.error_on_unknown_declared,
            error_on_unknown_test_imported=args.error_on_unknown_test_imported,
            error_on_unknown_test_declared=args.error_on_unknown_test_declared,
            # debug
            error_on_superfluous_test_deps=args.error_on_superfluous_test_deps,
        )
    except Exception as exc:
        exc.add_note(f"Checking file {args.pyproject_file!s} failed!")
        raise

    if violations:
        print(f"{'-' * 79}\nFound {violations} violations.")
        raise SystemExit(1)


if __name__ == "__main__":
    main()
