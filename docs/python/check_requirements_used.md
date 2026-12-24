# check-requirements-used

Analyzes all `import`-statements and makes sure all third-party dependencies are listed in `pyproject.toml`.

Reads dependencies from `[project]`, `[project.optional-dependencies]`, and `[dependency-groups]`, and the `name` field from `[project]`.

Can be applied to test-dependencies as well. This catches missing implicit dependencies, for example package `panads` depends on `numpy` but `numpy` should still be listed in `pyproject.toml` if it is used explicitly.

**Note:** Requirement names can differ from how they are imported. For example `pyyaml` is imported as `yaml`. For this reason, the hook requires access to the environment of the project, where it uses `importlib.metadata` to get the package names. The code itself is only parsed, not imported.

## Project Environment

The hook is installed into its own isolated environment and inspects your project by running
the project's interpreter (Python 3.12 or newer). The interpreter is determined as follows:

1. The `--python` option: a path or the name of a command.
2. If the project uses [`uv`](https://docs.astral.sh/uv/) (`uv.lock` or `[tool.uv]` exists): `uv run --no-sync python`.
   The hook never modifies `uv.lock` or the environment, so run `uv sync` beforehand.
3. The virtual environment `.venv` in the project's directory.

If none of these apply, the hook fails. Activated virtual environments are **not** detected.

```toml
{ id = "check-requirements-used", args = ["--python", "path/to/python"] }
```

## Additional Arguments
