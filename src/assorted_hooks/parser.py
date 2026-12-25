r"""Provide type checked argument parsing.

Based on plain argparse, powered by dataclass_transform.

Example:
    @cli_options
    class Options:
        r"Description of the program."

        files: list[str] = arg(nargs="+", help="One or multiple files.")
        recursive: bool = arg(default=False, help="Recurse into folders.")

    options = parse_args(Options, argv)

- Fields without default are positional, fields with default are `--options`.
- `bool` creates a `--flag / --no-flag` pair.
- `list[T]` accepts multiple values, `Literal[...]` restricts the choices.
"""

__all__ = [
    # Functions
    "arg",
    "cli_options",
    "make_parser",
    "parse_args",
]

import dataclasses
from argparse import (
    ArgumentDefaultsHelpFormatter,
    ArgumentParser,
    BooleanOptionalAction,
)
from collections.abc import Callable, Sequence
from inspect import cleandoc
from types import NoneType, UnionType
from typing import (
    TYPE_CHECKING,
    Any,
    Literal,
    Union,
    dataclass_transform,
    get_args,
    get_origin,
    get_type_hints,
    overload,
)

if TYPE_CHECKING:
    from _typeshed import DataclassInstance

_KEY = "argparse"


@overload
def arg[T](
    *flags: str,
    default: T,
    help: str,
    positional: bool = ...,
    repr: bool = ...,
    metavar: str | None = ...,
) -> T: ...
@overload
def arg[T](
    *flags: str,
    default_factory: Callable[[], T],
    help: str,
    nargs: Literal["*", "+"] | None = ...,
    action: Literal["append", "extend"] | None = ...,
    metavar: str | None = ...,
) -> T: ...
@overload
def arg(
    *,
    help: str,
    nargs: Literal["*", "+"] | None = ...,
    metavar: str | None = ...,
) -> Any: ...
def arg(
    *flags: str,
    help: str,  # noqa: A002
    default: Any = dataclasses.MISSING,
    default_factory: Any = dataclasses.MISSING,
    positional: bool = False,
    repr: bool = True,  # noqa: A002
    **kwargs: Any,
) -> Any:
    r"""Like `dataclasses.field`, but with the options of `add_argument`.

    Args:
        flags: Additional names, like `"-e"`.
        help: The help text.
        default: The default value.
        default_factory: Creates the default value, needed for lists.
        positional: Makes an argument with default positional (`nargs="?"`).
        repr: Whether to show the value in the `repr`, disable for secrets.
        kwargs: Passed to `add_argument`.
    """
    settings = {k: v for k, v in kwargs.items() if v is not None}
    return dataclasses.field(
        default=default,
        default_factory=default_factory,
        repr=repr,
        metadata={_KEY: (flags, positional, {"help": help, **settings})},
    )


@dataclass_transform(kw_only_default=True, frozen_default=True, field_specifiers=(arg,))
def cli_options[T](cls: type[T], /) -> type[T]:
    r"""Create a frozen, keyword-only dataclass that `parse_args` can fill."""
    doc = cls.__doc__
    new = dataclasses.dataclass(frozen=True, slots=True, kw_only=True)(cls)
    # Without docstring, dataclass uses the signature, which would end up in --help.
    new.__doc__ = doc
    return new


def _add_field(
    parser: ArgumentParser, field: dataclasses.Field[Any], hint: Any
) -> None:
    r"""Add a single field to the parser."""
    if _KEY not in field.metadata:
        raise TypeError(f"Field {field.name!r} must be declared with `arg(...)`.")
    flags, positional, settings = field.metadata[_KEY]
    kwargs: dict[str, Any] = dict(settings)

    # determine the default value
    required = False
    if field.default is not dataclasses.MISSING:
        kwargs["default"] = field.default
    elif field.default_factory is not dataclasses.MISSING:
        kwargs["default"] = field.default_factory()
    else:
        required = True

    # unwrap `T | None`
    if get_origin(hint) in {Union, UnionType}:
        members = [tp for tp in get_args(hint) if tp is not NoneType]
        hint = members[0] if len(members) == 1 else hint

    # determine the type
    if hint is bool:
        kwargs["action"] = BooleanOptionalAction
    else:
        if get_origin(hint) is list:
            (hint,) = get_args(hint)
            if "action" not in kwargs:
                kwargs.setdefault("nargs", "*")
        if get_origin(hint) is Literal:
            kwargs["choices"] = get_args(hint)
            hint = type(kwargs["choices"][0])
        if not isinstance(hint, type):
            raise TypeError(f"Field {field.name!r} has unsupported type {hint!r}.")
        kwargs["type"] = hint

    if required or positional:
        if hint is bool or flags:
            raise TypeError(f"Field {field.name!r} cannot be a positional argument.")
        if not required:
            kwargs.setdefault("nargs", "?")
        parser.add_argument(field.name, **kwargs)
    else:
        name = f"--{field.name.replace('_', '-')}"
        parser.add_argument(name, *flags, dest=field.name, **kwargs)


def make_parser(
    cls: type[DataclassInstance], /, *, allow_abbrev: bool = True
) -> ArgumentParser:
    r"""Create the `ArgumentParser` for a class decorated with `cli_options`."""
    parser = ArgumentParser(
        description=cleandoc(cls.__doc__ or ""),
        formatter_class=ArgumentDefaultsHelpFormatter,
        allow_abbrev=allow_abbrev,
    )
    hints = get_type_hints(cls)
    for field in dataclasses.fields(cls):
        _add_field(parser, field, hints[field.name])
    return parser


def parse_args[T: DataclassInstance](
    cls: type[T], argv: Sequence[str] | None = None, /, *, allow_abbrev: bool = True
) -> T:
    r"""Parse the command line arguments into an instance of `cls`."""
    parser = make_parser(cls, allow_abbrev=allow_abbrev)
    return cls(**vars(parser.parse_args(argv)))
