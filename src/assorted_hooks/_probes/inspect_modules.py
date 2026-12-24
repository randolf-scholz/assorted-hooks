# /// script
# requires-python = ">=3.12"
# dependencies = []
# ///
r"""Import modules in the running interpreter and report their interface.

Request: `{"files": [<path>, ...], "load_silent": <bool>}`

See `assorted_hooks._probes` for the restrictions that apply to this file.
"""

__all__ = [
    "find_import_root",
    "get_imported_submodules",
    "inspect_file",
    "load_module",
    "main",
    "module_name_from_path",
    "redirect_output",
    "temporary_sys_path",
]

import importlib
import json
import os
import sys
import traceback
import types
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path


def find_import_root(path: Path, /) -> Path:
    r"""Walk up the tree until we find a directory that does not contain an __init__.py file."""
    current = path if path.is_dir() else path.parent
    while (current / "__init__.py").is_file():
        current = current.parent
    return current


def module_name_from_path(path: Path, /) -> str:
    r"""Get the fully qualified name of the module at the given path."""
    relative = path.relative_to(find_import_root(path))
    relative = (
        relative.parent if relative.name == "__init__.py" else relative.with_suffix("")
    )
    return ".".join(relative.parts) if relative.parts else path.stem


@contextmanager
def temporary_sys_path(path: Path, /) -> Generator[None]:
    r"""Temporarily insert a path into sys.path."""
    entry = str(path)
    if entry in sys.path:
        yield
        return
    sys.path.insert(0, entry)
    try:
        yield
    finally:
        if entry in sys.path:
            sys.path.remove(entry)


@contextmanager
def redirect_output(*, silent: bool) -> Generator[None]:
    r"""Send stdout to stderr, or discard both, including output of C extensions."""
    sys.stdout.flush()
    sys.stderr.flush()
    saved = os.dup(1), os.dup(2)
    try:
        if silent:
            devnull = os.open(os.devnull, os.O_WRONLY)
            os.dup2(devnull, 1)
            os.dup2(devnull, 2)
            os.close(devnull)
        else:
            os.dup2(2, 1)
        yield
    finally:
        sys.stdout.flush()
        sys.stderr.flush()
        for target, fd in enumerate(saved, start=1):
            os.dup2(fd, target)
            os.close(fd)


def load_module(path: Path, /) -> types.ModuleType:
    r"""Load a module from a file."""
    path = path.resolve()
    with temporary_sys_path(find_import_root(path)):
        module = importlib.import_module(module_name_from_path(path))

    # check that packages map to packages and modules to modules
    if hasattr(module, "__path__") != (path.name == "__init__.py"):
        raise ImportError("Mismatch between file type and module type!")
    if module.__file__ is None:
        raise ImportError(f"{module!r} has no __file__ ?!?!")
    return module


def get_imported_submodules(module: types.ModuleType, /) -> set[str]:
    r"""Get the names under which submodules of the current package are available."""
    package = module.__package__
    if not package:
        return set()
    prefix = f"{package}."
    lazy_type = getattr(types, "LazyImportType", None)  # Python 3.15+

    submodules = set()
    for name, value in list(vars(module).items()):
        if lazy_type is not None and type(value) is lazy_type:
            # Only resolve imports from this package, others can not be submodules.
            if prefix not in repr(value):
                continue
            try:
                value = value.resolve()  # noqa: PLW2901
            except Exception:  # noqa: S112
                continue
        if isinstance(value, types.ModuleType) and value.__name__.startswith(prefix):
            submodules.add(name)
    return submodules


def inspect_file(file: str, /) -> dict[str, object]:
    r"""Import a file and describe the resulting module."""
    try:
        module = load_module(Path(file))
        # Collect the names first, since resolving lazy imports can add new ones.
        names = list(vars(module))
        dir_names = dir(module)
        exports = getattr(module, "__all__", None)
        return {
            "file": module.__file__,
            "is_package": hasattr(module, "__path__"),
            "names": names,
            "dir_names": dir_names,
            "exports": None if exports is None else [str(name) for name in exports],
            "submodules": sorted(get_imported_submodules(module)),
        }
    except (Exception, SystemExit):
        return {"error": traceback.format_exc()}


def main() -> None:
    r"""Answer a single request."""
    # The directory of this script must not influence imports.
    here = Path(__file__).resolve().parent
    sys.path[:] = [p for p in sys.path if not p or Path(p).resolve() != here]

    request = json.load(sys.stdin)
    # Reserve the real stdout for the response, even for output during shutdown.
    with os.fdopen(os.dup(1), "w") as response:
        os.dup2(2, 1)
        with redirect_output(silent=request["load_silent"]):
            result = [inspect_file(file) for file in request["files"]]
        json.dump(result, response)


if __name__ == "__main__":
    main()
