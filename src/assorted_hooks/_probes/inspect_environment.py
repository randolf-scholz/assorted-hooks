# /// script
# requires-python = ">=3.12"
# dependencies = []
# ///
r"""Report installed distributions and module locations of the running interpreter.

Reads an `EnvironmentRequest` and writes an `EnvironmentResponse`.

See `assorted_hooks._probes` for the restrictions that apply to this file.
"""

__all__ = [
    "EnvironmentRequest",
    "EnvironmentResponse",
    "get_module_origin",
    "inspect_environment",
    "main",
]

import json
import sys
from collections.abc import Mapping
from importlib import metadata
from importlib.util import find_spec
from pathlib import Path
from typing import TypedDict


class EnvironmentRequest(TypedDict):
    r"""The input of this probe."""

    modules: list[str]
    r"""Names of top-level modules whose origin should be determined."""


class EnvironmentResponse(TypedDict):
    r"""The output of this probe."""

    installed: dict[str, str]
    r"""Maps the names of installed distributions to their version."""
    packages: Mapping[str, list[str]]
    r"""Maps top-level modules to the distributions that provide them."""
    stdlib: list[str]
    r"""The names of all standard library modules."""
    origins: dict[str, str | None]
    r"""Maps modules to the directory containing the module's file, if known."""


def get_module_origin(name: str, /) -> str | None:
    r"""Get the directory containing the module's file, without importing it."""
    try:
        spec = find_spec(name)
    except (ImportError, ValueError):
        return None
    if spec is None or spec.origin is None or not spec.has_location:
        return None
    path = Path(spec.origin)
    return str(path.parent) if path.is_file() else None


def inspect_environment(modules: list[str], /) -> EnvironmentResponse:
    r"""Collect all information about the current environment."""
    stdlib = sys.stdlib_module_names
    return {
        # NOTE: the name can be None for broken distributions, despite the type hint.
        "installed": {
            dist.metadata["Name"]: dist.version
            for dist in metadata.distributions()
            if dist.metadata["Name"]
        },
        "packages": metadata.packages_distributions(),
        "stdlib": sorted(stdlib),
        "origins": {
            name: get_module_origin(name) for name in modules if name not in stdlib
        },
    }


def main() -> None:
    r"""Answer a single request."""
    # The directory of this script must not influence the module lookup.
    here = Path(__file__).resolve().parent
    sys.path[:] = [p for p in sys.path if not p or Path(p).resolve() != here]

    request: EnvironmentRequest = json.load(sys.stdin)
    json.dump(inspect_environment(request["modules"]), sys.stdout)


if __name__ == "__main__":
    main()
