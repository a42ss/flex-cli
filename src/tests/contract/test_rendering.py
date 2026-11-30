"""Golden cases of command rendering: a configured command in, a shell command out.

Each case in cases/render/*.yaml runs against every adapter. A case has:

- ``features``: the ADR-0009 features that it covers;
- ``config``: the text of the project's command file, work/.lcli/commands.yml
  (format 1);
- ``command``: the path of the command, names separated by spaces, as typed after
  ``lcli``;
- optionally ``answers``: parameters, by key, mapped to what the user answers when
  prompted for them;
- optionally ``choices_output``: the commands that list the choices of a parameter
  (``choices_cmd.cmd``), mapped to what they print;
- optionally ``cli_values``: option names mapped to values, given on the command line
  as ``--<name> <value>`` after the path;
- optionally ``extra_args``: the words typed after those, such as ``["-", "now"]`` or
  ``["--args", "now"]``;
- ``expect``, what the command runs:
  - ``command``: the string passed to ``/bin/sh -c``, or null when it runs nothing.
    It is compared by its shell words (shell_words.py): the blanks between words
    don't matter, the quotes do;
  - ``cwd``: the working directory, relative to work/ (``.`` for work/ itself), or
    null when it runs nothing;
  - ``prompts`` (default ``[]``): the parameters prompted for, by key, in order;
  - ``offered`` (default ``{}``): the parameters whose prompt completes choices
    (``list`` and ``autocomplete``), by key, mapped to the choices offered, in order;
  - ``choices_commands`` (default ``[]``): the commands that listed choices, as
    argument lists, in order. They don't run: ``choices_output`` gives their output.

A failing case prints the actual rendering as YAML. Rendering starts no process:
the adapter records what would run. See "Golden cases" in
docs/development/testing.md.
"""

import contextlib
import copy
import difflib
import re
import subprocess
from collections.abc import Mapping
from pathlib import Path
from types import ModuleType
from typing import Any, NoReturn

import pytest
import yaml

from .adapters import expectations, legacy
from .harness import Workspace
from .shell_words import shell_words

pytestmark = pytest.mark.integration

CASES = Path(__file__).resolve().parent / "cases" / "render"

# The results that every case must expect, and the defaults of the others.
REQUIRED = ("command", "cwd")
DEFAULTS: dict[str, Any] = {"prompts": [], "offered": {}, "choices_commands": []}

# A defect of lcli 0.3.7 that contradicts F-25.
SEPARATOR_FINDING = (
    "Finding: lcli appends a value given as --<name> to the command without a space "
    "before it, so the value joins the last word of the command, contradicting F-25"
)

# A command that prompts for a message, for the tests of the legacy adapter.
COMMIT = """
commands:
  deploy:
    type: wrapper
    description: Deploy the application
    args:
      wrapper: base_wrapper
      command: ./deploy
    commands:
      list_type: list
      commit:
        type: cli
        description: Commit the release notes
        args:
          command: ./deploy commit
          params:
            message:
              type: input
              name: -m
              message: "Commit message: "
              output_format: "$name $value"
"""

# A command whose parameter takes its choices from the output of git branch.
SWITCH = """
commands:
  deploy:
    type: wrapper
    description: Deploy the application
    args:
      wrapper: base_wrapper
      command: ./deploy
    commands:
      list_type: list
      switch:
        type: cli
        description: Switch to a branch
        args:
          command: ./deploy switch
          params:
            branch:
              type: autocomplete
              name: ""
              message: "Branch: "
              output_format: "$value"
              choices_cmd:
                cmd: git branch
                filter:
                  strip: "* "
"""


def load_case(path: Path) -> dict[str, Any]:
    case = yaml.safe_load(path.read_text("utf-8"))
    if not isinstance(case, dict):
        raise ValueError(f"{path.name}: a golden case must be a mapping.")
    return case


def cases() -> list[Any]:
    """The render cases, marked with their features."""
    return [
        pytest.param(
            path.name,
            id=path.stem,
            marks=pytest.mark.feature(*load_case(path)["features"]),
        )
        for path in sorted(CASES.glob("*.yaml"))
    ]


def as_yaml(data: object) -> str:
    return yaml.safe_dump(
        data, sort_keys=False, allow_unicode=True, default_flow_style=None, width=4096
    )


