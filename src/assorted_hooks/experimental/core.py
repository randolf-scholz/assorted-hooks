r"""Resolve rule configuration and define the execution entry points."""

__all__ = [
    "build_file_checker",
    "check_ast",
    "compile_regex_checks",
    "read_inline_suppressions",
    "resolve_rules",
]

from collections.abc import Iterable, Iterator, Mapping, Sequence
from pathlib import Path

from assorted_hooks.experimental.abstract import (
    ASTRule,
    Check,
    CheckPlan,
    ConfiguredASTRule,
    ConfiguredRegexRule,
    ConfiguredRule,
    ErrorProtocol,
    InlineSuppressions,
    PerFileIgnore,
    RegexCheck,
    RegexRule,
    RegexScanner,
    RuleDefinition,
    RuleOptions,
    RuleSettings,
    SourceFile,
)


def _configure_regex(rule: RegexRule, options: RuleOptions) -> RegexCheck:
    check = rule.check
    if isinstance(check, RegexCheck):
        if options:
            raise ValueError("This rule has no configurable options.")
        return check
    return check(options)


def resolve_rules(
    rules: Iterable[RuleDefinition],
    /,
    *settings: Mapping[str, RuleSettings],
    per_file_ignores: Iterable[PerFileIgnore] = (),
) -> CheckPlan:
    r"""Bind rule options once, with later settings taking precedence.

    Supply project settings before CLI overrides. Validate settings and ignore
    codes against the full registry, including disabled rules.
    """
    registry = {}
    for rule in rules:
        code = rule.info.code
        if code in registry:
            raise ValueError(f"Duplicate rule code {code!r}")
        registry[code] = rule

    ignores = tuple(per_file_ignores)
    configured_codes = {code for layer in settings for code in layer}
    ignored_codes = {code for ignore in ignores for code in ignore.codes}
    if unknown := (configured_codes | ignored_codes) - registry.keys():
        raise ValueError(f"Unknown rule codes: {', '.join(sorted(unknown))}")

    ast_rules: list[ConfiguredASTRule] = []
    regex_rules: list[ConfiguredRegexRule] = []
    for code, rule in registry.items():
        enabled = rule.info.enabled_by_default
        options: dict[str, object] = {}
        for layer in settings:
            if (rule_settings := layer.get(code)) is None:
                continue
            if rule_settings.enabled is not None:
                enabled = rule_settings.enabled
            options.update(rule_settings.options)

        try:
            if isinstance(rule, ASTRule):
                create_handlers = rule.configure(options)
                if enabled:
                    ast_rules.append(ConfiguredRule(rule.info, create_handlers))
            else:
                regex_check = _configure_regex(rule, options)
                if enabled:
                    regex_rules.append(ConfiguredRule(rule.info, regex_check))
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Invalid options for rule {code}: {exc}") from exc

    return CheckPlan(tuple(ast_rules), tuple(regex_rules), ignores)


def check_ast(
    _source: SourceFile, _rules: Sequence[ConfiguredASTRule], /
) -> Iterator[ErrorProtocol]:
    r"""Parse the source once and dispatch enter and leave callbacks in one walk.

    Instantiate each rule's handlers per file and attach the rule code and source
    filename to each finding.
    """
    raise NotImplementedError("The shared AST engine is a stub.")


def compile_regex_checks(_rules: Sequence[ConfiguredRegexRule], /) -> RegexScanner:
    r"""Compile a scanner once for the configured regex rules.

    A combined pattern may locate candidate lines for compatible rules. Preserve
    the matches each rule would produce on its own, including overlapping matches
    from different rules.
    """
    raise NotImplementedError("The shared regex engine is a stub.")


def read_inline_suppressions(_source: SourceFile, /) -> InlineSuppressions:
    r"""Read rule codes from comment directives keyed by one-based line number."""
    raise NotImplementedError("The inline suppression reader is a stub.")


def build_file_checker(_plan: CheckPlan, _root: Path, /) -> Check[[Path]]:
    r"""Prepare a file checker for use with `abstract.check_files`.

    Compile the regex scanner once for the plan. For each file, apply the rule
    patterns and per-file ignores relative to the project root, and load the
    source once when any rules apply. Feed it to both engines and filter their
    errors using inline suppressions before yielding them.
    """
    raise NotImplementedError("The shared file checker is a stub.")
