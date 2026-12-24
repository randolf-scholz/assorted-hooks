# Changelog

- 2026-12-24: `check-clean-interface`, `check-requirements-used` and `update-requirements` now use `language: python`.
  They run in an isolated environment and query the project's interpreter, which can be selected with `--python`.
  - By default, `uv run --no-sync` is used for `uv` projects, and `.venv` otherwise.
  - Activated environments in other locations are no longer detected, use `--python` instead.
  - The hooks require Python 3.15, but the project's interpreter can be Python 3.12 or newer.
  - The scripts `src/<hook>.py` were removed, use the commands of the same name as the hooks instead.
  - `update-requirements` no longer changes requirements that exclude the installed version, like `package>=1,<2`,
    and now also updates lower bounds that are not listed first, like `package<3,>=1`.
  - `update-requirements` now uses `tomlkit`, and supports all TOML layouts, like `project.dependencies = [...]`.
  - `check-requirements-used` no longer reports modules in `--module-dir` as undeclared, supports private names in
    `import-names`, like `"module; private"`, and reports each problem only once.
  - The `--silent` option of `check-requirements-used` has no effect anymore.
- 2024-11-16: Refactoring
- 2024-11-07: Added `check-archived-hooks` hook.
- 2024-04-04: Added default ignore of rule 9 and 17 to chktex.
- 2024-03-31: Added `python-rename-axes-axis` hook.
- 2024-03-14: Made `check-seperator-length` applicable to all text files.