def comparable(rendering: Mapping[str, Any]) -> dict[str, Any]:
    """``rendering`` with its command split into shell words, as the cases compare
    it. A command that /bin/sh can't split, such as one with a quote that isn't
    closed, stays text, so that it differs from every split command."""
    result = dict(rendering)
    with contextlib.suppress(ValueError):
        if isinstance(result["command"], str):
            result["command"] = shell_words(result["command"])
    return result


def check_rendering(rendering: Mapping[str, Any], expected: Mapping[str, Any]) -> None:
    """Fail, printing the actual rendering as YAML, unless it is the expected one."""
    missing = [key for key in REQUIRED if key not in expected]
    if missing:
        raise ValueError(f"The case doesn't expect {', '.join(missing)}.")
    keys = (*REQUIRED, *DEFAULTS)
    unknown = [key for key in expected if key not in keys]
    if unknown:
        raise ValueError(f"The case expects unknown results: {', '.join(unknown)}.")
    want = comparable({key: expected.get(key, DEFAULTS.get(key)) for key in keys})
    if isinstance(want["command"], str):
        raise ValueError(f"/bin/sh can't split expect.command: {want['command']!r}")
    actual = {key: rendering[key] for key in keys}
    if comparable(actual) == want:
        return
    diff = difflib.unified_diff(
        as_yaml(want).splitlines(keepends=True),
        as_yaml(comparable(actual)).splitlines(keepends=True),
        "expect",
        "actual",
    )
    pytest.fail(
        "The rendering differs from expect, with commands split into shell words:\n"
        f"{''.join(diff)}\nThe actual rendering:\n{as_yaml(actual)}",
        pytrace=False,
    )


