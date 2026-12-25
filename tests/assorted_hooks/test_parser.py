r"""Tests for `assorted_hooks.parser`."""

from typing import Literal

import pytest

from assorted_hooks.parser import arg, cli_options, make_parser, parse_args


@cli_options
class Base:
    r"""Shared options."""

    python: str | None = arg(default=None, help="Interpreter.")


@cli_options
class Options(Base):
    r"""Demo program."""

    files: list[str] = arg(nargs="+", help="Files.")
    max_args: int = arg(default=2, help="Maximum.")
    check_all: bool = arg("-c", default=True, help="Check all.")
    exclude: list[str] = arg("-e", default_factory=list, nargs="+", help="Skip.")
    ignore: list[str] = arg(default_factory=list, help="Ignore.")
    names: list[str] = arg(
        default_factory=lambda: ["x"], action="append", metavar="NAME", help="Names."
    )
    mode: Literal["a", "b"] = arg(default="a", help="Mode.")


@cli_options
class OptionalPositional:
    r"""Positional argument with default."""

    file: str = arg(default="prek.toml", positional=True, help="File.")


def test_defaults() -> None:
    assert parse_args(Options, ["f"]) == Options(files=["f"])
    assert Options(files=["f"]).names == ["x"]


def test_all_shapes() -> None:
    argv = "f g --python p --max-args 5 --no-check-all -e a b --ignore --names y"
    assert parse_args(Options, [*argv.split(), "--mode", "b"]) == Options(
        files=["f", "g"],
        python="p",
        max_args=5,
        check_all=False,
        exclude=["a", "b"],
        ignore=[],
        names=["x", "y"],
        mode="b",
    )


def test_append_does_not_leak_between_calls() -> None:
    parse_args(Options, ["f", "--names", "y"])
    assert parse_args(Options, ["f"]).names == ["x"]


def test_optional_positional() -> None:
    assert parse_args(OptionalPositional, []).file == "prek.toml"
    assert parse_args(OptionalPositional, ["other"]).file == "other"


@pytest.mark.parametrize(
    "argv",
    [[], ["f", "--max-args", "x"], ["f", "--mode", "c"], ["f", "--unknown"]],
)
def test_invalid(argv: list[str]) -> None:
    with pytest.raises(SystemExit) as exc_info:
        parse_args(Options, argv)
    assert exc_info.value.code == 2


def test_description() -> None:
    @cli_options
    class NoDocstring(Base):
        value: int = arg(default=1, help="Value.")

    assert make_parser(Options).description == "Demo program."
    # neither the generated signature, nor the docstring of the base class
    assert not make_parser(NoDocstring).description


def test_repr_hides_secrets() -> None:
    @cli_options
    class Secret:
        auth: str | None = arg(default=None, repr=False, help="Token.")

    options = parse_args(Secret, ["--auth", "hunter2"])
    assert options.auth == "hunter2"
    assert "hunter2" not in repr(options)


def test_unsupported_type() -> None:
    @cli_options
    class Bad:
        value: int | str = arg(default=1, help="Bad.")

    with pytest.raises(TypeError, match="unsupported type"):
        parse_args(Bad, [])


def test_field_without_argument() -> None:
    @cli_options
    class Bad:
        value: int = 1

    with pytest.raises(TypeError, match="must be declared"):
        parse_args(Bad, [])
