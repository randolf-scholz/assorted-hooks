r"""Some utility functions for assorted_hooks."""

__all__ = [
    # Constants
    "REPO_REGEX",
    # Protocols
    "FileCheck",
    # Functions
    "get_canonical_names",
    "get_git_root",
    "get_github_client",
    "get_github_json",
    "get_dev_requirements_from_pyproject",
    "get_path_relative_to_cwd",
    "get_python_files",
    "get_repository_name",
    "get_requirements_from_pyproject",
    "is_dunder",
    "is_private",
    "yield_deps",
    "yield_dev_deps",
]

import argparse
import os
import re
import subprocess
import warnings
from collections.abc import Iterable, Iterator
from pathlib import Path
from re import Pattern
from typing import Any, Protocol

from packaging.requirements import InvalidRequirement, Requirement
from packaging.utils import NormalizedName, canonicalize_name
lazy import httpx2


def yield_deps(pyproject: dict, pattern: str | Pattern = "", /) -> Iterator[str]:
    r"""Yield the dependencies from the pyproject.toml file.

    Args:
        pyproject (dict): The parsed pyproject.toml file.
        pattern (str, optional):
            A regular expression pattern to match the group names.
            Applies to `[project.optional-dependencies]`.
            Pass impossible regex `(?!)` to not match any group.
    """
    regex = re.compile(pattern)

    # parse [project.dependencies]
    yield from pyproject.get("project", {}).get("dependencies", [])

    # parse [project.optional-dependencies]
    optional_deps = pyproject.get("project", {}).get("optional-dependencies", {})
    for key, optional_group in optional_deps.items():
        if regex.match(key):
            yield from optional_group


def yield_dev_deps(pyproject: dict, pattern: str | Pattern = "", /) -> Iterator[str]:
    r"""Yield the development dependencies from the pyproject.toml file.

    Args:
        pyproject (dict): The parsed pyproject.toml file.
        pattern (str, optional):
            A regular expression pattern to match the group names.

    Extracts dependencies from `[dependency-groups]`.
    """
    regex = re.compile(pattern)

    # parse [dependency-groups]
    dev_deps = pyproject.get("dependency-groups", {})
    for key, dep_group in dev_deps.items():
        if regex.match(key):
            # Skip include directives such as {include-group = "lint"}; only
            # strings are requirement specifiers. Includes are not expanded here.
            yield from (dep for dep in dep_group if isinstance(dep, str))


def get_requirements_from_pyproject(
    pyproject: dict, pattern: str | Pattern = "", /
) -> set[Requirement]:
    r"""Extracts the requirements from the pyproject.toml file.

    Args:
        pyproject (dict): The parsed pyproject.toml file.
        pattern (str, optional): A regex pattern to match the group names.
    """
    reqs: set[Requirement] = set()
    errors: dict[str, InvalidRequirement] = {}

    for dep in yield_deps(pyproject, pattern):
        try:
            req = Requirement(dep)
        except InvalidRequirement as exc:
            errors[dep] = exc
        else:
            reqs.add(req)

    if errors:
        raise RuntimeError("The following requirements are invalid:", list(errors))

    if not reqs:
        warnings.warn(
            "No requirements found in the pyproject.toml file.",
            stacklevel=2,
        )

    return reqs


def get_dev_requirements_from_pyproject(
    pyproject: dict, pattern: str | Pattern = "", /
) -> set[Requirement]:
    r"""Extracts the requirements from the pyproject.toml file.

    Args:
        pyproject (dict): The parsed pyproject.toml file.
        pattern (str, optional): A regex pattern to match the group names.
    """
    reqs: set[Requirement] = set()
    errors: dict[str, InvalidRequirement] = {}

    for dep in yield_dev_deps(pyproject, pattern):
        try:
            req = Requirement(dep)
        except InvalidRequirement as exc:
            errors[dep] = exc
        else:
            reqs.add(req)

    if errors:
        raise RuntimeError("The following requirements are invalid:", list(errors))

    if not reqs:
        warnings.warn(
            "No development requirements found in the pyproject.toml file.",
            stacklevel=2,
        )

    return reqs


def get_canonical_names(
    reqs: Iterable[str | Requirement], /
) -> frozenset[NormalizedName]:
    r"""Get the canonical names from a list of requirements."""
    return frozenset(
        canonicalize_name(r if isinstance(r, str) else r.name) for r in reqs
    )


