"""The command model: configured commands and the runs of them (ADR-0011).

The format readers and the command tree produce these frozen dataclasses, and the
command line, interactive mode and the runners use only them (ADR-0011 rule 1). They
have the keys and defaults of ADR-0011: `CommandSpec` of rule 4, `ParamSpec`,
`ChoiceSpec` and `ChoicesFrom` of rule 6, and `Invocation` of rule 11, which converts
to and from JSON. `Origin`, from `flex_cli.core.config.merge`, is where a file sets a
value (ADR-0010 rule 4).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, TypeAlias, TypeGuard, get_args

from ..core.config.merge import Origin as Origin

Scalar: TypeAlias = str | int | float | bool
"""One value: of a parameter, of a default or of a choice."""

ParamValue: TypeAlias = Scalar | tuple[Scalar, ...]
"""The value of a parameter: a scalar, or a tuple of them for a `multiple` one."""

ParamType: TypeAlias = Literal[
    "string", "integer", "number", "boolean", "choice", "path", "secret"
]
"""The types of parameters (ADR-0011 rule 6)."""

OutputMode: TypeAlias = Literal["stream", "lines", "json"]
"""What a command does with its output (ADR-0011 rule 12)."""

OutputFormat: TypeAlias = Literal["text", "json"]
"""How flex-cli prints results, `--output text` or `--output json` (ADR-0012)."""

BUILTIN_KINDS: tuple[str, ...] = (
    "group",
    "exec",
    "shell",
    "python",
    "sequence",
    "alias",
)
"""The kinds of commands of ADR-0011 rule 5. Plugins add others."""

INVOCATION_VERSION = 1
"""The `invocation_version` that `Invocation.to_json` writes and `from_json` reads."""


@dataclass(frozen=True)
class ChoiceSpec:
    """A value that a parameter allows or suggests, from `choices`.

    With `type: choice`, a parameter accepts only the values of its choices; with
    another type, they are suggestions. `label`, if given, is what prompts and
    completion show for the value.
    """

    value: Scalar
    label: str | None = None


@dataclass(frozen=True)
class ChoicesFrom:
    """Where the choices of a parameter come from when it is used: `choices_from`.

    Exactly one of `command` and `provider` is set:

    - `command`: a command line, run without a shell. Each line of its output,
      stripped of the characters in `strip` (of whitespace when `strip` is None, as
      `str.strip` does), is a choice, unless it is empty.
    - `provider`: the name of a plugin's choice provider, which gets `options`, the
      other keys of `choices_from`.
    """

    command: str | None = None
    strip: str | None = None
    provider: str | None = None
    options: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ParamSpec:
    """A parameter of a command (ADR-0011 rule 6).

    Attributes:
        name: The option `--<name>`, or the name of the positional argument.
        type: `string`, `integer`, `number`, `boolean`, `choice`, `path` or `secret`.
        positional: Whether it is a positional argument, in the order the
            parameters are declared, instead of an option.
        short: One letter, accepted as the option `-<letter>`.
        description: The help text.
        prompt: The prompt text; `prompt_text` gives the one to show.
        required: Whether the command needs a value.
        default: The default value. A string is a template.
        choices: The values that `type: choice` accepts, or suggestions.
        choices_from: Where more choices come from.
        env: The environment variable that supplies the value.
        remember: Whether the last value used in the project pre-fills it; never
            for a `secret` parameter.
        multiple: Whether it accepts several values.
        render: How the value is passed when no placeholder uses it: a template with
            `{{ value }}`, or a list of templates for `exec`. None passes the value
            alone, and nothing for a boolean.
    """

    name: str
    type: ParamType = "string"
    positional: bool = False
    short: str | None = None
    description: str = ""
    prompt: str = ""
    required: bool = False
    default: ParamValue | None = None
    choices: tuple[ChoiceSpec, ...] = ()
    choices_from: ChoicesFrom | None = None
    env: str | None = None
    remember: bool = False
    multiple: bool = False
    render: str | tuple[str, ...] | None = None

    @property
    def prompt_text(self) -> str:
        """The text to prompt with: `prompt`, else `description`, else `name`."""
        return self.prompt or self.description or self.name


@dataclass(frozen=True)
class CommandSpec:
    """A configured command (ADR-0011 rules 4 and 5).

    `kind` tells which of the other attributes apply, as the table of rule 4 says.
    Templates are kept as they are written; the runners render them.

    Attributes:
        path: The names of the groups that contain the command, then its name.
        kind: `group`, `exec`, `shell`, `python`, `sequence`, `alias` (see
            `BUILTIN_KINDS`) or a kind that a plugin adds.
        description: The one-line summary of listings and completion.
        help: The longer help text.
        hidden: Whether help and completion leave it out; it still runs.
        commands: The children of a `group`, by name.
        base: The argument vector of the external command that a `group` wraps.
        info: The command line whose output lines the interactive prompt shows in
            the context of a `group`.
        params: The parameters of a runnable kind, in declaration order.
        run: The argument vector of an `exec` command; each item is a template.
        script: The shell snippet of a `shell` command, a template.
        shell: The interpreter of a `shell` command.
        target: The `package.module:attribute` of a `python` command.
        steps: The command lines that a `sequence` runs in order.
        continue_on_error: Whether a `sequence` runs the remaining steps after a
            failure.
        to: The command line that an `alias` stands for.
        cwd: The working directory of a runnable kind, a template. A relative path
            is relative to the cwd of the invocation.
        env: The environment variables that a runnable kind sets, as templates.
        variables: The template variables of the command and its children.
        output: What a runnable kind does with its output: `stream`, `lines` or
            `json`.
        echo: Whether interactive mode prints `Command: ...` before running it.
        extra: The keys that a plugin's kind defines, as its schema allows them.
        origins: Where the command is set: each file that sets or changes it, in
            merge order.
    """

    path: tuple[str, ...]
    kind: str
    description: str = ""
    help: str = ""
    hidden: bool = False
    commands: Mapping[str, CommandSpec] = field(default_factory=dict)
    base: tuple[str, ...] = ()
    info: str | None = None
    params: tuple[ParamSpec, ...] = ()
    run: tuple[str, ...] = ()
    script: str | None = None
    shell: str = "sh"
    target: str | None = None
    steps: tuple[str, ...] = ()
    continue_on_error: bool = False
    to: str | None = None
    cwd: str | None = None
    env: Mapping[str, str] = field(default_factory=dict)
    variables: Mapping[str, Any] = field(default_factory=dict)
    output: OutputMode = "stream"
    echo: bool = True
    extra: Mapping[str, Any] = field(default_factory=dict)
    origins: tuple[Origin, ...] = ()

    @property
    def name(self) -> str:
        """The command's name, the last element of its path."""
        return self.path[-1] if self.path else ""


