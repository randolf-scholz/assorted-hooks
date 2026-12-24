r"""Tests for the requirements of probes, which run in the user's environment."""

import ast
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import get_args

import pytest

from assorted_hooks._probes.inspect_environment import EnvironmentResponse
from assorted_hooks._probes.inspect_modules import ModuleInfo
from assorted_hooks.check_requirements_used import get_imports_from_ast
from assorted_hooks.project_env import (
    PROBES,
    Probe,
    ProjectEnvironmentError,
    get_requires_python,
    get_script_metadata,
    run_probe,
)

PROBE_NAMES: tuple[Probe, ...] = get_args(Probe.__value__)
PYPROJECT = Path(__file__).parents[2] / "pyproject.toml"


def test_all_probes_are_listed() -> None:
    files = {path.stem for path in PROBES.glob("*.py")} - {"__init__"}
    assert files == set(PROBE_NAMES)


@pytest.mark.parametrize("probe", PROBE_NAMES)
def test_metadata(probe: Probe) -> None:
    assert get_script_metadata(probe)["dependencies"] == []

    # Ruff ignores the metadata of scripts, so the version must be configured twice.
    config = tomllib.loads(PYPROJECT.read_text())
    targets = config["tool"]["ruff"]["per-file-target-version"]
    target = targets["src/assorted_hooks/_probes/*.py"]
    assert str(get_requires_python(probe)) == f">=3.{target.removeprefix('py3')}"


@pytest.mark.parametrize(
    "path", sorted(PROBES.glob("*.py")), ids=lambda path: path.stem
)
def test_only_standard_library_is_imported(path: Path) -> None:
    tree = ast.parse(path.read_text())
    assert get_imports_from_ast(tree, ignore_private=False) <= sys.stdlib_module_names
    assert not [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.level
    ]


@pytest.fixture(scope="module", params=["3.12", "3.13", "3.14", "3.15"])
def python(request: pytest.FixtureRequest) -> str:
    r"""Get the path of an installed interpreter with the given version."""
    uv = shutil.which("uv")
    if uv is None:
        pytest.skip("uv is not installed")
    process = subprocess.run(
        [uv, "python", "find", "--no-project", "--no-python-downloads", request.param],
        capture_output=True,
        text=True,
        check=False,
    )
    if process.returncode:
        pytest.skip(f"Python {request.param} is not installed")
    return process.stdout.strip()


def test_inspect_environment(python: str) -> None:
    response = run_probe(
        [python], "inspect_environment", request={"modules": ["json", "missing"]}
    )
    assert response.keys() == EnvironmentResponse.__annotations__.keys()
    assert "json" in response["stdlib"]
    assert response["origins"] == {"missing": None}


def test_inspect_modules(python: str, tmp_path: Path) -> None:
    package = tmp_path / "example"
    package.mkdir()
    (package / "child.py").write_text("raise SystemExit\n")
    (package / "other.py").touch()
    path = package / "__init__.py"
    path.write_text("from . import other\n__all__ = ['x']\nx = 1\nprint('noise')\n")

    module, broken = run_probe(
        [python],
        "inspect_modules",
        request={"files": [str(path), str(package / "child.py")]},
    )
    assert module["error"] is None
    assert module.keys() == ModuleInfo.__annotations__.keys()
    assert module["is_package"]
    assert module["exports"] == ["x"]
    assert module["submodules"] == ["other"]
    assert {"x", "other"} <= set(module["names"])
    assert broken["error"] is not None
    assert "SystemExit" in broken["error"]


def test_unsupported_version(tmp_path: Path) -> None:
    python = tmp_path / "python"
    python.write_text(
        '#!/bin/sh\nif [ "$1" = "-c" ]; then echo 3.11.4; else exit 1; fi\n'
    )
    python.chmod(0o755)
    message = r"Python 3\.11\.4 is not supported, the project needs >=3\.12"
    with pytest.raises(ProjectEnvironmentError, match=message):
        run_probe([str(python)], "inspect_environment", request={"modules": []})
