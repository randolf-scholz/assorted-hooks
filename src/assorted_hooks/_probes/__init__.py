r"""Scripts that are executed by the interpreter of the inspected project.

Probes read a JSON request from stdin and write a JSON response to stdout.

Important:
    Unlike the rest of this package, probes run in the *user's* environment.
    They must support Python 3.12, may only use the standard library,
    and must not import `assorted_hooks`.

Each probe declares these requirements using inline script metadata (PEP 723).
The metadata is not used to create an environment: probes are started via
`python <probe>`, and never via `uv run <probe>`, since the latter would run them
in a new isolated environment instead of the environment of the project.
"""

__all__ = []
