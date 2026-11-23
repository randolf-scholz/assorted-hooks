# update-requirements

**NOTE:** THIS HOOK IS SET TO MANUAL BY DEFAULT. RUN VIA

```bash
pre-commit run --hook-stage manual pyproject-update-deps
```

Updates dependencies in `pyproject.toml`.

Versions are compared and normalized according to [PEP 440](https://peps.python.org/pep-0440/).

- `"package>=version"` ⟶ `"package>=currently_installed"`

Supported configuration: `[project]` dependencies, `[project.optional-dependencies]`, and `[dependency-groups]`.

## Additional Arguments
