r"""Update dependencies in pyproject.toml to the currently installed versions.

Note:
    The installed versions are obtained by running the interpreter of the target project.

References:
    - (Final) PEP 440 – Version Identification and dependency Specification
      https://peps.python.org/pep-0440/
    - (Final) PEP 508 – dependency specification for Python Software Packages
      https://peps.python.org/pep-0508/
    - (Final) PEP 621 – Storing project metadata in pyproject.toml
      https://peps.python.org/pep-0621/
    - (Superseded) PEP 631 – dependency specification in pyproject.toml based on PEP 508
      https://peps.python.org/pep-0631/
    - (Rejected) PEP 633 – dependency specification in pyproject.toml using an exploded TOML table
      https://peps.python.org/pep-0633/
"""

__all__ = [
    "Options",
    "check_file",
    "get_installed_versions",
    "main",
    "update_requirement",
    "yield_dependency_arrays",
]

import re
from collections.abc import Iterator, Mapping, Sequence
from pathlib import Path

import tomlkit
from packaging.requirements import Requirement
from packaging.utils import NormalizedName, canonicalize_name
from packaging.version import Version
from tomlkit import TOMLDocument
from tomlkit.items import Array, String

from .parser import arg, cli_options, parse_args
from .project_env import resolve_interpreter, run_probe


def get_installed_versions(command: Sequence[str], /) -> dict[NormalizedName, str]:
    r"""Get the versions of all packages that are visible to the given interpreter."""
    response = run_probe(command, "inspect_environment")
    return {
        canonicalize_name(name): version
        for name, version in response["installed"].items()
    }


def update_requirement(
    requirement: str, /, *, installed: Mapping[NormalizedName, str]
) -> str:
    r"""Raise the lower bound of a requirement to the installed version.

    The requirement is returned unchanged if the package is not installed, or if the
    installed version does not satisfy the requirement, for example due to `<2`.
    """
    parsed = Requirement(requirement)
    version = installed.get(canonicalize_name(parsed.name))
    if version is None or not parsed.specifier.contains(version, prereleases=True):
        return requirement

    # A local version label is not permitted in a >= specifier (PEP 440).
    new = Version(version).public
    for spec in parsed.specifier:
        if spec.operator == ">=" and Version(new) > Version(spec.version):
            # Edit the text instead of using `str(parsed)`, to preserve the formatting.
            old = re.escape(spec.version)
            requirement = re.sub(rf"(>=\s*){old}", rf"\g<1>{new}", requirement, count=1)
    return requirement


def yield_dependency_arrays(config: TOMLDocument, /) -> Iterator[Array]:
    r"""Yield all arrays of requirements, excluding the configuration of tools."""
    project = config.get("project", {})
    if "dependencies" in project:
        yield project["dependencies"]
    yield from project.get("optional-dependencies", {}).values()
    yield from config.get("dependency-groups", {}).values()


def check_file(
    filepath: str | Path,
    /,
    *,
    installed: Mapping[NormalizedName, str],
    autofix: bool = True,
    debug: bool = False,
) -> int:
    r"""Update the dependencies in pyproject.toml."""
    path = Path(filepath)

    if debug:
        print(f"Processing {str(path)!r}")
        print(f"Installed packages: {dict(installed)}")

    # NOTE: tomlkit preserves the formatting and comments of the file.
    config = tomlkit.parse(path.read_text())
    updates: dict[str, str] = {}
    for array in yield_dependency_arrays(config):
        for index, old in enumerate(array):
            # Skip include directives such as {include-group = "lint"}.
            if not isinstance(old, String):
                continue
            new = update_requirement(old, installed=installed)
            if new != old:
                updates[old] = new
                is_literal = old.as_string().startswith("'")
                array[index] = tomlkit.string(new, literal=is_literal)

    if not updates:
        return 0

    width = max(len(repr(old)) for old in updates)
    for old, new in updates.items():
        print(f"{old!r:<{width}} -> {new!r}")

    if autofix:
        path.write_text(tomlkit.dumps(config))

    return 1


@cli_options
class Options:
    r"""Updates the pyproject.toml dependencies to the currently installed versions."""

    pyproject_file: str = arg(
        default="pyproject.toml",
        positional=True,
        help="The path to the pyproject.toml file.",
    )
    python: str | None = arg(
        default=None,
        help="Python interpreter of the project (path or command name)."
        " If omitted, uses `uv run --no-sync` for uv projects, and otherwise `.venv`.",
    )
    autofix: bool = arg(
        default=True,
        help="Automatically fix errors.",
    )
    debug: bool = arg(
        default=False,
        help="Print debug information.",
    )


def main(argv: Sequence[str] | None = None) -> None:
    r"""Run the script."""
    options = parse_args(Options, argv)

    if options.autofix:
        print("Updating dependencies...")
    else:
        print("Checking dependencies (DRY RUN)...")

    try:
        root = Path(options.pyproject_file).parent
        violations = check_file(
            options.pyproject_file,
            installed=get_installed_versions(
                resolve_interpreter(options.python, root=root)
            ),
            autofix=options.autofix,
            debug=options.debug,
        )
    except Exception as exc:
        raise RuntimeError(
            f'Checking file "{options.pyproject_file!s}" failed!'
        ) from exc

    if violations:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
