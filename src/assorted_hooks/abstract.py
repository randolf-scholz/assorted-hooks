r"""Error records, callback protocols, configuration, and file runners for checks."""

__all__ = [
    "ASTCheck",
    "ASTCheckPlan",
    "ASTRule",
    "Check",
    "CheckResult",
    "Error",
    "ErrorProtocol",
    "PerFileIgnore",
    "RuleSettings",
    "check_files",
    "resolve_ast_checks",
]

import logging
from ast import AST
from collections.abc import Callable, Generator, Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Protocol


class ErrorProtocol(Protocol):
    r"""Describe a violation at a source location."""

    @property
    def filename(self) -> str: ...

    @property
    def lineno(self) -> int: ...

    @property
    def code(self) -> str: ...

    @property
    def message(self) -> str: ...


@dataclass(frozen=True, slots=True)
class Error:
    r"""Record a rule violation and its source location."""

    filename: str
    lineno: int
    code: str
    message: str


class Check[**Params](Protocol):
    r"""Yield errors from a check with the given parameter list."""

    def __call__(
        self, *args: Params.args, **kwargs: Params.kwargs
    ) -> Generator[ErrorProtocol]: ...


@dataclass(frozen=True, slots=True)
class CheckResult:
    r"""Count violations from completed files and record failed file checks."""

    violation_count: int
    failures: tuple[tuple[Path, Exception], ...] = ()

    def raise_for_failures(self) -> None:
        r"""Raise the original file check exceptions together, if any."""
        if self.failures:
            details = "\n".join(f"{file}: {exc}" for file, exc in self.failures)
            raise ExceptionGroup(
                f"Checking the following files failed!\n{details}",
                [exc for _, exc in self.failures],
            )


class ASTCheck(Protocol):
    r"""Yield errors from a parsed Python source file."""

    def __call__(self, tree: AST, /, *, filename: str) -> Generator[ErrorProtocol]: ...


@dataclass(frozen=True, slots=True)
class ASTRule:
    r"""Register a factory that validates options and binds them to an AST check.

    The configured check yields errors with the rule's registry code.
    """

    configure: Callable[[Mapping[str, object]], ASTCheck]
    enabled_by_default: bool = True


@dataclass(frozen=True, slots=True)
class RuleSettings:
    r"""Override enablement and individual options for a rule."""

    enabled: bool | None = None
    options: Mapping[str, object] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class PerFileIgnore:
    r"""Skip the listed rule codes on paths matching a case-sensitive fnmatch pattern.

    Wildcards can match across path separators.
    """

    pattern: str
    codes: frozenset[str]


@dataclass(frozen=True, slots=True)
class ASTCheckPlan:
    r"""Hold enabled AST checks and the file patterns that suppress them."""

    checks: tuple[tuple[str, ASTCheck], ...]
    per_file_ignores: tuple[PerFileIgnore, ...] = ()

    def checks_for_file(self, filename: str, /) -> Iterator[tuple[str, ASTCheck]]:
        r"""Yield applicable checks for a project-relative path with slash separators."""
        ignored = {
            code
            for ignore in self.per_file_ignores
            if fnmatchcase(filename, ignore.pattern)
            for code in ignore.codes
        }
        for code, check in self.checks:
            if code not in ignored:
                yield code, check


def resolve_ast_checks(
    rules: Mapping[str, ASTRule],
    /,
    *settings: Mapping[str, RuleSettings],
    per_file_ignores: Iterable[PerFileIgnore] = (),
) -> ASTCheckPlan:
    r"""Configure registered rules in order, with later settings taking precedence.

    Supply project settings before CLI overrides. Each rule factory provides its
    option defaults and validates the merged options, including for disabled rules.
    """
    ignores = tuple(per_file_ignores)
    configured_codes = {code for layer in settings for code in layer}
    ignored_codes = {code for ignore in ignores for code in ignore.codes}
    if unknown := (configured_codes | ignored_codes) - rules.keys():
        raise ValueError(f"Unknown rule codes: {', '.join(sorted(unknown))}")

    checks = []
    for code, rule in rules.items():
        enabled = rule.enabled_by_default
        options: dict[str, object] = {}
        for layer in settings:
            if (rule_settings := layer.get(code)) is None:
                continue
            if rule_settings.enabled is not None:
                enabled = rule_settings.enabled
            options.update(rule_settings.options)

        try:
            check = rule.configure(options)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Invalid options for rule {code}: {exc}") from exc
        if enabled:
            checks.append((code, check))

    return ASTCheckPlan(tuple(checks), ignores)


def check_files(
    files: Iterable[Path],
    checker: Check[[Path]],
    /,
    *,
    report: Callable[[ErrorProtocol], None] | None = None,
) -> CheckResult:
    r"""Apply a check to each file and return the total and any file failures.

    Count and optionally report a file's violations once its checker finishes.
    Continue with the next file when calling or iterating the checker fails.
    """
    logger = logging.getLogger(__name__)
    violation_count = 0
    failures: list[tuple[Path, Exception]] = []
    for file in files:
        logger.debug('Checking "%s:0"', file)
        try:
            errors = list(checker(file))
        except Exception as exc:  # ruff: ignore[BLE001]
            failures.append((file, exc))
            continue

        violation_count += len(errors)
        if report is not None:
            for error in errors:
                report(error)

    return CheckResult(violation_count, tuple(failures))
