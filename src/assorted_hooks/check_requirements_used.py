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
    "GroupedImports",
    "ProjectEnvironment",
    "ResolvedDependencies",
    # Functions
    "check_deps",
    "check_pyproject",
    "collect_imports",
    "get_import_names",
    "get_imports_from_ast",
    "get_local_deps",
    "get_name_pyproject",
    "get_packages",
    "get_packages_inverse",
    "get_pypi_names",
    "main",
    "resolve_dependencies",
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
from typing import Any, NamedTuple, NewType, Self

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
    origins: frozendict[str, Path]
    r"""Maps module names to the directory containing the module's file, if known."""

    @classmethod
    def from_command(
        cls, command: Sequence[str], /, *, modules: AbstractSet[str]
    ) -> Self:
        r"""Query the environment of the given interpreter command.

        Args:
            command: The command that starts the interpreter.
            modules: Names of the modules whose origin should be determined.
        """
        response = run_probe(
            command, "inspect_environment", request={"modules": sorted(modules)}
        )
        return cls(
            stdlib=frozenset(response["stdlib"]),
            pypi_names=get_packages(response["packages"]),
            import_names=get_packages_inverse(response["packages"]),
            origins=frozendict({
                name: Path(origin)
                for name, origin in response["origins"].items()
                if origin is not None
            }),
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
) -> dict[Path, frozenset[str]]:
    r"""Collect the imported top-level modules of each file in the given path.

    Files are skipped if any part of their path is excluded.
    """
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"Invalid path: {path}")

    files = [path] if path.is_file() else path.rglob("*.py")
    return {
        file: get_imports_from_ast(ast.parse(file.read_bytes(), filename=str(file)))
        for file in files
        if excluded.isdisjoint(file.parts)
    }


@dataclass(frozen=True, slots=True, kw_only=True)
class GroupedImports:
    r"""Imported top-level modules, grouped by type.

    A module is considered first-party, if the directory containing it
    is a parent directory of the file that imports it.
    """

    first_party: frozenset[str]
    third_party: frozenset[str]
    stdlib: frozenset[str]

    @classmethod
    def from_imports(
        cls, imports: Mapping[Path, AbstractSet[str]], /, *, env: ProjectEnvironment
    ) -> Self:
        r"""Group the imports of multiple files."""
        first_party: set[str] = set()
        third_party: set[str] = set()
        stdlib: set[str] = set()

        for file, names in imports.items():
            for name in names:
                if name in env.stdlib:
                    stdlib.add(name)
                elif (origin := env.origins.get(name)) and file.is_relative_to(origin):
                    first_party.add(name)
                else:
                    third_party.add(name)

        return cls(
            first_party=frozenset(first_party),
            third_party=frozenset(third_party),
            stdlib=frozenset(stdlib),
        )


def get_name_pyproject(config: dict, /) -> str:
    r"""Get the name of the project from pyproject.toml."""
    match config.get("project", {}).get("name"):
        case str(name):
            return name
        case _:
            raise ValueError("No project name found in [project].")


class ResolvedDependencies(NamedTuple):
    r"""A named tuple containing the resolved dependencies."""

    undeclared_deps: AbstractSet[ImportName]
    r"""Dependencies that are imported but not declared."""
    unimported_deps: AbstractSet[PypiName]
    r"""Dependencies that are declared but not imported."""
    imported_unknown: AbstractSet[ImportName]
    r"""Dependencies that are imported but not recognized."""
    declared_unknown: AbstractSet[PypiName]
    r"""Dependencies that are declared but not recognized."""


def _lookup[K, V](mapping: Mapping[K, AbstractSet[V]], keys: Iterable[K], /) -> set[V]:
    r"""Combine the values of all given keys, ignoring missing keys."""
    # NOTE: pyrefly does not support unpacking in comprehensions (PEP 798) yet.
    return {*mapping.get(key, ()) for key in keys}  # pyrefly: ignore[bad-return, invalid-annotation]


