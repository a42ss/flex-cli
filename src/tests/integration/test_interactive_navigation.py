import io
import os
import subprocess
from collections.abc import Callable
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any, NoReturn, cast

import pytest

from lcli.app import App
from lcli.app_mode import interactive
from lcli.app_mode.interactive import LcliPrompt
from lcli.command.subprocess import CommandRunner
from lcli.input.exctptions import InterruptedInputException

pytestmark = pytest.mark.integration

COMMANDS = """\
commands:
  groups:
    type: group
    commands:
      list_type: list
      deploy:
        type: wrapper
        description: Deploy the demo application
        args:
          wrapper: base_wrapper
          command: ./deploy
        commands:
          list_type: list
          release:
            type: cli
            description: Release a version
            args:
              command: ./deploy release
          cli_info:
            type: cli
            description: Show the deployment state
            args:
              command: ./deploy info
              config:
                output: list
                verbose: false
      tools:
        type: group
        description: Tools
        commands:
          list_type: list
          lint:
            type: cli
            args:
              command: ./lint
"""
CLEAR_SCREEN = ["cmd", "/c", "cls"] if os.name == "nt" else ["clear"]
ROOT_COMMANDS = ["helper", "deploy", "tools"]


@dataclass
class RunnerStub:
    """What the prompt asked to run. Configured commands return ``results[name]``."""

    results: dict[str, object] = field(default_factory=dict)
    runs: list[str] = field(default_factory=list)
    shell_commands: list[tuple[str, str]] = field(default_factory=list)
    screen_clears: list[list[str]] = field(default_factory=list)


@dataclass
class ScriptedQuestions:
    """Answers (or exceptions) returned, in order, to the prompt's questions."""

    answers: list[dict[str, Any] | Exception] = field(default_factory=list)
    asked: list[dict[str, Any]] = field(default_factory=list)


@pytest.fixture(autouse=True)
def runner(monkeypatch: pytest.MonkeyPatch) -> RunnerStub:
    """Stub the command runners; any real subprocess fails the test."""
    stub = RunnerStub()

    def run_configured_command(command_runner: CommandRunner, **arguments: str) -> Any:
        name = command_runner._command.name
        stub.runs.append(name)
        return stub.results.get(name, [] if name == "cli_info" else None)

    def invoke_shell(prompt: LcliPrompt, command: str, output: str = "implicit") -> Any:
        stub.shell_commands.append((command, output))
        return [] if output == "list" else None

    def clear_screen(arguments: list[str], check: bool) -> None:
        stub.screen_clears.append(arguments)

    def start_real_subprocess(*arguments: object, **options: object) -> NoReturn:
        pytest.fail(f"The test started a real subprocess: {arguments!r}")

    monkeypatch.setattr(CommandRunner, "__call__", run_configured_command)
    monkeypatch.setattr(LcliPrompt, "_invoke_shell", invoke_shell)
    monkeypatch.setattr(interactive, "subprocess", SimpleNamespace(run=clear_screen))
    monkeypatch.setattr(subprocess, "Popen", start_real_subprocess)
    return stub


@pytest.fixture
def questions(monkeypatch: pytest.MonkeyPatch) -> ScriptedQuestions:
    script = ScriptedQuestions()

    class Questions:
        def __init__(self, questions: dict[str, Any]) -> None:
            script.asked.append(questions)

        def ask(self) -> dict[str, Any]:
            answer = script.answers.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return answer

    monkeypatch.setattr(interactive, "AskQuestions", Questions)
    return script


@pytest.fixture
def make_prompt(lcli_app: Callable[..., App]) -> Callable[..., LcliPrompt]:
    def make(command_prefix: str = "", script: str = "") -> LcliPrompt:
        app = lcli_app(commands=COMMANDS)
        return LcliPrompt(
            app, command_prefix, stdin=io.StringIO(script), stdout=io.StringIO()
        )

    return make


def _output(prompt: LcliPrompt) -> str:
    return cast(io.StringIO, prompt.stdout).getvalue()


