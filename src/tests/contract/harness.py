"""The machinery behind the contract-test fixtures of conftest.py.

The fixtures create these objects; import the classes from here to type-hint tests.
See "Contract tests" in docs/development/testing.md.
"""

import codecs
import contextlib
import errno
import json
import os
import re
import select
import shlex
import signal
import struct
import subprocess
import sys
import textwrap
import time
from collections.abc import Mapping
from pathlib import Path
from types import TracebackType
from typing import NamedTuple, TypedDict, cast

import pytest

# The virtual environment's bin directory, which holds the console scripts.
VENV_BIN = Path(sys.executable).parent
SYSTEM_PATH = ("/usr/bin", "/bin")

# Fake executables record these environment variables, and every variable whose name
# starts with one of the prefixes.
RECORDED_VARIABLES = ("HOME", "PATH")
RECORDED_PREFIXES = ("FLEX_",)

# The pseudo-terminal: its size, and the variables added to the environment.
PTY_ROWS = 40
PTY_COLUMNS = 160
PTY_ENVIRONMENT: Mapping[str, str] = {
    "TERM": "xterm-256color",
    "PROMPT_TOOLKIT_NO_CPR": "1",
}

# How long to wait for a killed process group to disappear, and for the last output of
# a program that has exited.
GRACE_SECONDS = 5.0

# The program that every fake executable runs, with the interpreter's -I and -S options:
# no site packages and no PYTHON* variables, so the program under test can't affect it.
# argv[1] is the JSON configuration written by Workspace.fake_executable().
FAKE_PROGRAM = r"""
import json, os, sys

config = json.loads(sys.argv[1])
record = {
    "name": config["name"],
    "argv": sys.argv[2:],
    "cwd": os.getcwd(),
    "env": {
        name: value
        for name, value in sorted(os.environ.items())
        if name in config["variables"] or name.startswith(tuple(config["prefixes"]))
    },
}
calls = os.open(config["calls"], os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
try:
    os.write(calls, (json.dumps(record) + "\n").encode())
finally:
    os.close(calls)
for stream, text in ((1, config["stdout"]), (2, config["stderr"])):
    data = text.encode("utf-8", "surrogateescape")
    while data:
        data = data[os.write(stream, data):]
sys.exit(config["exit_code"])
"""
FAKE_NAME = re.compile(r"[A-Za-z0-9_+][A-Za-z0-9_.+-]*")

# Complete ANSI escape sequences: CSI (colors, cursor movement and modes), OSC (window
# titles, ended by BEL or ST) and the other ESC sequences, such as ESC ( B and ESC =.
ANSI_ESCAPE = re.compile(
    r"\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b[ -/]*[0-~]"
)
# The start of an escape sequence, or carriage returns, at the end of the output read so
# far: the next read may complete them.
INCOMPLETE_TAIL = re.compile(
    r"(?:\x1b(?:\[[0-?]*[ -/]*|\][^\x07\x1b]*\x1b?|[ -/]*)|\r+)\Z"
)
LONGEST_INCOMPLETE_TAIL = 256
LINE_END = re.compile(r"\r+\n")
CONTROL_CHARACTERS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


class Call(TypedDict):
    """One run of a fake executable, as recorded in calls.jsonl."""

    name: str
    argv: list[str]
    cwd: str
    env: dict[str, str]


class CliResult(NamedTuple):
    """The exit code and the output of a program run by the cli fixture."""

    returncode: int
    stdout: str
    stderr: str

    @property
    def output(self) -> str:
        """stdout followed by stderr, for output that may go to either (Fire's help)."""
        return self.stdout + self.stderr


class CliTimeout(subprocess.TimeoutExpired):
    """A program run by the cli fixture didn't finish in time.

    Its process group was killed: ``pgid`` names the group, which no longer exists.
    """

    def __init__(
        self,
        command: list[str],
        timeout: float,
        pgid: int,
        stdout: bytes,
        stderr: bytes,
    ) -> None:
        super().__init__(command, timeout, stdout, stderr)
        self.command = command
        self.pgid = pgid

    def __str__(self) -> str:
        return (
            f"{shlex.join(self.command)} didn't finish within {self.timeout} s, so its "
            f"process group {self.pgid} was killed.\n"
            f"stdout:\n{_decode(self.stdout)}\nstderr:\n{_decode(self.stderr)}"
        )


