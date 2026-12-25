# Changelog

- 2026-12-25: Glob patterns with folders, like `src/**/*.py`, are now supported by all hooks that accept file patterns.
  Previously, most hooks ignored the folder and searched for `*.py` in the current directory.
  Files that are selected more than once are only checked once.
- 2026-12-25: Every hook script now provides an `Options` class. When used from Python, `check_file` of `check-signatures`
  and `check-dunder-all`, and `check_pyproject` of `check-requirements-used` and `check-requirements-maintained`
  take `options=Options(...)` instead of individual keyword arguments.
- 2026-12-25: Changes to `check-archived-hooks` and `check-resolved-github-issues`:
  - Both hooks now authenticate with the environment variable `GITHUB_TOKEN`, if it is set.
  - The `--auth` option of `check-resolved-github-issues` is no longer ignored.
  - Repository names that contain dots, like `owner/foo.nvim`, are now supported.
  - Replaced the `pygithub` dependency with `httpx2`.
- 2026-12-25: Changes to `check-signatures`:
  - `__post_init__` is ignored.
  - `**kwargs` can be combined with regular arguments, like `def f(self, x, **kwargs)`.
    Arguments before `*args`, except `self` and `cls`, must still be positional-only.
  - Dunder methods with a single argument, like `def __eq__(self, other)`, must use positional-only arguments.
    Methods that can receive keyword arguments, like `__init_subclass__`, `__replace__` and `__array__`, are exempt.
    Use `--exclude-names NAME` to exempt additional methods.
  - `--fix` now also makes arguments with default values positional-only in dunder methods.
  - Replaced `--ignore-names A B` with `--exclude-names A --exclude-names B`,
    and `--ignore-decorators A B` with `--exclude-decorators A --exclude-decorators B`.
  - Removed `--max-args`, use `--max-positional-args` instead.
  - Removed `--max-positional-args-exclude`, use `--exclude-names` instead.
  - Removed `--ignore-dunder`, use `--no-check-dunder-positional-only` or `--exclude-names` instead.
  - Removed `--allow-mixed-args`, mixing positional-only and regular arguments is always allowed.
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
