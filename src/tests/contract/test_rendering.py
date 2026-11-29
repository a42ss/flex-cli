"""Golden cases of command rendering: a configured command in, a shell command out.

Each case in cases/render/*.yaml runs against every adapter. A case has:

- ``features``: the ADR-0009 features that it covers;
- ``config``: the text of the project's command file, work/.lcli/commands.yml
  (format 1);
- ``command``: the path of the command, names separated by spaces, as typed after
  ``lcli``;
- optionally ``answers``: parameters, by key, mapped to what the user answers when
  prompted for them;
- optionally ``cli_values``: option names mapped to values, given on the command line
  as ``--<name> <value>`` after the path;
- optionally ``extra_args``: the words typed after those, such as ``["-", "now"]`` or
  ``["--args", "now"]``;
- ``expect``, what the command runs:
  - ``command``: the string passed to ``/bin/sh -c``, or null when it runs nothing;
  - ``cwd``: the working directory, relative to work/ (``.`` for work/ itself), or
    null when it runs nothing;
  - ``prompts`` (default ``[]``): the parameters prompted for, by key, in order.

A failing case prints the actual rendering as YAML. Rendering starts no process:
the adapter records what would run. See "Golden cases" in
docs/development/testing.md.
"""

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

pytestmark = pytest.mark.integration

CASES = Path(__file__).resolve().parent / "cases" / "render"

# The results that every case must expect, and the defaults of the others.
REQUIRED = ("command", "cwd")
DEFAULTS: dict[str, Any] = {"prompts": []}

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


def check_rendering(rendering: Mapping[str, Any], expected: Mapping[str, Any]) -> None:
    """Fail, printing the actual rendering as YAML, unless it is the expected one."""
    missing = [key for key in REQUIRED if key not in expected]
    if missing:
        raise ValueError(f"The case doesn't expect {', '.join(missing)}.")
    keys = (*REQUIRED, *DEFAULTS)
    unknown = [key for key in expected if key not in keys]
    if unknown:
        raise ValueError(f"The case expects unknown results: {', '.join(unknown)}.")
    want = {key: expected.get(key, DEFAULTS.get(key)) for key in keys}
    actual = {key: rendering[key] for key in keys}
    if actual == want:
        return
    actual_text = as_yaml(actual)
    diff = difflib.unified_diff(
        as_yaml(want).splitlines(keepends=True),
        actual_text.splitlines(keepends=True),
        "expect",
        "actual",
    )
    pytest.fail(
        f"The rendering differs from expect:\n{''.join(diff)}\n"
        f"The actual rendering:\n{actual_text}",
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
    rendering = dict(adapter.render(workspace, case))

    with pytest.raises(pytest.fail.Exception) as failure:
        check_rendering(rendering, expectations(case, adapter))

    message = str(failure.value)
    assert "-command: ' ./deploy commit -m Fix the build'" in message
    assert "+command: ' ./deploy commit -m Fix the tests'" in message
    assert yaml.safe_load(message.partition("The actual rendering:\n")[2]) == {
        "command": " ./deploy commit -m Fix the tests",
        "cwd": ".",
        "prompts": ["message"],
    }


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
        )

    before = state()

    legacy.render(workspace, load_case(CASES / "answer_with_spaces.yaml"))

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
        (
            {"config": SWITCH, "command": "deploy switch", "answers": {}},
            "can't run the choices_cmd ['git', 'branch']",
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
