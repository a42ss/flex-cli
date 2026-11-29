import os
import subprocess
import sys
import textwrap
import unittest
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest

from lcli import __main__ as lcli_main
from lcli.app_mode.interactive import LcliPrompt
from lcli.command.exceptions import CommandFailedError
from lcli.config import Command

SRC = Path(__file__).parents[2]


def _create_wrapper_project(root: Path) -> None:
    config_dir = root / ".lcli"
    config_dir.mkdir()
    (config_dir / "commands.yml").write_text(
        textwrap.dedent("""\
            commands:
              demo:
                type: wrapper
                description: Test command wrapper
                args:
                  wrapper: base_wrapper
                  command: demo
                commands:
                  list_type: list
                  fail:
                    type: cli
                    description: Fail with exit code 3
                    args:
                      command: "exit 3"
                  succeed:
                    type: cli
                    description: Exit successfully
                    args:
                      command: "true"

            commands_wrappers:
              base_wrapper:
                handler: lcli.command.wrappers.BashCommandWrapper
                builder: lcli.command.wrappers.BashCommandWrapper._Builder
                args_config: lcli.command.wrappers.ArgsConfig
            """)
    )


@pytest.mark.parametrize(
    ("subcommand", "expected_returncode"), [("fail", 3), ("succeed", 0)]
)
def test_fire_mode_propagates_configured_exit_codes(
    tmp_path: Path, subcommand: str, expected_returncode: int
) -> None:
    _create_wrapper_project(tmp_path)
    (tmp_path / "sitecustomize.py").write_text(
        "import sys\nsys.modules['ansible'] = None\n"
    )
    env = os.environ.copy()
    env["HOME"] = str(tmp_path)
    env["PYTHONPATH"] = os.pathsep.join((str(tmp_path), str(SRC)))

    result = subprocess.run(  # noqa: S603 -- Tests launch the current interpreter with fixed arguments.
        [sys.executable, "-m", "lcli", "-d", "demo", subcommand],
        cwd=tmp_path,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )

    unittest.TestCase().assertEqual(
        result.returncode, expected_returncode, result.stderr
    )


@pytest.mark.parametrize(
    ("failure", "expected_returncode", "expected_stderr"),
    [
        (RuntimeError("boom"), 1, "boom"),
        (KeyboardInterrupt(), 130, "keyboard interrupt"),
        (CommandFailedError(7), 7, ""),
    ],
)
def test_main_returns_expected_error_code(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
    failure: BaseException,
    expected_returncode: int,
    expected_stderr: str,
) -> None:
    class FakeApp:
        def __init__(self, **kwargs: Any) -> None:
            self.logger = SimpleNamespace(info=lambda message: None)

        def run(self) -> None:
            raise failure

    app_module = ModuleType("lcli.app")
    app_module.__dict__["App"] = FakeApp
    monkeypatch.setitem(sys.modules, "lcli.app", app_module)
    monkeypatch.setattr(sys, "argv", ["lcli"])
    monkeypatch.chdir(tmp_path)

    returncode = lcli_main.main()

    output = capsys.readouterr()
    test_case = unittest.TestCase()
    test_case.assertEqual(returncode, expected_returncode)
    test_case.assertIn(expected_stderr, output.err.lower())
    test_case.assertEqual(output.out, "")


def test_interactive_command_failure_is_not_retried_in_shell(
    capsys: pytest.CaptureFixture[str],
) -> None:
    command = Command(
        "fail",
        {
            "type": "cli",
            "args": {"command": "exit 3", "config": {"verbose": False}},
        },
    )
    calls = 0

    def failing_runner() -> None:
        nonlocal calls
        calls += 1
        raise CommandFailedError(3)

    command_object = SimpleNamespace(fail=failing_runner)
    builder = SimpleNamespace(build=lambda config: command_object)
    factory = SimpleNamespace(create=lambda config: builder)
    commands = SimpleNamespace(get_command_by_path=lambda **kwargs: command)
    app = SimpleNamespace(
        get_commands=lambda: commands,
        get_command_builder_factory=lambda: factory,
    )
    prompt = object.__new__(LcliPrompt)
    prompt._app = app
    prompt._invoke_shell = lambda *args, **kwargs: unittest.TestCase().fail(
        "failed configured commands must not be retried in the shell"
    )

    result = prompt._invoke_command("demo", "fail", default="continued")

    test_case = unittest.TestCase()
    test_case.assertEqual(result, "continued")
    test_case.assertEqual(calls, 1)
    test_case.assertEqual(capsys.readouterr().out, "With errors (exit code 3)\n")
