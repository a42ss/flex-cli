"""The process runner (ADR-0006).

The children are the running interpreter with small inline scripts, and `sh` for
`run_shell`: no network and no other external tools.
"""

import json
import signal
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from flex_cli.core.errors import CommandNotFound, Interrupted
from flex_cli.core.process import ProcessResult, quote, run, run_shell

PYTHON = sys.executable
PRINT_ARGUMENTS = "import json, sys; print(json.dumps(sys.argv[1:]))"
PRINT_OUT_AND_ERR = "import sys; print('out'); print('err', file=sys.stderr)"
# Sleeps, then writes "exited" to the file named by its first argument.
EXIT_LATER = (
    "import pathlib, sys, time; time.sleep(0.2); "
    "pathlib.Path(sys.argv[1]).write_text('exited')"
)
# Arguments that a shell would split, expand or execute.
LITERAL_ARGUMENTS = [
    "two words",
    "it's",
    '"double quotes"',
    "$HOME",
    "${HOME}",
    "a; echo injected",
    "`echo injected`",
    "$(echo injected)",
    "*",
    "line\nbreak",
    "",
]


@pytest.fixture
def started(monkeypatch: pytest.MonkeyPatch) -> list[subprocess.Popen[str]]:
    """The processes started through subprocess.Popen during the test."""
    processes: list[subprocess.Popen[str]] = []

    class RecordingPopen(subprocess.Popen):
        def __init__(self, *args: Any, **options: Any) -> None:
            super().__init__(*args, **options)
            processes.append(self)

    monkeypatch.setattr(subprocess, "Popen", RecordingPopen)
    return processes


def _interrupt(
    monkeypatch: pytest.MonkeyPatch, method: str, times: int = 1
) -> list[subprocess.Popen[str]]:
    """Make the next `times` calls of Popen.<method> raise KeyboardInterrupt (Ctrl-C).

    Returns the processes whose calls were interrupted.
    """
    interrupted: list[subprocess.Popen[str]] = []
    original = getattr(subprocess.Popen, method)

    def interrupted_method(
        self: subprocess.Popen[str], *args: Any, **options: Any
    ) -> Any:
        if len(interrupted) < times:
            interrupted.append(self)
            raise KeyboardInterrupt
        return original(self, *args, **options)

    monkeypatch.setattr(subprocess.Popen, method, interrupted_method)
    return interrupted


def _run_interrupted(argv: list[str], *, capture: bool = False) -> Interrupted:
    """Run argv and return the Interrupted error it raises.

    A KeyboardInterrupt that escapes from run would stop the whole test session, so
    it fails the test instead.
    """
    try:
        run(argv, capture=capture)
    except Interrupted as error:
        return error
    except KeyboardInterrupt:
        pytest.fail("KeyboardInterrupt escaped from run")
    pytest.fail("run didn't raise Interrupted")


# run


@pytest.mark.integration
def test_arguments_reach_the_program_literally() -> None:
    result = run([PYTHON, "-c", PRINT_ARGUMENTS, *LITERAL_ARGUMENTS], capture=True)

    assert result.stdout == json.dumps(LITERAL_ARGUMENTS) + "\n"


@pytest.mark.integration
@pytest.mark.parametrize("exit_code", [0, 3])
def test_run_returns_the_exit_code_of_the_child(exit_code: int) -> None:
    result = run([PYTHON, "-c", f"raise SystemExit({exit_code})"])

    assert result.returncode == exit_code


@pytest.mark.integration
@pytest.mark.parametrize(
    ("signal_number", "exit_code"),
    [
        pytest.param(signal.SIGINT, 130, id="SIGINT"),
        pytest.param(signal.SIGTERM, 143, id="SIGTERM"),
        pytest.param(signal.SIGKILL, 137, id="SIGKILL"),
    ],
)
def test_a_child_killed_by_a_signal_reports_128_plus_the_signal_number(
    signal_number: signal.Signals, exit_code: int
) -> None:
    result = run(
        [PYTHON, "-c", f"import os; os.kill(os.getpid(), {int(signal_number)})"],
        capture=True,
    )

    assert result.returncode == exit_code