def _question(choices: list[str], *buttons: str) -> dict[str, Any]:
    return {
        "command": {
            "type": "list",
            "name": "command",
            "message": "Choose a command: ",
            "buttons": {button: {"text": button} for button in buttons},
            "choices": choices,
        }
    }


def test_runner_stub_fails_the_test_when_a_real_subprocess_starts() -> None:
    with pytest.raises(pytest.fail.Exception, match="started a real subprocess"):
        subprocess.run(["true"], check=False)  # noqa: S603, S607 -- The guard stops it.


def test_prompt_starts_at_the_root_after_clearing_the_screen(
    make_prompt: Callable[..., LcliPrompt], runner: RunnerStub
) -> None:
    prompt = make_prompt()

    assert prompt.current_command == ""
    assert prompt.prompt == "lcli\n> "
    assert runner.screen_clears == [CLEAR_SCREEN]
    assert runner.runs == []
    assert runner.shell_commands == []


# Shortcuts


def test_slash_with_a_path_changes_the_command_path(
    make_prompt: Callable[..., LcliPrompt], runner: RunnerStub
) -> None:
    runner.results["cli_info"] = ["staging", "v1.2"]
    prompt = make_prompt()

    prompt.onecmd("/ deploy")

    assert prompt.current_command == "deploy"
    assert prompt.prompt == "lcli deploy (staging) (v1.2)\n> "
    assert runner.runs == ["cli_info"]


def test_slash_with_a_path_replaces_the_whole_path(
    make_prompt: Callable[..., LcliPrompt],
) -> None:
    prompt = make_prompt()

    prompt.onecmd("/ deploy release")
    assert prompt.current_command == "deploy release"
    assert prompt.prompt == "lcli deploy release\n> "

    prompt.onecmd("/ tools")
    assert prompt.current_command == "tools"
    assert prompt.prompt == "lcli tools\n> "


def test_a_group_path_asks_the_shell_for_the_prompt_information(
    make_prompt: Callable[..., LcliPrompt], runner: RunnerStub
) -> None:
    # Finding: groups have no builder, so every prompt refresh in a group runs
    # "<executable> <group> cli_info" in a shell.
    prompt = make_prompt()

    prompt.onecmd("/ tools")

    assert runner.shell_commands == [("tools cli_info", "list")]


def test_slash_alone_asks_for_a_command_at_the_root(
    make_prompt: Callable[..., LcliPrompt], questions: ScriptedQuestions
) -> None:
    questions.answers.append({"command": "deploy"})
    prompt = make_prompt()

    prompt.onecmd("/")

    assert questions.asked == [_question(sorted(ROOT_COMMANDS), "CANCEL")]
    assert prompt.current_command == "deploy"
    assert prompt.prompt == "lcli deploy\n> "


def test_slash_alone_appends_the_chosen_command_to_the_path(
    make_prompt: Callable[..., LcliPrompt], questions: ScriptedQuestions
) -> None:
    questions.answers.append({"command": "release"})
    prompt = make_prompt()
    prompt.onecmd("/ deploy")

    prompt.onecmd("/")

    assert questions.asked == [_question(["release"], "CANCEL", "RESET")]
    assert prompt.current_command == "deploy release"


@pytest.mark.parametrize(
    ("answer", "expected_path"),
    [
        ({"command": "RESET"}, ""),
        ({"command": "CANCEL"}, "deploy"),
        ({"command": None}, "deploy"),
        (InterruptedInputException("Interrupted", {}), "deploy"),
    ],
)
def test_slash_alone_can_reset_or_cancel(
    make_prompt: Callable[..., LcliPrompt],
    questions: ScriptedQuestions,
    answer: dict[str, Any] | Exception,
    expected_path: str,
) -> None:
    questions.answers.append(answer)
    prompt = make_prompt()
    prompt.onecmd("/ deploy")

    prompt.onecmd("/")

    assert prompt.current_command == expected_path