class PtyError(AssertionError):
    """A pseudo-terminal session didn't print what a test expected, or didn't exit."""


class Workspace:
    """A temporary home, project directory and fake-executables directory for one test.

    Below ``root`` (the test's tmp_path):

    - ``home``: HOME, with the XDG base directories of the isolated_home fixture;
    - ``work``: the cwd of the test and, by default, of the programs it runs;
    - ``fakebin``: the fake executables, first on PATH;
    - ``calls_file``: calls.jsonl, one JSON object per run of a fake executable.
    """

    def __init__(self, root: Path, environment: Mapping[str, str]) -> None:
        self.root = root
        self.home = Path(environment["HOME"])
        self.work = root / "work"
        self.fakebin = root / "fakebin"
        self.calls_file = root / "calls.jsonl"
        self._locations = {
            name: value
            for name, value in environment.items()
            if name == "HOME" or name.startswith("XDG_")
        }
        self.work.mkdir(exist_ok=True)
        self.fakebin.mkdir(exist_ok=True)

    def env(self) -> dict[str, str]:
        """Return the environment for the programs that the test runs.

        Nothing is inherited from the environment of the test run. HOME and the XDG
        base directories point into the workspace; PATH is fakebin, the virtual
        environment's bin directory and /usr/bin:/bin; NO_COLOR=1 and
        PYTHONWARNINGS=ignore keep the output plain. SHELL, TERM and the locale
        variables aren't set.
        """
        return {
            **self._locations,
            "PATH": os.pathsep.join([str(self.fakebin), str(VENV_BIN), *SYSTEM_PATH]),
            "NO_COLOR": "1",
            "PYTHONWARNINGS": "ignore",
        }

    def user_config(self, path: str | os.PathLike[str], text: str) -> Path:
        """Write a file below the user configuration directory home/.config/.lcli/.

        Like the other writers, it dedents ``text`` after removing one leading newline,
        creates the parent directories and returns the path of the file.
        """
        return _write(self.home / ".config" / ".lcli", path, text)

    def project_config(self, path: str | os.PathLike[str], text: str) -> Path:
        """Write a file below the project configuration directory work/.lcli/."""
        return _write(self.work / ".lcli", path, text)

    def project_file(
        self, path: str | os.PathLike[str], text: str, mode: int | None = None
    ) -> Path:
        """Write a file below work/, with ``mode`` (such as 0o755) when it's given."""
        return _write(self.work, path, text, mode)

    def fake_executable(
        self,
        name: str,
        stdout: str = "",
        stderr: str = "",
        exit_code: int = 0,
        *,
        directory: str | os.PathLike[str] | None = None,
    ) -> Path:
        """Write a fake executable and return its path.

        Each run appends a record to calls.jsonl (see calls()), prints ``stdout`` and
        ``stderr`` and exits with ``exit_code``. The fake is written to fakebin/, which
        is first on PATH, or to ``directory``, relative to work/: for example
        ``directory="."`` for a program that a command runs as ``./deploy``. Writing a
        fake again replaces it.
        """
        if not FAKE_NAME.fullmatch(name):
            raise ValueError(f"{name!r} isn't a valid executable name")
        if not 0 <= exit_code <= 255:
            raise ValueError(f"exit code {exit_code} isn't between 0 and 255")
        folder = self.fakebin if directory is None else self.work / directory
        folder.mkdir(parents=True, exist_ok=True)
        config = {
            "name": name,
            "calls": str(self.calls_file),
            "variables": RECORDED_VARIABLES,
            "prefixes": RECORDED_PREFIXES,
            "stdout": stdout,
            "stderr": stderr,
            "exit_code": exit_code,
        }
        command = shlex.join(
            [sys.executable, "-I", "-S", "-c", FAKE_PROGRAM, json.dumps(config)]
        )
        executable = folder / name
        executable.write_text(
            "#!/bin/sh\n"
            "# A fake executable of the contract tests: see harness.py.\n"
            f'exec {command} "$@"\n',
            encoding="utf-8",
        )
        executable.chmod(0o755)
        return executable

    def calls(self) -> list[Call]:
        """Return the runs of the fake executables, oldest first.

        Each run is ``{"name", "argv", "cwd", "env"}``: the fake's name, its arguments
        (without the program), its working directory, and the environment variables
        HOME, PATH and FLEX_*.
        """
        if not self.calls_file.exists():
            return []
        lines = self.calls_file.read_text("utf-8").split("\n")
        return [cast(Call, json.loads(line)) for line in lines if line]