@pytest.mark.integration
def test_capture_returns_stdout_and_stderr() -> None:
    result = run([PYTHON, "-c", PRINT_OUT_AND_ERR], capture=True)

    assert result == ProcessResult(0, "out\n", "err\n")


@pytest.mark.integration
def test_without_capture_the_child_writes_to_the_inherited_output(
    capfd: pytest.CaptureFixture[str],
) -> None:
    result = run([PYTHON, "-c", PRINT_OUT_AND_ERR])

    assert result == ProcessResult(0, None, None)
    assert capfd.readouterr() == ("out\n", "err\n")


@pytest.mark.integration
def test_output_is_decoded_as_utf_8_and_invalid_bytes_are_replaced() -> None:
    write_bytes = r"import sys; sys.stdout.buffer.write(b'caf\xc3\xa9 \xff\n')"

    result = run([PYTHON, "-c", write_bytes], capture=True)

    assert result.stdout == "café \ufffd\n"


@pytest.mark.integration
def test_input_is_written_to_stdin_as_utf_8() -> None:
    echo_bytes = "import sys; sys.stdout.buffer.write(sys.stdin.buffer.read())"

    result = run([PYTHON, "-c", echo_bytes], input="naïve ✓\n", capture=True)

    assert result.stdout == "naïve ✓\n"


@pytest.mark.integration
def test_the_child_runs_in_cwd(tmp_path: Path) -> None:
    result = run(
        [PYTHON, "-c", "import os; print(os.getcwd())"], cwd=tmp_path, capture=True
    )

    assert result.stdout is not None
    assert Path(result.stdout.strip()).resolve() == tmp_path.resolve()


@pytest.mark.integration
def test_env_replaces_the_whole_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FLEX_CLI_TEST_PARENT", "inherited")
    print_environment = "import json, os; print(json.dumps(dict(os.environ)))"

    result = run(
        [PYTHON, "-c", print_environment], env={"FLEX_CLI_TEST": "$HOME"}, capture=True
    )

    assert result.stdout is not None
    environment = json.loads(result.stdout)
    assert environment["FLEX_CLI_TEST"] == "$HOME"
    assert "FLEX_CLI_TEST_PARENT" not in environment


@pytest.mark.integration
@pytest.mark.parametrize(
    "executable",
    [
        pytest.param("flex-cli-test-no-such-program", id="on-path"),
        pytest.param("./no-such-program", id="relative-path"),
    ],
)
def test_a_missing_executable_raises_command_not_found(
    executable: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)

    with pytest.raises(CommandNotFound) as caught:
        run([executable, "--version"])

    assert caught.value.executable == executable
    assert caught.value.exit_code == 127


@pytest.mark.integration
def test_a_missing_cwd_is_not_a_missing_command(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError) as caught:
        run([PYTHON, "-c", "pass"], cwd=tmp_path / "missing")

    assert caught.value.filename == tmp_path / "missing"


@pytest.mark.unit
def test_a_string_is_not_an_argument_vector() -> None:
    with pytest.raises(TypeError, match="not a string"):
        run("ls -l")


@pytest.mark.integration
def test_a_child_that_outlives_the_timeout_is_killed(
    started: list[subprocess.Popen[str]],
) -> None:
    with pytest.raises(TimeoutError, match=r"timed out after 0\.2 seconds$"):
        run([PYTHON, "-c", "import time; time.sleep(10)"], timeout=0.2)

    [process] = started
    assert process.returncode == -signal.SIGKILL


