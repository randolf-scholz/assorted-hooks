r"""Rule definitions, callback protocols, and results for file checks."""

__all__ = [
    "ASTCheck",
    "ASTHandlerFactory",
    "ASTHandlers",
    "ASTRule",
    "Check",
    "CheckPlan",
    "CheckResult",
    "ConfiguredASTRule",
    "ConfiguredRegexRule",
    "ConfiguredRule",
    "Error",
    "ErrorProtocol",
    "Finding",
    "InlineSuppressions",
    "NodeCheck",
    "NodeChecks",
    "PerFileIgnore",
    "RegexCheck",
    "RegexMatchHandler",
    "RegexRule",
    "RegexScanner",
    "Rule",
    "RuleDefinition",
    "RuleInfo",
    "RuleOptions",
    "RuleSettings",
    "SourceFile",
    "check_files",
]

import logging
from ast import AST
from collections.abc import Callable, Generator, Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from re import NOFLAG, Match, RegexFlag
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
class RuleInfo:
    r"""Metadata shared by rule definitions.

    The code identifies the rule in configuration, diagnostics, and suppressions.
    File patterns match project-relative paths. An empty tuple accepts every file
    supported by the rule's engine.
    """

    code: str
    description: str
    enabled_by_default: bool = True
    file_patterns: tuple[str, ...] = ()


class Rule(Protocol):
    r"""Expose rule metadata to configuration and reporting consumers."""

    @property
    def info(self) -> RuleInfo: ...


@dataclass(frozen=True, slots=True)
class SourceFile:
    r"""Hold decoded source with its path and project-relative diagnostic filename."""

    path: Path
    filename: str
    text: str


@dataclass(frozen=True, slots=True)
class Finding:
    r"""Describe a violation on a one-based line within the source file."""

    lineno: int
    message: str


type RuleOptions = Mapping[str, object]
type NodeCheck = Callable[[AST, SourceFile], Iterable[Finding]]
type NodeChecks = Mapping[type[AST], tuple[NodeCheck, ...]]


@dataclass(frozen=True, slots=True)
class ASTHandlers:
    r"""Hold callbacks keyed by the node type for each traversal event."""

    enter: NodeChecks
    leave: NodeChecks = field(default_factory=dict)


type ASTHandlerFactory = Callable[[], ASTHandlers]


@dataclass(frozen=True, slots=True)
class ASTRule:
    r"""Bind options once and create AST handlers for each file."""

    info: RuleInfo
    configure: Callable[[RuleOptions], ASTHandlerFactory]


class RegexMatchHandler(Protocol):
    r"""Handle a match and its one-based starting line in the source file."""

    def __call__(
        self, match: Match[str], source: SourceFile, /, *, lineno: int
    ) -> Iterable[Finding]: ...


@dataclass(frozen=True, slots=True)
class RegexCheck:
    r"""Describe how to match source and report each match.

    With `linewise` enabled, match each line separately with its terminator removed.
    Without a match callback, report `message` at the start of each match.
    """

    pattern: str
    message: str
    flags: RegexFlag = NOFLAG
    linewise: bool = True
    on_match: RegexMatchHandler | None = None


@dataclass(frozen=True, slots=True)
class RegexRule:
    r"""Declare a regex check or supply a factory for configurable patterns."""

    info: RuleInfo
    check: RegexCheck | Callable[[RuleOptions], RegexCheck]


type RuleDefinition = ASTRule | RegexRule


@dataclass(frozen=True, slots=True)
class ConfiguredRule[Implementation]:
    r"""Associate shared rule metadata with an option-bound implementation."""

    info: RuleInfo
    check: Implementation


type ConfiguredASTRule = ConfiguredRule[ASTHandlerFactory]
type ConfiguredRegexRule = ConfiguredRule[RegexCheck]


class RegexScanner(Protocol):
    r"""Report matches for the selected rules using a reusable compiled scanner."""

    def __call__(
        self, source: SourceFile, /, *, codes: frozenset[str]
    ) -> Iterable[ErrorProtocol]: ...


type InlineSuppressions = Mapping[int, frozenset[str]]


@dataclass(frozen=True, slots=True)
class RuleSettings:
    r"""Override enablement and individual options for a rule."""

    enabled: bool | None = None
    options: RuleOptions = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class PerFileIgnore:
    r"""Skip the listed rule codes on paths matching a case-sensitive fnmatch pattern.

    Wildcards can match across path separators.
    """

    pattern: str
    codes: frozenset[str]


@dataclass(frozen=True, slots=True)
class CheckPlan:
    r"""Hold enabled rules with bound options and project-relative file ignores."""

    ast_rules: tuple[ConfiguredASTRule, ...] = ()
    regex_rules: tuple[ConfiguredRegexRule, ...] = ()
    per_file_ignores: tuple[PerFileIgnore, ...] = ()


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