def resolve_dependencies(
    *,
    env: ProjectEnvironment,
    # Note: use frozenset to ensure immutability.
    imported_deps: frozenset[ImportName],
    declared_deps: frozenset[PypiName],
    excluded_deps: frozenset[Any],
    local_deps: frozenset[Any],
    known_unimported_deps: frozenset[PypiName],  # PyPIName
    known_undeclared_deps: frozenset[ImportName],  # ImportName
) -> ResolvedDependencies:
    r"""Check the dependencies of a module.

    Args:
        env: The environment of the project.
        imported_deps: The imported dependencies.
        declared_deps: The declared dependencies.
        excluded_deps: Dependencies to exclude, no matter what.
        local_deps: The local dependencies.
        known_unimported_deps: Dependencies to exclude from the declared dependencies.
        known_undeclared_deps: Dependencies to exclude from the imported dependencies.
    """
    __logger__.debug(
        f"\nResolving:"
        f"\n\timported_deps={sorted(imported_deps)}"
        f"\n\tdeclared_deps={sorted(declared_deps)}"
        f"\n\texcluded_deps={sorted(excluded_deps)}"
        f"\n\tlocal_deps={sorted(local_deps)}"
        f"\n\tknown_unimported_deps={sorted(known_unimported_deps)}"
        f"\n\tknown_undeclared_deps={sorted(known_undeclared_deps)}"
    )

    # parse the exclusions
    excluded_imports: frozenset[Any] = excluded_deps | known_undeclared_deps
    excluded_declarations: frozenset[Any] = excluded_deps | known_unimported_deps
    imported_excluded: set[ImportName] = {
        *(excluded_imports & env.pypi_names.keys()),
        *_lookup(env.import_names, excluded_imports),
    }
    declared_excluded: set[PypiName] = {
        *(excluded_declarations & env.import_names.keys()),
        *_lookup(env.pypi_names, excluded_declarations),
    }
    # map the imported dependencies to their pip-package names
    declared: frozenset[PypiName] = declared_deps - declared_excluded
    imported: frozenset[ImportName] = imported_deps - imported_excluded
    local: frozenset[Any] = local_deps

    imported_known = imported & env.pypi_names.keys()
    declared_known = declared & env.import_names.keys()

    imported_unknown = imported - (imported_known | local)
    declared_unknown = declared - (declared_known | local)

    # NOTE: one name can have multiple results, as multiple PyPI packages can map to the same module.
    pypi_names_of_imported = _lookup(env.pypi_names, imported_known)
    import_names_of_declared = _lookup(env.import_names, declared_known)

    undeclared_deps = imported - (
        import_names_of_declared | imported_excluded | local_deps
    )
    unimported_deps = declared - (
        pypi_names_of_imported | declared_excluded | local_deps
    )

    __logger__.debug(
        f"\nResolved dependencies:"
        f"\n\tlocal:                   {sorted(local)}"
        "\n\t---------------------------"
        f"\n\timported:                {sorted(imported)}"
        f"\n\timported and known:      {sorted(imported_known)}"
        f"\n\timported and excluded:   {sorted(imported_excluded)}"
        f"\n\tdeclared packages:       {sorted(import_names_of_declared)}"
        "\n\t---------------------------"
        f"\n\tdeclared:                {sorted(declared)}"
        f"\n\tdeclared and known:      {sorted(declared_known)}"
        f"\n\tdeclared and excluded:   {sorted(declared_excluded)}"
        f"\n\timported packages:       {sorted(pypi_names_of_imported)}"
        "\n\t---------------------------"
        f"\n\timported but undeclared: {sorted(undeclared_deps)}"
        f"\n\tdeclared but unimported: {sorted(unimported_deps)}"
        f"\n\tdeclared but unknown:    {sorted(declared_unknown)}"
        f"\n\timported but unknown:    {sorted(imported_unknown)}"
    )

    return ResolvedDependencies(
        undeclared_deps=undeclared_deps,
        unimported_deps=unimported_deps,
        imported_unknown=imported_unknown,
        declared_unknown=declared_unknown,
    )


def check_deps(
    *,
    env: ProjectEnvironment,
    declared_deps: frozenset[PypiName],
    imported_deps: frozenset[ImportName],
    excluded_deps: frozenset[NormalizedName],
    local_deps: frozenset[NormalizedName],
    known_unimported_deps: frozenset[PypiName],
    known_undeclared_deps: frozenset[ImportName],
    # flags
    error_on_undeclared_deps: bool = True,
    error_on_unimported_deps: bool = True,
    error_on_unknown_imported: bool = True,
    error_on_unknown_declared: bool = True,
) -> int:
    r"""Check the dependencies of a module."""
    resolved_deps = resolve_dependencies(
        env=env,
        declared_deps=declared_deps,
        imported_deps=imported_deps,
        excluded_deps=excluded_deps,
        local_deps=local_deps,
        known_undeclared_deps=known_undeclared_deps,
        known_unimported_deps=known_unimported_deps,
    )
    undeclared_deps = resolved_deps.undeclared_deps
    unimported_deps = resolved_deps.unimported_deps
    unknown_imports = resolved_deps.imported_unknown
    unknown_declars = resolved_deps.declared_unknown

    violations = 0

    if undeclared_deps and error_on_undeclared_deps:
        violations += 1
        print(f"Detected undeclared dependencies: {undeclared_deps}")
    if unimported_deps and error_on_unimported_deps:
        violations += 1
        print(f"Detected unused dependencies: {unimported_deps}")
    if unknown_imports and error_on_unknown_imported:
        violations += 1
        print(f"Detected unknown imports: {unknown_imports}")
    if unknown_declars and error_on_unknown_declared:
        violations += 1
        print(f"Detected unknown declarations: {unknown_declars}")

    return violations
    # endregion check project dependencies ---------------------------------------------


