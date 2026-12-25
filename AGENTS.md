# Agent Instructions

## Running checks

Run all Python tools through `uv run`, from the repository root. This selects the project's `.venv`, even if
`VIRTUAL_ENV` points to a different environment. Do not call tools directly (`pytest`, `.venv/bin/pytest`):
`pyrefly`, for example, may then resolve imports against the wrong environment and report false `missing-import` errors.

```bash
uv run ruff check src tests
uv run ruff format src tests
uv run mypy
uv run pyrefly check
uv run tach check
uv run pytest
```

`uv` warns that `VIRTUAL_ENV` does not match the project environment if another environment is active.
This is harmless, do not pass `--active`.