class Cli:
    """Runs programs as a user would, with the workspace's environment: see __call__."""

    def __init__(self, workspace: Workspace) -> None:
        self._workspace = workspace

    def __call__(
        self,
        program: str | os.PathLike[str],
        *args: str | os.PathLike[str],
        input: str | None = None,
        env: Mapping[str, str | None] | None = None,
        cwd: str | os.PathLike[str] | None = None,
        timeout: float = 60,
    ) -> CliResult:
        """Run ``program`` with ``args`` and return its exit code and output.

        ``program`` is a console script of the virtual environment (lcli, fcli,
        flex-cli), or the path of an executable when it contains a slash. The program
        runs in its own session and process group, in ``cwd`` (relative to work/, which
        is the default), with workspace.env() updated by ``env``; a None value removes
        a variable. ``input`` is written to stdin, which is /dev/null otherwise. When
        the program doesn't finish within ``timeout`` seconds, its process group is
        killed and CliTimeout is raised.
        """
        directory = self._workspace.work / (cwd or ".")
        command = [_executable(program, directory), *[os.fspath(arg) for arg in args]]
        process = subprocess.Popen(  # noqa: S603 -- Tests run fixed programs with test-controlled arguments.
            command,
            cwd=directory,
            env=_environment(self._workspace.env(), env),
            stdin=subprocess.DEVNULL if input is None else subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            start_new_session=True,
            preexec_fn=_reset_signals,
        )
        data = None if input is None else input.encode()
        try:
            stdout, stderr = process.communicate(data, timeout=timeout)
        except subprocess.TimeoutExpired:
            _kill_process_group(process)
            stdout, stderr = _remaining_output(process)
            raise CliTimeout(command, timeout, process.pid, stdout, stderr) from None
        except BaseException:
            _kill_process_group(process)
            raise
        return CliResult(process.returncode, _decode(stdout), _decode(stderr))


class TerminalOutput:
    """The text that a program prints on a terminal, without ANSI escape sequences.

    feed() takes the bytes in the order they were read. Characters and escape sequences
    that are split across reads are converted once they are complete. Line ends are
    "\\n"; other control characters are removed.
    """

    def __init__(self) -> None:
        self._decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        self._pending = ""
        self.text = ""

    def feed(self, data: bytes, final: bool = False) -> None:
        """Add the bytes read from the terminal; ``final`` flushes what is pending."""
        self._pending += self._decoder.decode(data, final)
        end = len(self._pending)
        tail = None if final else INCOMPLETE_TAIL.search(self._pending)
        if tail and end - tail.start() <= LONGEST_INCOMPLETE_TAIL:
            end = tail.start()
        self.text += _clean(self._pending[:end])
        self._pending = self._pending[end:]