def get_local_deps(config: dict, /) -> frozenset[NormalizedName]:
    r"""Get the local dependencies from pyproject.toml.

    If `import-names` or `import-namespaces` is defined, these are used,
    otherwise the project name is used.

    References:
        PEP 794 – Import Name Metadata: https://peps.python.org/pep-0794/
    """
    if (import_names := config.get("project", {}).get("import-names")) is not None:
        assert isinstance(import_names, list), "Expected 'import-names' to be a list."
        return get_canonical_names(import_names)
    if (
        import_namespaces := config.get("project", {}).get("import-namespaces")
    ) is not None:
        assert isinstance(import_namespaces, list), (
            "Expected 'import-namespaces' to be a list."
        )
        return get_canonical_names(import_namespaces)
    return frozenset({canonicalize_name(get_name_pyproject(config))})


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
    violations: int
    if not Path(module_dir).is_dir():
        raise FileNotFoundError(f"{module_dir} is not a directory.")
    if not (tests_dir is None or Path(tests_dir).is_dir()):
        raise FileNotFoundError(f"{tests_dir} is not a directory.")

    with open(pyproject_file, "rb") as file:
        config = tomllib.load(file)

    # get the normalized project name
    project_name = canonicalize_name(get_name_pyproject(config))
    testdir_name = canonicalize_name(Path(tests_dir).stem) if tests_dir else None

    excluded_deps = get_canonical_names(exclude)
    excluded_subdirs = set() if testdir_name is None else {testdir_name}

    # query the project's environment once, for all imports
    module_imports = collect_imports(module_dir, excluded=excluded_subdirs)
    test_imports: dict[Path, frozenset[str]] = (
        {} if tests_dir is None else collect_imports(tests_dir)
    )
    env = ProjectEnvironment.from_command(
        command,
        modules=frozenset().union(*module_imports.values(), *test_imports.values()),
    )

    # check project dependencies -------------------------------------------------------
    __logger__.debug("----- Checking MODULE DIR %s -----", module_dir)

    main_requirements = get_requirements_from_pyproject(config)
    detected_deps = GroupedImports.from_imports(module_imports, env=env)
    declared_deps = get_pypi_names(main_requirements)
    imported_deps = get_import_names(detected_deps.third_party)
    local_deps = get_local_deps(config)
    known_unimported_deps = get_pypi_names(known_unimported)
    known_undeclared_deps = get_import_names(known_undeclared)

    violations = check_deps(
        env=env,
        imported_deps=imported_deps,
        declared_deps=declared_deps,
        excluded_deps=excluded_deps,
        local_deps=local_deps,
        known_unimported_deps=known_unimported_deps,
        known_undeclared_deps=known_undeclared_deps,
        # flags
        error_on_undeclared_deps=error_on_undeclared_deps,
        error_on_unimported_deps=error_on_unimported_deps,
        error_on_unknown_imported=error_on_unknown_imported,
        error_on_unknown_declared=error_on_unknown_declared,
    )

    # check test dependencies ----------------------------------------------------------
    if tests_dir is None:
        return violations

    __logger__.debug("----- Checking TEST DIR %s -----", testdir_name)

    test_requirements = get_dev_requirements_from_pyproject(config, "test")
    detected_test_deps = GroupedImports.from_imports(test_imports, env=env)
    imported_test_deps = get_import_names(detected_test_deps.third_party)
    declared_test_deps = get_pypi_names(test_requirements)
    local_test_deps = local_deps | ({testdir_name} if testdir_name else set())
    known_unimported_test_deps = get_pypi_names(known_unimported_test)
    known_undeclared_test_deps = get_import_names(known_undeclared_test)

    # check for superfluous test dependencies
    superfluous_test_deps = (declared_test_deps & declared_deps) - {project_name}
    if superfluous_test_deps and error_on_superfluous_test_deps:
        violations += 1
        print(f"Detected superfluous dependencies: {sorted(superfluous_test_deps)}")

    violations += check_deps(
        env=env,
        imported_deps=imported_test_deps | imported_deps,  # use both
        declared_deps=declared_test_deps | declared_deps,  # use both
        excluded_deps=excluded_deps,
        local_deps=local_test_deps | local_deps,  # use both
        known_unimported_deps=known_unimported_test_deps | known_unimported_deps,
        known_undeclared_deps=known_undeclared_test_deps | known_undeclared_deps,
        # flags
        error_on_undeclared_deps=error_on_undeclared_test_deps,
        error_on_unimported_deps=error_on_unimported_test_deps,
        error_on_unknown_imported=error_on_unknown_test_imported,
        error_on_unknown_declared=error_on_unknown_test_declared,
    )

    return violations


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
