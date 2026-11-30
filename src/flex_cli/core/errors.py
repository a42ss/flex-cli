"""Errors and the exit codes they end flex-cli with (ADR-0006 rule 4, ADR-0009 C-14).

| Exit code | Error |
| --- | --- |
| 1 | `FlexCliError`, and any unexpected error |
| 2 | `UsageError`, `ConfigurationError`, `ConfigurationErrors`, `NotTrustedError` |
| the child's code | `CommandFailed` |
| 127 | `CommandNotFound` |
| 130 | `Interrupted`, and `KeyboardInterrupt` |
"""

from collections.abc import Sequence
from pathlib import Path


class FlexCliError(Exception):
    """An error reported to the user; `hint`, if given, tells them how to fix it."""

    exit_code: int = 1

    def __init__(self, message: str, *, hint: str | None = None) -> None:
        super().__init__(message)
        self.hint = hint


class UsageError(FlexCliError):
    """Invalid command-line usage, or a required value is missing."""

    exit_code = 2


class ConfigurationError(FlexCliError):
    """An invalid configuration file: `<file>:<line>: <key path>: <message>`.

    Without a key path, for example for a syntax error, the message is
    `<file>:<line>: <message>`.
    """

    exit_code = 2

    def __init__(
        self,
        message: str,
        *,
        file: Path,
        line: int,
        key_path: str | None = None,
        hint: str | None = None,
    ) -> None:
        location = f"{file}:{line}: {key_path}" if key_path else f"{file}:{line}"
        super().__init__(f"{location}: {message}", hint=hint)
        self.file = file
        self.line = line
        self.key_path = key_path


class ConfigurationErrors(FlexCliError):
    """Several `ConfigurationError`s reported together, such as every error of a file.

    `errors` holds them in the order given, each with its own location and hint, and
    `str()` gives one per line. It isn't a `ConfigurationError` itself, because it has
    no single location: handle both to collect every error (ADR-0010 rule 5).
    """

    exit_code = 2

    def __init__(self, errors: Sequence[ConfigurationError]) -> None:
        if not errors:
            raise ValueError("ConfigurationErrors needs at least one error")
        super().__init__("\n".join(str(error) for error in errors))
        self.errors = tuple(errors)


class NotTrustedError(FlexCliError):
    """Python code lives in a directory that isn't trusted (ADR-0010 rule 9).

    The hint is the command that trusts the directory, ready to paste into a shell.
    """

    exit_code = 2

    def __init__(self, directory: Path, message: str | None = None) -> None:
        from .process import quote  # Not at the top: process imports this module.

        if message is None:
            message = f"{directory} is not trusted"
        super().__init__(message, hint=f"flex-cli trust {quote(str(directory))}")
        self.directory = directory


class CommandFailed(FlexCliError):
    """A command failed; flex-cli exits with the child's exit code."""

    def __init__(
        self, exit_code: int, message: str | None = None, *, hint: str | None = None
    ) -> None:
        if message is None:
            message = f"Command failed with exit code {exit_code}"
        super().__init__(message, hint=hint)
        self.exit_code = exit_code


class CommandNotFound(FlexCliError):
    """The executable of a command doesn't exist."""

    exit_code = 127

    def __init__(
        self, executable: str, message: str | None = None, *, hint: str | None = None
    ) -> None:
        if message is None:
            message = f"{executable}: command not found"
        super().__init__(message, hint=hint)
        self.executable = executable


class Interrupted(FlexCliError):
    """The user interrupted a command or cancelled a prompt."""

    exit_code = 130

    def __init__(
        self, message: str = "Interrupted", *, hint: str | None = None
    ) -> None:
        super().__init__(message, hint=hint)


def exit_code_for(error: BaseException) -> int:
    """Return the exit code for an error that ends flex-cli.

    `KeyboardInterrupt` gives 130, a `FlexCliError` its `exit_code`, `SystemExit` the
    status the interpreter would exit with (0 for `None`, 1 for a message), and any
    other error 1.
    """
    if isinstance(error, KeyboardInterrupt):
        return Interrupted.exit_code
    if isinstance(error, FlexCliError):
        return error.exit_code
    if isinstance(error, SystemExit):
        if error.code is None:
            return 0
        if isinstance(error.code, int):
            return int(error.code)
    return 1