class PtySession:
    """A program running on a pseudo-terminal. Leaving the ``with`` block kills it."""

    def __init__(self, command: list[str], cwd: Path, env: Mapping[str, str]) -> None:
        import fcntl
        import pty
        import termios

        self.title = shlex.join([Path(command[0]).name, *command[1:]])
        self._output = TerminalOutput()
        self._position = 0
        self._eof = False
        ioctl, make_controlling_terminal = fcntl.ioctl, termios.TIOCSCTTY

        def take_terminal() -> None:
            # Runs in the child, after setsid(): the terminal becomes the controlling
            # terminal of the new session, as it would be in a terminal emulator.
            ioctl(0, make_controlling_terminal, 0)
            _reset_signals()

        master, terminal = pty.openpty()
        try:
            size = struct.pack("HHHH", PTY_ROWS, PTY_COLUMNS, 0, 0)
            fcntl.ioctl(terminal, termios.TIOCSWINSZ, size)
            self._process = subprocess.Popen(  # noqa: S603 -- Tests run fixed programs with test-controlled arguments.
                command,
                cwd=cwd,
                env=env,
                stdin=terminal,
                stdout=terminal,
                stderr=terminal,
                start_new_session=True,
                preexec_fn=take_terminal,
            )
        except BaseException:
            os.close(master)
            raise
        finally:
            os.close(terminal)
        self._master = master

    @property
    def pid(self) -> int:
        """The process id of the program, which is also its process group id."""
        return self._process.pid

    @property
    def output(self) -> str:
        """Everything the program has printed so far, as expect() matches it."""
        return self._output.text

    def send(self, line: str, *, end: str = "\r") -> None:
        """Type ``line`` and press Enter.

        Pass ``end=""`` to send keys without Enter, such as Ctrl-D ("\\x04").
        """
        data = (line + end).encode()
        while data:
            data = data[os.write(self._master, data) :]

    def expect(self, pattern: str | re.Pattern[str], timeout: float = 10) -> str:
        """Wait until the output matches ``pattern``, a regular expression.

        The output is searched from the end of the previous match, without ANSI escape
        sequences and with "\\n" line ends; a string pattern is compiled with
        re.MULTILINE. Returns the output from the end of the previous match to the end
        of this one. Raises PtyError, showing the output, when the pattern doesn't
        appear within ``timeout`` seconds or the program exits first.
        """
        regex = (
            re.compile(pattern, re.MULTILINE) if isinstance(pattern, str) else pattern
        )
        deadline = time.monotonic() + timeout
        while True:
            match = regex.search(self._output.text, self._position)
            if match:
                consumed = self._output.text[self._position : match.end()]
                self._position = match.end()
                return consumed
            remaining = deadline - time.monotonic()
            if self._eof:
                problem = f"{self.title} ended before printing {regex.pattern!r}."
            elif remaining <= 0:
                problem = (
                    f"{self.title} didn't print {regex.pattern!r} within {timeout} s."
                )
            else:
                self._read(remaining)
                continue
            raise PtyError(f"{problem}\nOutput since the last match:\n{self._unread()}")

    def close(self, timeout: float = 10) -> int:
        """Wait for the program to exit, read the rest of its output, and return its
        exit code.

        When it doesn't exit within ``timeout`` seconds, its process group is killed and
        PtyError is raised.
        """
        deadline = time.monotonic() + timeout
        while self._process.poll() is None:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                self.kill()
                raise PtyError(
                    f"{self.title} didn't exit within {timeout} s, so its process "
                    f"group was killed.\nOutput since the last match:\n{self._unread()}"
                )
            self._read(min(remaining, 0.1))
        drained = time.monotonic() + GRACE_SECONDS
        while not self._eof and time.monotonic() < drained:
            self._read(drained - time.monotonic())
        self._release()
        return self._process.returncode

    def kill(self) -> None:
        """Kill the program's process group if it's still running; free the terminal."""
        if self._process.poll() is None:
            _kill_process_group(self._process)
        self._release()

    def __enter__(self) -> "PtySession":
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.kill()

    def _read(self, timeout: float) -> None:
        if self._eof:
            return
        ready, _, _ = select.select([self._master], [], [], max(timeout, 0))
        if not ready:
            return
        try:
            data = os.read(self._master, 65536)
        except OSError as error:
            # Linux reports the end of the session as EIO, macOS as an empty read.
            if error.errno != errno.EIO:
                raise
            data = b""
        self._eof = not data
        self._output.feed(data, final=self._eof)

    def _unread(self) -> str:
        return self._output.text[self._position :]

    def _release(self) -> None:
        if self._master >= 0:
            os.close(self._master)
            self._master = -1
            self._eof = True


