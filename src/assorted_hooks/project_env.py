r"""Query the Python environment of the project that is being checked.

Hooks are installed into their own isolated environment, so they can not inspect the
project's packages directly. Instead, they run small scripts, called probes, using the
interpreter of the project. See `assorted_hooks._probes`.
"""

__all__ = [
    # Constants
    "PROBES",
    # Classes
    "ProjectEnvironmentError",
    "PythonOption",
    # Functions
    "add_python_argument",
    "get_requires_python",
    "get_script_metadata",
    "get_subprocess_env",
    "resolve_interpreter",
    "run_probe",
]

import json
import os
import re
import shutil
import subprocess
import sys
import tomllib
from argparse import ArgumentParser
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, Literal, overload

from packaging.specifiers import SpecifierSet

from ._probes.inspect_environment import EnvironmentResponse
from ._probes.inspect_modules import ModuleError, ModuleInfo, ModulesRequest
from .parser import arg, cli_options

type Probe = Literal["inspect_environment", "inspect_modules"]
r"""Name of a script in `assorted_hooks._probes`."""

PROBES: Path = Path(__file__).parent / "_probes"
r"""The directory containing the probes."""

_VENV_PYTHON = (
    Path("Scripts", "python.exe") if os.name == "nt" else Path("bin", "python")
)


class ProjectEnvironmentError(RuntimeError):
    r"""The environment of the project could not be found or inspected."""


@cli_options
class PythonOption:
    r"""Provides the `--python` option."""

    python: str | None = arg(
        default=None,
        help="Python interpreter of the project (path or command name)."
        " If omitted, uses `uv run --no-sync` for uv projects, and otherwise `.venv`.",
    )


def add_python_argument(parser: ArgumentParser, /) -> None:
    r"""Add the `--python` option."""
    parser.add_argument(
        "--python",
        default=None,
        type=str,
        help="Python interpreter of the project (path or command name)."
        " If omitted, uses `uv run --no-sync` for uv projects, and otherwise `.venv`.",
    )


def get_subprocess_env() -> dict[str, str]:
    r"""Get the environment variables, without those describing the hook's own venv."""
    env = dict(os.environ)
    for key in ("VIRTUAL_ENV", "PYTHONHOME", "__PYVENV_LAUNCHER__"):
        env.pop(key, None)
    if sys.prefix != sys.base_prefix:
        own_bin = Path(sys.prefix, _VENV_PYTHON.parent)
        env["PATH"] = os.pathsep.join(
            entry
            for entry in env.get("PATH", "").split(os.pathsep)
            if Path(entry) != own_bin
        )
    return env


def _find_uv_root(root: Path, /) -> Path | None:
    r"""Get the directory of the uv project or workspace, if there is any."""
    for directory in (root, *root.parents):
        if (directory / "uv.lock").is_file():
            return directory
    pyproject = root / "pyproject.toml"
    if pyproject.is_file():
        config = tomllib.loads(pyproject.read_text())
        if "uv" in config.get("tool", {}):
            return root
    return None


def _get_uv_command(root: Path, uv_root: Path, /) -> list[str]:
    # The hook's own environment may provide uv, so search the unmodified PATH.
    uv = shutil.which("uv")
    if uv is None:
        raise ProjectEnvironmentError(
            f"{root} is a uv project, but `uv` was not found on PATH."
            " Install uv or pass the project's interpreter via `--python`."
        )

    # Without this check, uv would create an empty environment.
    if custom := os.environ.get("UV_PROJECT_ENVIRONMENT"):
        candidates = [uv_root / custom]
    else:
        candidates = [root / ".venv", uv_root / ".venv"]
    if not any((venv / _VENV_PYTHON).exists() for venv in candidates):
        raise ProjectEnvironmentError(
            f"The uv project {root} has no environment."
            " Run `uv sync` or pass the project's interpreter via `--python`."
        )
    return [uv, "run", "--no-sync", "--project", str(root), "python"]


