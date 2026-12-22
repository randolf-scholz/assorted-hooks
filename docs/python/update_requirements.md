# update-requirements

**NOTE:** This hook runs as a script in the active environment, so run it with the project's virtual environment activated.
It has no default `stages`; set `stages = ["manual"]` in your config if you only want to run it on demand. To run it directly:

```bash
prek run update-requirements --all-files
```

Updates dependencies in `pyproject.toml`.

Versions are compared and normalized according to [PEP 440](https://peps.python.org/pep-0440/).

- `"package>=version"` ⟶ `"package>=currently_installed"`

Supported configuration: `[project]` dependencies, `[project.optional-dependencies]`, and `[dependency-groups]`.

## Additional Arguments