REPO_REGEX = re.compile(r"github\.com/(?P<name>[\w-]+/[\w.-]+?)(?:\.git)?(?=[/?#]|$)")
r"""Regular expression to extract the repository name."""


def get_repository_name(url: str, /) -> str:
    r"""Extract the relevant information from a repository URL."""
    match = REPO_REGEX.search(url)
    if not match:
        raise ValueError(f"Could not extract repository information from {url!r}")
    return match.group("name")


def get_github_client(token: str | None = None, /) -> httpx2.Client:
    r"""Create a client for the GitHub REST API.

    Args:
        token (str, optional):
            GitHub authentication token. Defaults to the environment variable
            `GITHUB_TOKEN`. If neither is given, requests are unauthenticated.
    """
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if token := token or os.environ.get("GITHUB_TOKEN"):
        headers["Authorization"] = f"Bearer {token}"
    # GitHub redirects requests for renamed repositories and transferred issues.
    return httpx2.Client(
        base_url="https://api.github.com",
        headers=headers,
        timeout=5,
        follow_redirects=True,
    )


def get_github_json(client: httpx2.Client, path: str, /) -> dict[str, Any]:
    r"""Get a resource from the GitHub REST API."""
    response = client.get(path)

    # Exceeding the primary limit exhausts `x-ratelimit-remaining`,
    # secondary limits are only mentioned in the message.
    if response.status_code == 429 or (
        response.status_code == 403
        and (
            response.headers.get("x-ratelimit-remaining") == "0"
            or "rate limit" in response.text.lower()
        )
    ):
        print("GitHub rate limit exceeded! Set GITHUB_TOKEN to increase the limit.")
        raise SystemExit(1)
    if response.status_code == 401:
        raise RuntimeError("Invalid GitHub authentication token.")

    response.raise_for_status()
    return response.json()


class FileCheck(Protocol):
    r"""Protocol for file checks."""

    def __call__(self, file: Path, /, *, options: argparse.Namespace) -> int: ...


def get_python_files(
    files_or_patterns: Iterable[str],
    /,
    *,
    root: Path | None = None,
    raise_notfound: bool = True,
    relative_to_root: bool = False,
) -> list[Path]:
    r"""Get all python files from the given list of files, folders or glob patterns.

    Folders are searched recursively for `*.py` files. Items that do not exist are used
    as glob patterns relative to `root`, for example `src/**/test_*.py`. As in a shell,
    a pattern is equivalent to listing all of its matches. Each file is returned once.
    """
    items = [Path(item) for item in files_or_patterns]

    # determine the root directory
    if root is None:
        root = items[0] if len(items) == 1 and items[0].is_dir() else Path.cwd()
    root = root.absolute()

    paths: list[Path] = []
    for item in items:
        if item.exists():
            paths.append(item.absolute())
            continue

        # NOTE: `Path.glob` only supports relative patterns.
        base = Path(item.anchor) if item.is_absolute() else root
        pattern = item.relative_to(item.anchor) if item.is_absolute() else item
        matches = sorted(base.glob(str(pattern)))
        if not matches and raise_notfound:
            raise FileNotFoundError(f"Pattern {str(item)!r} did not match any files.")
        paths.extend(matches)

    # Patterns can overlap, use a dict to remove duplicates while preserving the order.
    files: dict[Path, None] = {}
    for path in paths:
        files |= dict.fromkeys(path.glob("**/*.py") if path.is_dir() else [path])

    return [file.relative_to(root) if relative_to_root else file for file in files]


def get_path_relative_to_cwd(path: Path, /) -> Path:
    r"""Get the relative path to the current working directory."""
    if path.is_relative_to(Path.cwd()):
        return path.relative_to(Path.cwd())
    return path


def get_git_root() -> Path:
    r"""Get the root of the current Git repository."""
    output = subprocess.check_output(
        ["/usr/bin/git", "rev-parse", "--show-toplevel"], text=True
    )
    return Path(output.strip())


def is_dunder(name: str, /) -> bool:
    r"""Checks if the name is a dunder name."""
    return name.startswith("__") and name.endswith("__") and name.isidentifier()


def is_private(name: str, /) -> bool:
    r"""Checks if the name is a private name."""
    return name.startswith("_") and not name.startswith("__") and name.isidentifier()