@pytest.mark.integration
@pytest.mark.parametrize("capture", [False, True], ids=["inherited", "captured"])
def test_an_interrupted_wait_waits_for_the_child_then_raises_interrupted(
    capture: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    exited = tmp_path / "exited"
    interrupted = _interrupt(monkeypatch, "wait")

    error = _run_interrupted([PYTHON, "-c", EXIT_LATER, str(exited)], capture=capture)

    [process] = interrupted
    assert process.returncode == 0
    assert exited.read_text("utf-8") == "exited"
    assert error.exit_code == 130


@pytest.mark.integration
def test_another_interrupt_doesnt_stop_the_wait_for_the_child(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    exited = tmp_path / "exited"
    interrupted = _interrupt(monkeypatch, "wait", times=2)

    _run_interrupted([PYTHON, "-c", EXIT_LATER, str(exited)])

    assert len(interrupted) == 2
    assert interrupted[0].returncode == 0
    assert exited.read_text("utf-8") == "exited"


@pytest.mark.integration
def test_after_an_interrupt_captured_output_is_still_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The child writes more than a pipe holds. Unless the runner keeps reading, the
    # child blocks until the alarm kills it.
    write_a_lot = "import signal, sys; signal.alarm(10); sys.stdout.write('x' * 10**6)"
    interrupted = _interrupt(monkeypatch, "communicate")

    _run_interrupted([PYTHON, "-c", write_a_lot], capture=True)

    [process] = interrupted
    assert process.returncode == 0


# run_shell


@pytest.mark.shell
def test_run_shell_runs_shell_dash_c_with_the_script_unchanged(
    started: list[subprocess.Popen[str]],
) -> None:
    script = 'test "$#" -eq 2'

    result = run_shell(script, args=["$HOME", "a; b"], name="deploy")

    assert result.returncode == 0
    [process] = started
    assert process.args == ["sh", "-c", script, "deploy", "$HOME", "a; b"]


@pytest.mark.shell
def test_run_shell_passes_arguments_as_positional_parameters() -> None:
    script = f'{quote(PYTHON)} -c {quote(PRINT_ARGUMENTS)} "$@"'

    result = run_shell(script, args=LITERAL_ARGUMENTS, capture=True)

    assert result.stdout == json.dumps(LITERAL_ARGUMENTS) + "\n"


@pytest.mark.shell
def test_dollar_zero_is_flex_cli_by_default() -> None:
    assert run_shell('printf "%s" "$0"', capture=True).stdout == "flex-cli"


@pytest.mark.shell
def test_the_name_becomes_dollar_zero() -> None:
    result = run_shell('printf "%s" "$0"', name="deploy", capture=True)

    assert result.stdout == "deploy"


@pytest.mark.shell
@pytest.mark.parametrize("exit_code", [0, 3])
def test_run_shell_returns_the_exit_code_of_the_script(exit_code: int) -> None:
    assert run_shell(f"exit {exit_code}").returncode == exit_code


@pytest.mark.shell
def test_run_shell_passes_the_options_to_run(tmp_path: Path) -> None:
    result = run_shell(
        'IFS= read -r line; printf "%s|%s|%s" "$(pwd)" "$GREETING" "$line"',
        cwd=tmp_path,
        env={"GREETING": "hello"},
        input="from stdin\n",
        capture=True,
    )

    assert result == ProcessResult(0, f"{tmp_path.resolve()}|hello|from stdin", "")


@pytest.mark.integration
def test_run_shell_runs_the_given_shell() -> None:
    # Python's -c takes the same arguments as sh -c: the code, then $0 and "$@".
    result = run_shell(  # noqa: S604 -- The shell parameter names the program.
        PRINT_ARGUMENTS, args=["$HOME"], shell=PYTHON, capture=True
    )

    assert result.stdout == json.dumps(["flex-cli", "$HOME"]) + "\n"


# quote


@pytest.mark.unit
@pytest.mark.parametrize(
    ("value", "quoted"),
    [
        pytest.param("plain", "plain", id="plain"),
        pytest.param("two words", "'two words'", id="spaces"),
        pytest.param("it's", "'it'\"'\"'s'", id="single-quote"),
        pytest.param("", "''", id="empty"),
    ],
)
def test_quote_makes_a_value_one_shell_word(value: str, quoted: str) -> None:
    assert quote(value) == quoted


@pytest.mark.shell
@pytest.mark.parametrize("value", LITERAL_ARGUMENTS)
def test_a_quoted_value_reaches_the_shell_literally(value: str) -> None:
    result = run_shell(f"printf '%s' {quote(value)}", capture=True)

    assert result.stdout == value