class PtySessions:
    """Starts programs on pseudo-terminals: see __call__."""

    def __init__(self, workspace: Workspace) -> None:
        self._workspace = workspace
        self._sessions: list[PtySession] = []

    def __call__(
        self,
        program: str | os.PathLike[str],
        *args: str | os.PathLike[str],
        env: Mapping[str, str | None] | None = None,
        cwd: str | os.PathLike[str] | None = None,
    ) -> PtySession:
        """Start ``program`` with ``args`` on a new pseudo-terminal.

        ``program``, ``cwd`` and ``env`` work as for the cli fixture. TERM is
        xterm-256color and PROMPT_TOOLKIT_NO_CPR is 1. The program runs in its own
        session, with the terminal as its controlling terminal. Use the session as a
        context manager; the fixture kills sessions that are still running at the end
        of the test.
        """
        directory = self._workspace.work / (cwd or ".")
        command = [_executable(program, directory), *[os.fspath(arg) for arg in args]]
        base = {**self._workspace.env(), **PTY_ENVIRONMENT}
        session = PtySession(command, directory, _environment(base, env))
        self._sessions.append(session)
        return session

    def kill_all(self) -> None:
        """Kill the sessions that are still running."""
        for session in self._sessions:
            session.kill()


def _write(
    base: Path, path: str | os.PathLike[str], text: str, mode: int | None = None
) -> Path:
    relative = Path(path)
    if relative.is_absolute() or ".." in relative.parts:
        raise ValueError(f"{os.fspath(path)!r} must be a relative path inside {base}")
    target = base / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(textwrap.dedent(text.removeprefix("\n")), encoding="utf-8")
    if mode is not None:
        target.chmod(mode)
    return target


def _executable(program: str | os.PathLike[str], cwd: Path) -> str:
    name = os.fspath(program)
    if "/" in name:
        path = cwd / name
        if not (path.is_file() and os.access(path, os.X_OK)):
            pytest.fail(f"{path} isn't an executable file.", pytrace=False)
        return str(path)
    script = VENV_BIN / name
    if not script.is_file():
        pytest.fail(
            f"The console script {name!r} doesn't exist in {VENV_BIN}. Install the "
            "project into the virtual environment with `make setup`.",
            pytrace=False,
        )
    return str(script)


def _environment(
    base: Mapping[str, str], changes: Mapping[str, str | None] | None
) -> dict[str, str]:
    environment = dict(base)
    for name, value in (changes or {}).items():
        if value is None:
            environment.pop(name, None)
        else:
            environment[name] = value
    return environment


def _reset_signals() -> None:
    """Run in the child before exec: undo SIGINT and SIGQUIT being ignored.

    A test run started in the background ignores them, and its children would inherit
    that. A shell resets them for the commands that a user runs in the foreground.
    """
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    signal.signal(signal.SIGQUIT, signal.SIG_DFL)


def _kill_process_group(process: subprocess.Popen[bytes]) -> None:
    """Kill the process group that ``process`` leads and wait until it's gone.

    Nothing is killed once the leader has been reaped: its id may have been reused.
    """
    if process.returncode is not None:
        return
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(process.pid, signal.SIGKILL)
    process.kill()
    process.wait()
    deadline = time.monotonic() + GRACE_SECONDS
    while time.monotonic() < deadline:
        try:
            os.killpg(process.pid, 0)
        except ProcessLookupError:
            return
        except PermissionError:
            # macOS refuses signals to killed members that haven't been reaped yet.
            pass
        time.sleep(0.01)


def _remaining_output(process: subprocess.Popen[bytes]) -> tuple[bytes, bytes]:
    try:
        return process.communicate(timeout=GRACE_SECONDS)
    except subprocess.TimeoutExpired as error:
        # A process outside the group still holds the pipes: keep what was read.
        for stream in (process.stdout, process.stderr):
            if stream is not None:
                stream.close()
        return _bytes(error.stdout), _bytes(error.stderr)


def _bytes(data: str | bytes | None) -> bytes:
    if isinstance(data, str):
        return data.encode()
    return data or b""


def _decode(data: str | bytes | None) -> str:
    if isinstance(data, str):
        return data
    return (data or b"").decode("utf-8", "replace")


def _clean(text: str) -> str:
    text = LINE_END.sub("\n", ANSI_ESCAPE.sub("", text))
    return CONTROL_CHARACTERS.sub("", text)
