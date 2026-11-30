"""Process execution, the only module of the layers that starts processes (ADR-0006).

`run` runs an argument vector without a shell, so arguments reach the program
literally. `run_shell` runs user-authored shell code as `[shell, "-c", script, name,
*args]`: the runtime arguments are the script's positional parameters (`"$@"`) and are
never spliced into it. `quote` quotes any other value that must be interpolated into
shell code.

Exit codes propagate: `run` returns the child's exit status in a `ProcessResult` and
raises only when the child can't start, is interrupted or times out.
"""

import os
import shlex
import subprocess  # nosec B404 # The process runner of ADR-0006 starts every process.
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import TypeAlias, TypedDict, Unpack

from .errors import CommandNotFound, Interrupted

_StrPath: TypeAlias = str | os.PathLike[str]


@dataclass(frozen=True)
class ProcessResult:
    """A finished child process.

    `returncode` is the child's exit status. A child killed by signal N reports
    128 + N, as POSIX shells do: 130 for SIGINT, 143 for SIGTERM. `stdout` and
    `stderr` hold the captured text, or None when the output wasn't captured.
    """

    returncode: int
    stdout: str | None
    stderr: str | None


class _RunOptions(TypedDict, total=False):
    cwd: _StrPath | None
    env: Mapping[str, str] | None
    capture: bool
    input: str | None
    timeout: float | None


def run(
    argv: Sequence[_StrPath],
    *,
    cwd: _StrPath | None = None,
    env: Mapping[str, str] | None = None,
    capture: bool = False,
    input: str | None = None,
    timeout: float | None = None,
) -> ProcessResult:
    """Run the argument vector `argv` without a shell and wait for it to exit.

    `env`, if given, replaces the whole environment. With `capture`, stdout and stderr
    are captured instead of inherited. `input` is written to stdin, which is inherited
    otherwise. Text is UTF-8; undecodable bytes are replaced.

    Raises `CommandNotFound` when the executable doesn't exist, and `TimeoutError`
    after killing a child that runs longer than `timeout` seconds. On Ctrl-C
    (`KeyboardInterrupt`), waits for the child, which got the SIGINT too, to exit
    and then raises `Interrupted`.
    """
    if isinstance(argv, str):
        raise TypeError("argv must be a sequence of arguments, not a string")
    arguments = [os.fspath(argument) for argument in argv]
    try:
        process = subprocess.Popen(  # noqa: S603 -- The one launch point of ADR-0006.  # nosec B603 # An argument vector without a shell: arguments can't inject shell code.
            arguments,
            cwd=cwd,
            env=env,
            stdin=subprocess.PIPE if input is not None else None,
            stdout=subprocess.PIPE if capture else None,
            stderr=subprocess.PIPE if capture else None,
            encoding="utf-8",
            errors="replace",
        )
    except FileNotFoundError as error:
        if cwd is not None and not os.path.isdir(cwd):
            raise
        raise CommandNotFound(arguments[0]) from error
    with process:
        try:
            stdout, stderr = process.communicate(input, timeout)
        except KeyboardInterrupt:
            _wait_after_interrupt(process)
            raise Interrupted() from None
        except subprocess.TimeoutExpired as error:
            process.kill()
            process.wait()
            raise TimeoutError(
                f"{arguments[0]} timed out after {timeout} seconds"
            ) from error
    return ProcessResult(_exit_status(process.returncode), stdout, stderr)


def run_shell(
    script: str,
    *,
    args: Sequence[_StrPath] = (),
    shell: _StrPath = "sh",
    name: str = "flex-cli",
    **options: Unpack[_RunOptions],
) -> ProcessResult:
    """Run the shell code `script` as `[shell, "-c", script, name, *args]` with `run`.

    `name` becomes `$0` and `args` the positional parameters, so the script reads
    the runtime arguments as `"$@"`. Quote any other interpolated value with `quote`.
    `options` are the keyword arguments of `run`.
    """
    return run([shell, "-c", script, name, *args], **options)


def quote(value: str) -> str:
    """Quote `value` as one word of POSIX shell code (`shlex.quote`)."""
    return shlex.quote(value)


def _wait_after_interrupt(process: subprocess.Popen[str]) -> None:
    # Further Ctrl-C presses don't stop the wait, as in a POSIX shell. communicate()
    # keeps draining the pipes, so a child that writes after the SIGINT can't block.
    while True:
        try:
            process.communicate()
        except KeyboardInterrupt:
            continue
        return


def _exit_status(returncode: int) -> int:
    # subprocess reports a child killed by signal N as -N; shells report 128 + N.
    return 128 - returncode if returncode < 0 else returncode