@dataclass(frozen=True)
class Invocation:
    """One run of a command, with everything that its runner needs (ADR-0011 rule 11).

    Attributes:
        path: The path of the command in the command tree.
        values: The values of the parameters, by name. A parameter without a value
            isn't in it.
        extra_args: The pass-through arguments.
        cwd: The working directory; None for the cwd of the process that runs it.
        env: The environment variables to set.
        allow_input: Whether the run may prompt. A run without input needs no
            terminal.
        output: How flex-cli prints the result: `text` or `json`.
    """

    path: tuple[str, ...]
    values: Mapping[str, ParamValue] = field(default_factory=dict)
    extra_args: tuple[str, ...] = ()
    cwd: Path | None = None
    env: Mapping[str, str] = field(default_factory=dict)
    allow_input: bool = False
    output: OutputFormat = "text"

    def to_json(self) -> dict[str, Any]:
        """The invocation as a JSON object, made of the values that `json.dumps` writes.

        It has `"invocation_version": 1` and every attribute: tuples become lists and
        `cwd` a string or null. Secret values are included as they are.
        """
        return {
            "invocation_version": INVOCATION_VERSION,
            "path": list(self.path),
            "values": {
                name: list(value) if isinstance(value, tuple) else value
                for name, value in self.values.items()
            },
            "extra_args": list(self.extra_args),
            "cwd": None if self.cwd is None else str(self.cwd),
            "env": dict(self.env),
            "allow_input": self.allow_input,
            "output": self.output,
        }

    @classmethod
    def from_json(cls, data: object) -> Invocation:
        """Read an invocation from a JSON object, as `json.loads` returns it.

        Reads what `to_json` writes. `invocation_version` and `path` are required;
        the other keys default as in the constructor. Raises ValueError when `data`
        is something else: not an object, another version, an unknown key or a value
        of the wrong type.
        """
        if not isinstance(data, Mapping):
            raise ValueError("an invocation must be a JSON object")
        version = data.get("invocation_version")
        if type(version) is not int or version != INVOCATION_VERSION:
            raise ValueError(
                f"unsupported invocation_version {version!r}, "
                f"expected {INVOCATION_VERSION}"
            )
        unknown = sorted(set(data) - _INVOCATION_KEYS, key=repr)
        if unknown:
            raise ValueError(f"unknown key {unknown[0]!r} in an invocation")
        if "path" not in data:
            raise ValueError("an invocation needs a path")
        cwd = data.get("cwd")
        if cwd is not None and not isinstance(cwd, str):
            raise ValueError("cwd must be a string or null")
        allow_input = data.get("allow_input", False)
        if not isinstance(allow_input, bool):
            raise ValueError("allow_input must be true or false")
        output = data.get("output", "text")
        if output not in get_args(OutputFormat):
            raise ValueError(f"output must be 'text' or 'json', not {output!r}")
        return cls(
            path=_strings(data["path"], "path"),
            values=_values(data.get("values", {})),
            extra_args=_strings(data.get("extra_args", []), "extra_args"),
            cwd=None if cwd is None else Path(cwd),
            env=_environment(data.get("env", {})),
            allow_input=allow_input,
            output=output,
        )


_INVOCATION_KEYS = frozenset(
    {
        "invocation_version",
        "path",
        "values",
        "extra_args",
        "cwd",
        "env",
        "allow_input",
        "output",
    }
)


def _strings(value: object, key: str) -> tuple[str, ...]:
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ValueError(f"{key} must be a list of strings")
    return tuple(value)


def _environment(value: object) -> dict[str, str]:
    if not isinstance(value, Mapping) or not all(
        isinstance(name, str) and isinstance(text, str) for name, text in value.items()
    ):
        raise ValueError("env must map names to strings")
    return dict(value)


def _values(value: object) -> dict[str, ParamValue]:
    if not isinstance(value, Mapping):
        raise ValueError("values must be a JSON object")
    values: dict[str, ParamValue] = {}
    for name, item in value.items():
        if not isinstance(name, str):
            raise ValueError(f"the names in values must be strings, not {name!r}")
        if _is_scalar(item):
            values[name] = item
        elif isinstance(item, list) and all(_is_scalar(each) for each in item):
            values[name] = tuple(item)
        else:
            raise ValueError(
                f"the value of {name!r} must be a string, a number, a boolean "
                "or a list of them"
            )
    return values


def _is_scalar(value: object) -> TypeGuard[Scalar]:
    return isinstance(value, str | int | float | bool)
