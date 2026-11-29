"""Tests of the contract-test harness: the workspace, cli and pty_session fixtures."""

import json
import os
import signal
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

from .harness import (
    VENV_BIN,
    Cli,
    CliResult,
    CliTimeout,
    PtyError,
    PtySessions,
    TerminalOutput,
    Workspace,
)

pytestmark = pytest.mark.integration

# The interpreter, run like a console script of the virtual environment.
PYTHON = Path(sys.executable).name
# Arguments that a shell would split, expand or unquote.
TRICKY_ARGUMENTS = ["a b", "'single'", '"double"', "$HOME", "line 1\nline 2", "", "ü"]
# Runs its arguments as a command, and exits with the command's exit code.
RUN = "import subprocess, sys; sys.exit(subprocess.call(sys.argv[1:]))"
# Starts a child that sleeps, prints "ready" and sleeps: a process group that hangs.
HANG = (
    "import subprocess, sys, time; "
    "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)']); "
    "print('ready', flush=True); time.sleep(60)"
)
CONVERSATION = r"""
import os, sys
print(
    "TERM=" + os.environ["TERM"],
    "CPR=" + os.environ["PROMPT_TOOLKIT_NO_CPR"],
    "tty=" + str(sys.stdin.isatty()),
)
while True:
    line = input("\x1b[1mname?\x1b[0m ")
    if line == "q":
        print("\x1b[31mBye\x1b[0m")
        sys.exit(7)
    print("hello " + line + "!")
"""


@pytest.fixture
def developer_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """Variables of a developer's shell that must not reach the programs under test."""
    monkeypatch.setenv("FLEX_CLI", "true")
    monkeypatch.setenv("COLUMNS", "20")
    monkeypatch.setenv("SHELL", "/bin/zsh")
    monkeypatch.setenv("PYTHONPATH", "/elsewhere")


@pytest.fixture
def sigint_ignored() -> Iterator[None]:
    """Ignore SIGINT in the test process, like a test run started in the background."""
    previous = signal.signal(signal.SIGINT, signal.SIG_IGN)
    yield
    signal.signal(signal.SIGINT, previous)


def test_the_workspace_isolates_home_cwd_and_fake_executables(
    workspace: Workspace, tmp_path: Path
) -> None:
    assert workspace.root == tmp_path
    assert workspace.home == tmp_path / "home" == Path.home()
    assert workspace.work == tmp_path / "work" == Path.cwd()
    assert workspace.fakebin == tmp_path / "fakebin"
    assert workspace.fakebin.is_dir()
    assert workspace.calls() == []


def test_the_environment_is_built_from_scratch(
    developer_environment: None, workspace: Workspace, tmp_path: Path
) -> None:
    env = workspace.env()
    xdg = {name: Path(value) for name, value in env.items() if name.startswith("XDG_")}

    assert set(env) - set(xdg) == {"HOME", "PATH", "NO_COLOR", "PYTHONWARNINGS"}
    assert env["HOME"] == str(workspace.home)
    assert xdg["XDG_CONFIG_HOME"] == workspace.home / ".config"
    assert all(path.is_relative_to(tmp_path) for path in xdg.values())
    assert env["PATH"].split(os.pathsep) == [
        str(workspace.fakebin),
        str(VENV_BIN),
        "/usr/bin",
        "/bin",
    ]
    assert (env["NO_COLOR"], env["PYTHONWARNINGS"]) == ("1", "ignore")


def test_the_workspace_writes_configuration_and_project_files(
    workspace: Workspace,
) -> None:
    user = workspace.user_config(
        "commands.yml",
        """
        commands:
          deploy: {}
        """,
    )
    project = workspace.project_config("commands/deploy.yml", "commands: {}\n")
    script = workspace.project_file("bin/tool", "#!/bin/sh\n", mode=0o755)

    assert user == workspace.home / ".config" / ".lcli" / "commands.yml"
    assert user.read_text("utf-8") == "commands:\n  deploy: {}\n"
    assert project == workspace.work / ".lcli" / "commands" / "deploy.yml"
    assert script == workspace.work / "bin" / "tool"
    assert os.access(script, os.X_OK)