def test_slash_alone_asks_again_after_an_empty_answer(
    make_prompt: Callable[..., LcliPrompt],
    questions: ScriptedQuestions,
    capsys: pytest.CaptureFixture[str],
) -> None:
    questions.answers.extend([{}, {"command": "tools"}])
    prompt = make_prompt()

    prompt.onecmd("/")

    assert len(questions.asked) == 2
    assert prompt.current_command == "tools"
    assert capsys.readouterr().out == "Empty selected command. Please try again ...\n"


def test_less_than_removes_one_level_of_the_path(
    make_prompt: Callable[..., LcliPrompt],
) -> None:
    prompt = make_prompt()
    prompt.onecmd("/ deploy release")

    prompt.onecmd("<")
    assert prompt.current_command == "deploy"
    assert prompt.prompt == "lcli deploy\n> "

    prompt.onecmd("<")
    assert prompt.current_command == ""
    assert prompt.prompt == "lcli\n> "


def test_double_slash_resets_the_path_to_the_command_prefix(
    make_prompt: Callable[..., LcliPrompt],
) -> None:
    prompt = make_prompt("deploy")
    prompt.onecmd("/ tools")

    prompt.onecmd("//")

    assert prompt.current_command == "deploy"
    assert prompt.prompt == "lcli deploy\n> "


def test_triple_slash_resets_the_path_and_asks_for_a_command(
    make_prompt: Callable[..., LcliPrompt], questions: ScriptedQuestions
) -> None:
    questions.answers.append({"command": "tools"})
    prompt = make_prompt()
    prompt.onecmd("/ deploy release")

    prompt.onecmd("///")

    assert questions.asked == [_question(sorted(ROOT_COMMANDS), "CANCEL")]
    assert prompt.current_command == "tools"
    assert prompt.prompt == "lcli tools\n> "


def test_z_clears_the_screen_and_shows_the_intro_again(
    make_prompt: Callable[..., LcliPrompt], runner: RunnerStub
) -> None:
    prompt = make_prompt()

    prompt.onecmd("z")

    assert runner.screen_clears == [CLEAR_SCREEN, CLEAR_SCREEN]
    assert "Welcome to Local CLI interactive mode." in prompt.intro
    assert _output(prompt).endswith(prompt.intro + "\n")
    assert prompt.current_command == ""
    assert prompt.prompt == "lcli\n> "


def test_question_mark_shows_the_commands_and_the_shortcuts(
    make_prompt: Callable[..., LcliPrompt],
) -> None:
    prompt = make_prompt()

    prompt.onecmd("?")

    output = _output(prompt)
    assert "Local CLI - interactive commands (type help <topic>):" in output
    assert "change_command" in output
    assert "Interactive Commands shortcuts" in output
    assert "/// - reset and change the current command" in output
    assert prompt.current_command == ""
    assert prompt.prompt == "lcli\n> "


@pytest.mark.parametrize("line", ["q", "x", "EOF"])
def test_q_quits_the_interactive_mode_and_keeps_the_path(
    make_prompt: Callable[..., LcliPrompt],
    capsys: pytest.CaptureFixture[str],
    line: str,
) -> None:
    prompt = make_prompt("deploy")

    assert prompt.onecmd(line) is True
    assert capsys.readouterr().out == "Bye\n"
    assert prompt.current_command == "deploy"
    assert prompt.prompt == "lcli deploy\n> "


# Commands, empty lines and results


def test_a_command_name_runs_the_command_in_the_current_path(
    make_prompt: Callable[..., LcliPrompt],
    runner: RunnerStub,
    capsys: pytest.CaptureFixture[str],
) -> None:
    prompt = make_prompt()
    prompt.onecmd("/ deploy")

    prompt.onecmd("release")

    assert runner.runs == ["cli_info", "release", "cli_info"]
    assert capsys.readouterr().out == "Command: deploy release\n"
    assert prompt.current_command == "deploy"


