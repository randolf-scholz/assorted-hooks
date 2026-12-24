# check-clean-interface

- Checks that `dir(module)` is equal to `__all__` (i.e. that `__all__` contains all symbols defined in the module).
- By default only applies to packages (i.e.`__init__.py` files).
- Generally if something is not in `__all__` it should not be used outside the module, functions, classes and constants
  that are not exported should be given a name with a single leading underscore: `_private`

## Project Environment

The hook is installed into its own isolated environment and inspects your project by running
the project's interpreter (Python 3.12 or newer). The interpreter is determined as follows:

1. The `--python` option: a path or the name of a command.
2. If the project uses [`uv`](https://docs.astral.sh/uv/) (`uv.lock` or `[tool.uv]` exists): `uv run --no-sync python`.
   The hook never modifies `uv.lock` or the environment, so run `uv sync` beforehand.
3. The virtual environment `.venv` in the project's directory.

If none of these apply, the hook fails. Activated virtual environments are **not** detected.

```toml
{ id = "check-clean-interface", args = ["--python", "path/to/python"] }
```

## Additional Arguments
