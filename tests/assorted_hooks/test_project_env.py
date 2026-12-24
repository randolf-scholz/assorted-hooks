r"""Tests for locating and querying the interpreter of the inspected project."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from assorted_hooks import (
    check_clean_interface,
    check_requirements_used,
    project_env,
    update_requirements,
)
from assorted_hooks.project_env import (
    PROBES,
    ProjectEnvironmentError,
    get_subprocess_env,
    resolve_interpreter,
    run_probe,
)


def make_executable(path: Path, /) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\n")
    path.chmod(0o755)
    return path


@pytest.fixture
def uv(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    r"""Provide a fake uv as the only command on PATH."""
    executable = make_executable(tmp_path / "commands" / "uv")
    monkeypatch.setenv("PATH", str(executable.parent))
    monkeypatch.delenv("UV_PROJECT_ENVIRONMENT", raising=False)
    return executable


@pytest.fixture
def root(tmp_path: Path) -> Path:
    path = tmp_path / "workspace" / "project"
    path.mkdir(parents=True)
    return path


def test_explicit_interpreter_has_precedence(uv: Path, root: Path) -> None:
    (root / "uv.lock").touch()
    make_executable(root / ".venv/bin/python")
    python = make_executable(root / "custom/python")
    assert resolve_interpreter(str(python), root=root) == [str(python)]
    # command names are looked up on PATH
    command = make_executable(uv.parent / "python3.99")
    assert resolve_interpreter("python3.99", root=root) == [str(command)]


def test_explicit_interpreter_keeps_symlinks(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    link = root / "env/bin/python"
    link.parent.mkdir(parents=True)
    link.symlink_to(sys.executable)
    monkeypatch.chdir(root)
    assert resolve_interpreter("env/bin/python", root=root) == [str(link)]


def test_missing_explicit_interpreter(root: Path) -> None:
    with pytest.raises(ProjectEnvironmentError, match="not found"):
        resolve_interpreter("does/not/exist", root=root)


@pytest.mark.parametrize("marker", ["uv.lock", "../uv.lock", "pyproject.toml"])
def test_uv_project(uv: Path, root: Path, marker: str) -> None:
    (root / marker).write_text("[tool.uv]\n")
    make_executable((root / marker).resolve().parent / ".venv/bin/python")
    assert resolve_interpreter(None, root=root) == [
        *(str(uv), "run", "--no-sync", "--project", str(root), "python")
    ]


def test_uv_project_with_custom_environment(
    uv: Path, root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (root / "uv.lock").touch()
    monkeypatch.setenv("UV_PROJECT_ENVIRONMENT", "custom")
    with pytest.raises(ProjectEnvironmentError, match="uv sync"):
        resolve_interpreter(None, root=root)
    make_executable(root / "custom/bin/python")
    assert resolve_interpreter(None, root=root)[0] == str(uv)


@pytest.mark.usefixtures("uv")
def test_uv_project_without_environment(root: Path) -> None:
    (root / "uv.lock").touch()
    with pytest.raises(ProjectEnvironmentError, match="uv sync"):
        resolve_interpreter(None, root=root)


def test_uv_project_without_uv(uv: Path, root: Path) -> None:
    uv.unlink()
    (root / "uv.lock").touch()
    make_executable(root / ".venv/bin/python")
    with pytest.raises(ProjectEnvironmentError, match="`uv` was not found"):
        resolve_interpreter(None, root=root)


@pytest.mark.usefixtures("uv")
def test_dot_venv(root: Path) -> None:
    (root / "pyproject.toml").write_text("[project]\n")
    with pytest.raises(ProjectEnvironmentError, match="--python"):
        resolve_interpreter(None, root=root)
    python = make_executable(root / ".venv/bin/python")
    assert resolve_interpreter(None, root=root) == [str(python)]


def test_subprocess_env_hides_own_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "prefix", "/hook")
    monkeypatch.setenv("VIRTUAL_ENV", "/hook")
    monkeypatch.setenv("PYTHONHOME", "/hook")
    monkeypatch.setenv("PATH", os.pathsep.join(["/hook/bin", "/usr/bin"]))
    env = get_subprocess_env()
    assert env["PATH"] == "/usr/bin"
    assert not {"VIRTUAL_ENV", "PYTHONHOME"} & env.keys()


def test_module_origins() -> None:
    names = ["ast", "assorted_hooks", "inspect_modules", "does_not_exist"]
    response = run_probe(
        [sys.executable], "inspect_environment", request={"modules": names}
    )
    assert response["origins"] == {
        "assorted_hooks": str(PROBES.parent),
        # The directory of the probes is not importable.
        "inspect_modules": None,
        "does_not_exist": None,
    }


@pytest.fixture(scope="module")
def foreign_python(tmp_path_factory: pytest.TempPathFactory) -> Path:
    r"""Create an environment with a package that is unavailable to the hooks."""
    venv = tmp_path_factory.mktemp("foreign") / "env"
    subprocess.run([sys.executable, "-m", "venv", "--without-pip", venv], check=True)
    (site_packages,) = venv.glob("lib/python*/site-packages")
    (site_packages / "foreign_module.py").write_text("answer = 42\n")
    info = site_packages / "foreign_dist-2.0.dist-info"
    info.mkdir()
    (info / "METADATA").write_text(
        "Metadata-Version: 2.1\nName: foreign-dist\nVersion: 2.0\n"
    )
    (info / "RECORD").write_text("foreign_module.py,,\n")
    return venv / "bin" / "python"


@pytest.mark.parametrize("explicit", [True, False])
def test_hooks_use_environment_of_project(
    root: Path,
    foreign_python: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    explicit: bool,
) -> None:
    monkeypatch.chdir(root)
    if explicit:
        args = ["--python", str(foreign_python)]
    else:
        args = []
        shutil.copytree(foreign_python.parents[1], root / ".venv", symlinks=True)

    package = root / "src" / "example"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text(
        "from foreign_module import answer\n__all__ = ['answer']\n"
    )
    pyproject = root / "pyproject.toml"
    pyproject.write_text(
        '[project]\nname = "example"\ndependencies = ["foreign-dist>=1.0"]\n'
    )
    (root / "tests").mkdir()

    check_clean_interface.main(["src/example/__init__.py", *args])
    with pytest.warns(UserWarning, match="No development requirements"):
        check_requirements_used.main(["pyproject.toml", *args])
    with pytest.raises(SystemExit):
        update_requirements.main(["pyproject.toml", *args])
    assert "foreign-dist>=2.0" in pyproject.read_text()


def test_failing_interpreter(tmp_path: Path) -> None:
    python = tmp_path / "python"
    python.write_text("#!/bin/sh\necho broken interpreter >&2\nexit 3\n")
    python.chmod(0o755)
    with pytest.raises(project_env.ProjectEnvironmentError, match="broken interpreter"):
        run_probe([str(python)], "inspect_environment", request={"modules": []})