def test_an_unknown_command_is_sent_to_the_shell(
    make_prompt: Callable[..., LcliPrompt], runner: RunnerStub
) -> None:
    prompt = make_prompt()

    prompt.onecmd("status")

    assert runner.shell_commands == [(" status", "implicit")]
    assert runner.runs == []


@pytest.mark.parametrize(
    ("result", "printed"),
    [
        (["first line", "second line"], "first line\nsecond line\n"),
        (0, "Done\n"),
        (3, "With errors\n"),
        (None, ""),
    ],
)
def test_command_results_are_printed(
    make_prompt: Callable[..., LcliPrompt],
    runner: RunnerStub,
    capsys: pytest.CaptureFixture[str],
    result: object,
    printed: str,
) -> None:
    runner.results["release"] = result
    prompt = make_prompt("deploy")

    prompt.onecmd("release")

    assert capsys.readouterr().out == "Command: deploy release\n" + printed


def test_an_empty_line_at_the_root_runs_the_executable_in_a_shell(
    make_prompt: Callable[..., LcliPrompt], runner: RunnerStub
) -> None:
    prompt = make_prompt()

    prompt.onecmd("")

    assert runner.shell_commands == [(" ", "implicit")]


def test_an_empty_line_runs_the_last_command_of_the_path(
    make_prompt: Callable[..., LcliPrompt],
    runner: RunnerStub,
    capsys: pytest.CaptureFixture[str],
) -> None:
    prompt = make_prompt()
    prompt.onecmd("/ deploy release")
    runner.runs.clear()

    prompt.onecmd("")

    assert runner.runs == ["release"]
    assert capsys.readouterr().out == "Command: deploy release\n"
    assert prompt.current_command == "deploy release"


def test_an_empty_line_in_the_help_path_shows_the_help(
    make_prompt: Callable[..., LcliPrompt], runner: RunnerStub
) -> None:
    prompt = make_prompt()
    prompt.onecmd("/ help")
    runner.shell_commands.clear()

    prompt.onecmd("")

    assert "Interactive Commands shortcuts" in _output(prompt)
    assert runner.shell_commands == []


# Completion


def test_complete_change_command_offers_the_commands_of_the_typed_path(
    make_prompt: Callable[..., LcliPrompt], capsys: pytest.CaptureFixture[str]
) -> None:
    prompt = make_prompt()

    assert prompt.complete_change_command("", "/ ", 2, 2) == ROOT_COMMANDS
    assert prompt.complete_change_command("", "/ deploy ", 9, 9) == ["release"]
    # Finding: a partly typed word is used as a path segment, so it never completes.
    assert prompt.complete_change_command("de", "/ de", 2, 4) == []
    # Quirk: every call prints the unfiltered candidates.
    assert capsys.readouterr().out == "['helper', 'deploy', 'tools']\n['release']\n[]\n"


def test_completenames_offers_shell_commands_and_root_commands(
    make_prompt: Callable[..., LcliPrompt],
) -> None:
    prompt = make_prompt()

    assert prompt.completenames("de") == ["deploy"]
    assert prompt.completenames("re") == ["remove_one_level_command", "reset_command"]
    assert prompt.completenames("") == [
        "EOF",
        "change_command",
        "clear_screen",
        "exit",
        "force_change_command",
        "help",
        "remove_one_level_command",
        "reset_command",
        *ROOT_COMMANDS,
    ]


# A scripted session


def test_a_scripted_session_navigates_runs_a_command_and_quits(
    make_prompt: Callable[..., LcliPrompt], runner: RunnerStub
) -> None:
    runner.results["cli_info"] = ["staging"]
    prompt = make_prompt(script="/ deploy\nrelease\n<\nq\n")
    prompt.use_rawinput = False

    prompt.run()

    assert prompt.current_command == ""
    assert runner.runs == ["cli_info", "release", "cli_info"]
    output = _output(prompt)
    assert output.count("lcli\n> ") == 2
    assert output.count("lcli deploy (staging)\n> ") == 2