def resolve_interpreter(python: str | None, /, *, root: Path) -> list[str]:
    r"""Get the command that starts the interpreter of the project.

    Args:
        python: The interpreter requested by the user, if any.
        root: The directory of the project.
    """
    root = root.absolute()

    if python is not None:
        # NOTE: `which` returns paths unchanged if they point to an executable.
        found = shutil.which(
            Path(python).expanduser(), path=get_subprocess_env().get("PATH")
        )
        if found is None:
            raise ProjectEnvironmentError(f"Python interpreter {python!r} not found.")
        # Do not resolve symlinks, this would escape the virtual environment.
        return [str(Path(found).absolute())]

    if (uv_root := _find_uv_root(root)) is not None:
        return _get_uv_command(root, uv_root)

    if (interpreter := root / ".venv" / _VENV_PYTHON).exists():
        return [str(interpreter)]

    raise ProjectEnvironmentError(
        f"Could not find the Python environment of {root}."
        " Pass the project's interpreter via `--python`."
    )


def get_script_metadata(probe: Probe, /) -> dict[str, Any]:
    r"""Get the inline script metadata (PEP 723) of a probe."""
    source = (PROBES / f"{probe}.py").read_text()
    match = re.search(
        r"(?m)^# /// script\n(?P<content>(?:#(?: .*)?\n)+?)# ///$", source
    )
    if match is None:
        raise ValueError(f"The probe {probe!r} has no inline script metadata.")
    return tomllib.loads(re.sub(r"(?m)^# ?", "", match["content"]))


def get_requires_python(probe: Probe, /) -> SpecifierSet:
    r"""Get the Python versions that are supported by a probe."""
    return SpecifierSet(get_script_metadata(probe)["requires-python"])


def _get_python_version(command: Sequence[str], /) -> str | None:
    r"""Get the version of an interpreter, or `None` if it does not work."""
    process = subprocess.run(
        [*command, "-c", "import sys; print('%d.%d.%d' % sys.version_info[:3])"],
        capture_output=True,
        text=True,
        env=get_subprocess_env(),
        check=False,
    )
    version = process.stdout.strip()
    is_valid = process.returncode == 0 and re.fullmatch(r"\d+\.\d+\.\d+", version)
    return version if is_valid else None


@overload
def run_probe(
    command: Sequence[str],
    probe: Literal["inspect_environment"],
    /,
    *,
    silent: bool = ...,
) -> EnvironmentResponse: ...
@overload
def run_probe(
    command: Sequence[str],
    probe: Literal["inspect_modules"],
    /,
    request: ModulesRequest,
    *,
    silent: bool = ...,
) -> list[ModuleInfo | ModuleError]: ...
def run_probe(
    command: Sequence[str],
    probe: Probe,
    /,
    request: Mapping[str, object] | None = None,
    *,
    silent: bool = False,
) -> Any:
    r"""Run a probe with the given interpreter command and return its response.

    Args:
        command: The command that starts the interpreter.
        probe: The name of the probe.
        request: The data that is sent to the probe, if it needs any.
        silent: Whether to hide other output of the probe, unless it fails.
    """
    process = subprocess.run(
        [*command, f"{PROBES}/{probe}.py"],
        input=json.dumps(request),
        capture_output=True,
        text=True,
        errors="replace",
        env=get_subprocess_env(),
        check=False,
    )
    try:
        process.check_returncode()
        response = json.loads(process.stdout)
    except (subprocess.CalledProcessError, json.JSONDecodeError) as exc:
        # Unsupported versions fail in confusing ways, so report the actual reason.
        version = _get_python_version(command)
        supported = get_requires_python(probe)
        if version is not None and version not in supported:
            raise ProjectEnvironmentError(
                f"Python {version} is not supported, the project needs {supported}"
                f" (using {' '.join(command)!r})."
            ) from exc
        raise ProjectEnvironmentError(
            f"Inspecting the project with {' '.join(command)!r} failed"
            f" (exit code {process.returncode}):\n{process.stderr}"
        ) from exc

    # Forward warnings, and output of the project's modules, if requested.
    if not silent:
        sys.stderr.write(process.stderr)
    return response