@pytest.mark.parametrize("path", ["/etc/hosts", "../outside", "a/../../b"])
def test_the_workspace_writes_only_below_its_directories(
    workspace: Workspace, path: str
) -> None:
    with pytest.raises(ValueError, match="must be a relative path"):
        workspace.project_file(path, "")


def test_a_fake_executable_records_its_calls_and_replies(
    workspace: Workspace, cli: Cli
) -> None:
    workspace.fake_executable("git", stdout="out\n", stderr="err ü\n", exit_code=3)

    result = cli(
        PYTHON,
        "-c",
        RUN,
        "git",
        *TRICKY_ARGUMENTS,
        env={"FLEX_SHELL_ENV_NAME": "dev", "OTHER": "not recorded"},
    )

    assert result == CliResult(3, "out\n", "err ü\n")
    assert workspace.calls() == [
        {
            "name": "git",
            "argv": TRICKY_ARGUMENTS,
            "cwd": str(workspace.work),
            "env": {
                "FLEX_SHELL_ENV_NAME": "dev",
                "HOME": str(workspace.home),
                "PATH": workspace.env()["PATH"],
            },
        }
    ]


def test_a_fake_executable_runs_by_a_relative_path(
    workspace: Workspace, cli: Cli
) -> None:
    deploy = workspace.fake_executable("deploy", stdout="deployed\n", directory=".")

    result = cli("/bin/sh", "-c", "./deploy rollback")

    assert deploy == workspace.work / "deploy"
    assert result == CliResult(0, "deployed\n", "")
    assert [(call["name"], call["argv"]) for call in workspace.calls()] == [
        ("deploy", ["rollback"])
    ]


def test_writing_a_fake_executable_again_replaces_it(
    workspace: Workspace, cli: Cli
) -> None:
    workspace.fake_executable("tool", exit_code=1)
    workspace.fake_executable("tool", stdout="second\n")

    assert cli(PYTHON, "-c", RUN, "tool") == CliResult(0, "second\n", "")


@pytest.mark.parametrize("name", ["", "a/b", "..", "-x", "a b"])
def test_a_fake_executable_needs_a_plain_name(workspace: Workspace, name: str) -> None:
    with pytest.raises(ValueError, match="isn't a valid executable name"):
        workspace.fake_executable(name)


def test_cli_fails_clearly_when_the_console_script_does_not_exist(cli: Cli) -> None:
    with pytest.raises(
        pytest.fail.Exception, match="console script 'no-such-program' doesn't exist"
    ):
        cli("no-such-program")


def test_cli_fails_clearly_when_the_executable_does_not_exist(cli: Cli) -> None:
    with pytest.raises(pytest.fail.Exception, match="missing isn't an executable"):
        cli("./missing")


def test_cli_writes_input_to_stdin_which_is_empty_otherwise(cli: Cli) -> None:
    read_stdin = "import sys; print(repr(sys.stdin.read()))"

    assert cli(PYTHON, "-c", read_stdin).stdout == "''\n"
    assert cli(PYTHON, "-c", read_stdin, input="yes\nno\n").stdout == "'yes\\nno\\n'\n"


def test_cli_runs_programs_with_the_workspace_environment(
    developer_environment: None, workspace: Workspace, cli: Cli
) -> None:
    (workspace.work / "sub").mkdir()
    show = "import json, os; print(json.dumps([os.getcwd(), dict(os.environ)]))"

    result = cli(PYTHON, "-c", show, env={"EXTRA": "1", "NO_COLOR": None}, cwd="sub")

    cwd, env = json.loads(result.stdout)
    expected = {**workspace.env(), "EXTRA": "1"}
    del expected["NO_COLOR"]
    assert cwd == str(workspace.work / "sub")
    assert expected.items() <= env.items()
    assert not {"NO_COLOR", "FLEX_CLI", "COLUMNS", "SHELL", "PYTHONPATH"} & set(env)


