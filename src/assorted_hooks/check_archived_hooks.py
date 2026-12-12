#!/usr/bin/env python
r"""Check prek configuration for archived hook repositories."""

__all__ = [
    # Constants
    "EXCLUDED",
    # Functions
    "check_file",
    "get_repo_urls",
    "main",
]

import argparse
import tomllib
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Final

from github import Github

from .utils import get_repository

EXCLUDED: Final[frozenset[str]] = frozenset({"builtin", "local", "META"})
r"""Excluded repositories."""


def get_repo_urls(prek_config: dict, /) -> list[str]:
    r"""Get the repository URLs from the prek configuration."""
    repos: list[dict[str, Any]] = prek_config["repos"]
    urls = [url for spec in repos if (url := spec["repo"]) not in EXCLUDED]
    if not urls:
        raise ValueError("No remote repositories found in the prek configuration.")
    return urls


def check_file(filepath: str | Path, /) -> int:
    r"""Check the prek configuration file for archived repositories."""
    path = Path(filepath)
    fname = path.name
    with path.open("rb") as file:
        config = tomllib.load(file)

    git = Github(timeout=5, retry=False)
    repos = get_repo_urls(config)
    violations = 0

    for url in repos:
        repo = get_repository(git, url)
        if repo.archived:
            violations += 1
            print(f"{fname!s} Repository {repo} is archived.")

    return violations


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Check prek configuration for archived hook repositories.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument(
        "prek_file",
        nargs="?",
        default="prek.toml",
        type=str,
        help="The path to the prek configuration file.",
    )
    args = parser.parse_args(argv)

    try:
        violations = check_file(args.prek_file)
    except Exception as exc:
        exc.add_note(f'Checking file "{args.prek_file!s}" failed!')
        raise

    if violations:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