@pytest.fixture
def no_process(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fail the test if it starts a process: rendering only records what would run."""

    def refuse(args: object, *positional: object, **options: object) -> NoReturn:
        pytest.fail(f"Rendering started a process: {args!r}")

    monkeypatch.setattr(subprocess, "Popen", refuse)


@pytest.mark.parametrize("name", cases())
@pytest.mark.usefixtures("no_process")
def test_the_rendering_matches_the_case(
    name: str, adapter: ModuleType, workspace: Workspace
) -> None:
    case = load_case(CASES / name)

    rendering = adapter.render(workspace, case)

    check_rendering(rendering, expectations(case, adapter))


def test_a_changed_case_fails_and_prints_the_actual_rendering(
    adapter: ModuleType, workspace: Workspace
) -> None:
    case = load_case(CASES / "answer_with_spaces.yaml")
    case["answers"]["message"] = "Fix the tests"
    expected = expectations(case, adapter)
    rendering = dict(adapter.render(workspace, case))

    with pytest.raises(pytest.fail.Exception) as failure:
        check_rendering(rendering, expected)

    message = str(failure.value)
    assert "tests" in rendering["command"]
    # The diff shows the shell words of the commands.
    assert "-" + as_yaml({"command": shell_words(expected["command"])}) in message
    assert "+" + as_yaml({"command": shell_words(rendering["command"])}) in message
    assert yaml.safe_load(message.partition("The actual rendering:\n")[2]) == rendering


@pytest.mark.parametrize(
    ("expected", "actual"),
    [
        pytest.param("./deploy --cost '$5'", "./deploy --cost $5", id="quotes"),
        pytest.param(
            "./deploy -m 'Fix the build'", "./deploy -m Fix the build", id="words"
        ),
        pytest.param(
            './deploy --notes="Fix  it"', './deploy --notes="Fix it"', id="blanks"
        ),
        pytest.param("./deploy -m its", "./deploy -m it's", id="unclosed-quote"),
    ],
)
def test_a_command_that_differs_in_quoting_fails(expected: str, actual: str) -> None:
    rendering = {**DEFAULTS, "command": actual, "cwd": "."}

    with pytest.raises(pytest.fail.Exception, match="differs from expect"):
        check_rendering(rendering, {"command": expected, "cwd": "."})


@pytest.mark.parametrize(
    ("expected", "actual"),
    [
        pytest.param(
            "./deploy release --version 1.2",
            " ./deploy  release --version 1.2 ",
            id="spaces",
        ),
        pytest.param(
            "cd backend && ./manage migrate",
            "cd backend\t&&  ./manage migrate\n",
            id="tabs-and-newline",
        ),
    ],
)
def test_a_command_that_differs_only_in_blanks_matches(
    expected: str, actual: str
) -> None:
    rendering = {**DEFAULTS, "command": actual, "cwd": "."}

    check_rendering(rendering, {"command": expected, "cwd": "."})


def test_an_expected_command_that_the_shell_cant_split_is_an_error() -> None:
    rendering = {**DEFAULTS, "command": "./deploy", "cwd": "."}

    with pytest.raises(ValueError, match="/bin/sh can't split expect.command"):
        check_rendering(rendering, {"command": "./deploy -m 'it", "cwd": "."})


@pytest.mark.feature("F-25")
@pytest.mark.usefixtures("no_process")
def test_a_value_given_on_the_command_line_is_appended_as_its_own_words(
    adapter: ModuleType, workspace: Workspace, request: pytest.FixtureRequest
) -> None:
    if adapter is legacy:
        request.applymarker(pytest.mark.xfail(strict=True, reason=SEPARATOR_FINDING))
    case = {
        "config": COMMIT,
        "command": "deploy commit",
        "cli_values": {"m": "fixed"},
        # For an implementation that prompts for the parameter anyway (R-30).
        "answers": {"message": "typed at the prompt"},
    }

    rendering = adapter.render(workspace, case)

    assert rendering["command"] is not None, rendering
    assert shell_words(rendering["command"]) == ["./deploy", "commit", "-m", "fixed"]


@pytest.mark.parametrize("name", cases())
def test_the_case_expects_known_results_also_after_each_change(name: str) -> None:
    # The legacy adapter doesn't use expect_after, so typos in it would go unnoticed.
    case = load_case(CASES / name)
    keys = {*REQUIRED, *DEFAULTS}

    entries = {"expect": case["expect"], **case.get("expect_after", {})}

    assert set(REQUIRED) <= set(case["expect"])
    for entry, results in entries.items():
        assert set(results) <= keys, f"{entry} expects {sorted(set(results) - keys)}"


def test_the_legacy_adapter_undoes_its_stubs(workspace: Workspace) -> None:
    def state() -> tuple[object, ...]:
        return (
            legacy.CommandRunner.__call__,
            legacy.command_input.AskQuestions,
            legacy.command_input.subprocess,
            legacy.command_subprocess.subprocess,
            legacy.input_prompt.input_dialog,
            legacy.input_prompt.prompt,
        )

    before = state()

    # Its parameters prompt with a text dialog and with a completer of choices.
    legacy.render(workspace, load_case(CASES / "output_format.yaml"))

    assert state() == before


@pytest.mark.parametrize(
    ("script", "problem"),
    [
        ({"answers": {}}, "'answers' has no answer for message, which the"),
        ({"command": "deploy"}, "lcli deploy didn't run a configured command"),
        ({"command": " "}, "'command' must be a command path"),
        ({"config": None}, "'config' must be the text of the project's commands.yml"),
        ({"answers": ["x"]}, "'answers' must map names to strings"),
        ({"cli_values": {"m": 1}}, "'cli_values' must map names to strings"),
        ({"extra_args": "-"}, "'extra_args' must be a list of strings"),
        ({"choices_output": ["git branch"]}, "'choices_output' must map names to"),
        (
            {"config": SWITCH, "command": "deploy switch", "answers": {}},
            "'choices_output' has no output for 'git branch', which lists the",
        ),
    ],
    ids=[
        "no-answer",
        "not-a-command",
        "no-path",
        "no-config",
        "answers",
        "cli-values",
        "extra-args",
        "choices-output",
        "choices-command",
    ],
)
@pytest.mark.usefixtures("no_process")
def test_the_legacy_adapter_rejects_a_case_that_scripts_the_run_wrongly(
    workspace: Workspace, script: dict[str, Any], problem: str
) -> None:
    case = {
        "config": COMMIT,
        "command": "deploy commit",
        "answers": {"message": "Fix the build"},
    }

    with pytest.raises(ValueError, match=re.escape(problem)):
        legacy.render(workspace, {**copy.deepcopy(case), **script})
