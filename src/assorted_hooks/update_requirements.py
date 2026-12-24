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
    "check_file",
    "get_installed_versions",
    "main",
    "update_requirement",
    "yield_dependency_arrays",
]

import argparse
import re
from collections.abc import Iterator, Mapping, Sequence
from pathlib import Path

import tomlkit
from packaging.requirements import Requirement
from packaging.utils import NormalizedName, canonicalize_name
from packaging.version import Version
from tomlkit import TOMLDocument
from tomlkit.items import Array, String

from .project_env import add_python_argument, resolve_interpreter, run_probe


def get_installed_versions(command: Sequence[str], /) -> dict[NormalizedName, str]:
    r"""Get the versions of all packages that are visible to the given interpreter."""
    response = run_probe(command, "inspect_environment", request={"modules": []})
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


def main(argv: Sequence[str] | None = None) -> None:
    r"""Run the script."""
    parser = argparse.ArgumentParser(
        description="Updates the pyproject.toml dependencies to the currently installed versions.",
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
        "--autofix",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Automatically fix errors.",
    )
    parser.add_argument(
        "--debug",
        action=argparse.BooleanOptionalAction,
        default=False,
        help="Print debug information.",
    )
    args = parser.parse_args(argv)

    if args.autofix:
        print("Updating dependencies...")
    else:
        print("Checking dependencies (DRY RUN)...")

    try:
        root = Path(args.pyproject_file).parent
        violations = check_file(
            args.pyproject_file,
            installed=get_installed_versions(
                resolve_interpreter(args.python, root=root)
            ),
            autofix=args.autofix,
            debug=args.debug,
        )
    except Exception as exc:
        raise RuntimeError(f'Checking file "{args.pyproject_file!s}" failed!') from exc

    if violations:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
