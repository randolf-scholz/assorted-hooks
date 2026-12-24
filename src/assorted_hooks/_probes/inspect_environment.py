# /// script
# requires-python = ">=3.12"
# dependencies = []
# ///
r"""Report the installed distributions of the running interpreter.

Writes an `EnvironmentResponse`, no input is needed.

See `assorted_hooks._probes` for the restrictions that apply to this file.
"""

__all__ = [
    "EnvironmentResponse",
    "inspect_environment",
    "main",
]

import json
import sys
from collections.abc import Mapping
from importlib import metadata
from typing import TypedDict


class EnvironmentResponse(TypedDict):
    r"""The output of this probe."""

    installed: dict[str, str]
    r"""Maps the names of installed distributions to their version."""
    packages: Mapping[str, list[str]]
    r"""Maps top-level modules to the distributions that provide them."""
    stdlib: list[str]
    r"""The names of all standard library modules."""


def inspect_environment() -> EnvironmentResponse:
    r"""Collect all information about the current environment."""
    return {
        # NOTE: the name can be None for broken distributions, despite the type hint.
        "installed": {
            dist.metadata["Name"]: dist.version
            for dist in metadata.distributions()
            if dist.metadata["Name"]
        },
        "packages": metadata.packages_distributions(),
        "stdlib": sorted(sys.stdlib_module_names),
    }


def main() -> None:
    r"""Describe the environment."""
    json.dump(inspect_environment(), sys.stdout)


if __name__ == "__main__":
    main()
