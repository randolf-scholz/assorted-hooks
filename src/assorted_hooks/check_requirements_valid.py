#!/usr/bin/env python
r"""Validate version strings in pyproject.toml.

References:
    - https://peps.python.org/pep-0440
"""

__all__ = [
    # Classes
    "Options",
    # Functions
    "check_file",
    "main",
]

import tomllib
from collections.abc import Sequence
from itertools import chain

from packaging.requirements import InvalidRequirement, Requirement

from .parser import arg, cli_options, parse_args
from .utils import yield_deps, yield_dev_deps


def check_file(fname: str, /, *, debug: bool = False) -> int:
    r"""Get the version from pyproject.toml."""
    with open(fname, "rb") as file:
        pyproject = tomllib.load(file)

    violations = 0

    requirements: set[Requirement] = set()

    for dep in chain(yield_deps(pyproject), yield_dev_deps(pyproject)):
        try:
            req = Requirement(dep)
        except InvalidRequirement:
            print(f"Invalid requirement: {dep!r}")
            violations += 1
            continue
        else:
            requirements.add(req)

    if debug:
        print(f"Found {len(requirements)} requirements.")
        for req in sorted(requirements, key=lambda x: x.name):
            print(f"  {req}")

    return violations


@cli_options
class Options:
    r"""Validate version strings in pyproject.toml."""

    # optional single argument specifying the pyproject.toml file
    pyproject_file: str = arg(
        default="pyproject.toml",
        positional=True,
        help="The path to the pyproject.toml file.",
    )
    debug: bool = arg(
        default=False,
        help="Print debug information.",
    )


def main(argv: Sequence[str] | None = None) -> None:
    r"""Main program."""
    options = parse_args(Options, argv)

    # run script
    try:
        violations = check_file(options.pyproject_file, debug=options.debug)
    except Exception as exc:
        raise RuntimeError(
            f'Checking file "{options.pyproject_file!s}" failed!'
        ) from exc

    if violations:
        print(f"{'-' * 79}\nFound {violations} violations.")
        raise SystemExit(1)


if __name__ == "__main__":
    main()
