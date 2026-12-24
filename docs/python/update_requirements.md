# update-requirements

**NOTE:** This hook has no default `stages`; set `stages = ["manual"]` in your config if you only want to run it on demand. To run it directly:

```bash
prek run update-requirements --all-files
```

Updates dependencies in `pyproject.toml`.

Versions are compared and normalized according to [PEP 440](https://peps.python.org/pep-0440/).

- `"package>=version"` ⟶ `"package>=currently_installed"`
- Requirements that exclude the installed version are not changed, e.g. `"package>=1,<2"` if version 2.5 is installed.

Supported configuration: `[project]` dependencies, `[project.optional-dependencies]`, and `[dependency-groups]`.

## Project Environment

The hook is installed into its own isolated environment and inspects your project by running
the project's interpreter (Python 3.12 or newer). The interpreter is determined as follows:

1. The `--python` option: a path or the name of a command.
2. If the project uses [`uv`](https://docs.astral.sh/uv/) (`uv.lock` or `[tool.uv]` exists): `uv run --no-sync python`.
   The hook never modifies `uv.lock` or the environment, so run `uv sync` beforehand.
3. The virtual environment `.venv` in the project's directory.

If none of these apply, the hook fails. Activated virtual environments are **not** detected.

```toml
{ id = "update-requirements", args = ["--python", "path/to/python"] }
```

## Additional Arguments