def test_cli_runs_programs_with_the_default_interrupt_signals(
    sigint_ignored: None, cli: Cli
) -> None:
    show = (
        "import signal; "
        "print(signal.getsignal(signal.SIGINT) is signal.default_int_handler, "
        "signal.getsignal(signal.SIGQUIT) is signal.SIG_DFL)"
    )

    assert cli(PYTHON, "-c", show).stdout == "True True\n"


def test_cli_result_output_is_stdout_then_stderr() -> None:
    assert CliResult(0, "out\n", "err\n").output == "out\nerr\n"


def test_cli_kills_the_whole_process_group_on_timeout(cli: Cli) -> None:
    with pytest.raises(CliTimeout) as caught:
        cli(PYTHON, "-c", HANG, timeout=2)

    assert "didn't finish within 2 s" in str(caught.value)
    assert "ready" in str(caught.value)
    with pytest.raises(ProcessLookupError):
        os.killpg(caught.value.pgid, 0)


def test_a_pty_session_talks_to_a_program_on_a_terminal(
    pty_session: PtySessions,
) -> None:
    with pty_session(PYTHON, "-c", CONVERSATION) as session:
        greeting = session.expect(r"name\? ")
        session.send("world")
        reply = session.expect(r"hello \w+!")
        session.send("q")
        session.expect("^Bye$")
        exit_code = session.close()

    assert "TERM=xterm-256color CPR=1 tty=True" in greeting
    assert reply == "world\nhello world!"
    assert exit_code == 7
    assert "\x1b" not in session.output


def test_ctrl_c_on_a_pty_session_interrupts_the_program(
    sigint_ignored: None, pty_session: PtySessions
) -> None:
    with pty_session(PYTHON, "-c", HANG) as session:
        session.expect("ready")
        session.send("\x03", end="")

        assert session.close() == -signal.SIGINT


def test_expect_fails_with_the_output_when_the_pattern_does_not_appear(
    pty_session: PtySessions,
) -> None:
    timed_out = r"(?s)didn't print 'never' within 0.5 s.*ready"

    with (
        pty_session(PYTHON, "-c", HANG) as session,
        pytest.raises(PtyError, match=timed_out),
    ):
        session.expect("never", timeout=0.5)


def test_expect_fails_with_the_output_when_the_program_ends(
    pty_session: PtySessions,
) -> None:
    with pty_session(PYTHON, "-c", "print('done')") as session:
        with pytest.raises(PtyError, match=r"(?s)ended before printing 'never'.*done"):
            session.expect("never")

        assert session.close() == 0


def test_close_kills_the_process_group_of_a_program_that_does_not_exit(
    pty_session: PtySessions,
) -> None:
    session = pty_session(PYTHON, "-c", HANG)
    session.expect("ready")

    with pytest.raises(PtyError, match="didn't exit within 0.5 s"):
        session.close(timeout=0.5)
    with pytest.raises(ProcessLookupError):
        os.killpg(session.pid, 0)


def test_leaving_a_pty_session_kills_its_process_group(
    pty_session: PtySessions,
) -> None:
    with pty_session(PYTHON, "-c", HANG) as session:
        session.expect("ready")

    with pytest.raises(ProcessLookupError):
        os.killpg(session.pid, 0)


def test_terminal_output_cleans_sequences_split_across_reads() -> None:
    output = TerminalOutput()
    chunks = [
        b"\x1b[3",
        b"1mred\x1b[0m\r",
        b"\nn\xc3",
        b"\xbc\x1b]0;title\x07 \x1b(Bok\r\r",
        b"\n\x07",
    ]
    for chunk in chunks:
        output.feed(chunk)
    output.feed(b"", final=True)

    assert output.text == "red\nn\u00fc ok\n"
