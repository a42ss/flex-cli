"""Golden cases of the command tree: configuration files in, a neutral tree out.

Each case in cases/tree/*.yaml runs against every adapter. A case has:

- ``features``: the ADR-0009 features that it covers;
- ``user`` and ``project``: files, as relative path to file text, that are written
  below the user configuration directory (home/.config/.lcli/) and the project
  directory (work/.lcli/): format-1 command files and Python modules;
- ``expect.tree``: the neutral command tree, entries ``{path, description, runnable,
  params}`` sorted by path (see load_tree() in adapters/legacy.py);
- optionally ``expect.resolve``: command paths, as typed after ``lcli``, mapped to the
  tree path of the command that they reach, or null.

A failing case prints the actual result as YAML. See "Golden cases" in
docs/development/testing.md. The last tests check that the legacy adapter isolates
the App that it builds in-process.
"""

import copy
import difflib
import logging
import os
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
import yaml

from .adapters import expectations, legacy
from .harness import Workspace

pytestmark = pytest.mark.integration

CASES = Path(__file__).resolve().parent / "cases" / "tree"


def load_case(path: Path) -> dict[str, Any]:
    case = yaml.safe_load(path.read_text("utf-8"))
    if not isinstance(case, dict):
        raise ValueError(f"{path.name}: a golden case must be a mapping.")
    return case


def cases(*results: str) -> list[Any]:
    """The tree cases, marked with their features; with ``results``, only the cases
    whose ``expect`` has all of them."""
    params = []
    for path in sorted(CASES.glob("*.yaml")):
        case = load_case(path)
        if all(result in case["expect"] for result in results):
            params.append(
                pytest.param(
                    path.name,
                    id=path.stem,
                    marks=pytest.mark.feature(*case["features"]),
                )
            )
    return params


def as_yaml(data: object) -> str:
    return yaml.safe_dump(
        data, sort_keys=False, allow_unicode=True, default_flow_style=None, width=4096
    )


def check(result: str, actual: object, expected: object) -> None:
    """Fail, printing the actual result as YAML, unless it is the expected one."""
    if actual == expected:
        return
    actual_text = as_yaml({result: actual})
    diff = difflib.unified_diff(
        as_yaml({result: expected}).splitlines(keepends=True),
        actual_text.splitlines(keepends=True),
        "expect",
        "actual",
    )
    pytest.fail(
        f"The {result} differs from expect.{result}:\n{''.join(diff)}\n"
        f"The actual {result}:\n{actual_text}",
        pytrace=False,
    )


def check_tree(adapter: ModuleType, workspace: Workspace, case: dict[str, Any]) -> None:
    check(
        "tree", adapter.load_tree(workspace, case), expectations(case, adapter)["tree"]
    )


@pytest.mark.parametrize("name", cases())
def test_the_command_tree_matches_the_case(
    name: str, adapter: ModuleType, workspace: Workspace
) -> None:
    check_tree(adapter, workspace, load_case(CASES / name))


@pytest.mark.parametrize("name", cases("resolve"))
def test_command_paths_resolve_as_the_case_expects(
    name: str, adapter: ModuleType, workspace: Workspace
) -> None:
    case = load_case(CASES / name)
    expected = expectations(case, adapter)["resolve"]

    actual = {path: adapter.resolve(workspace, case, path) for path in expected}

    check("resolve", actual, expected)


def test_a_changed_description_fails_the_case_and_prints_the_actual_tree(
    adapter: ModuleType, workspace: Workspace
) -> None:
    case = load_case(CASES / "wrapper_with_params.yaml")
    case["project"]["commands.yml"] = case["project"]["commands.yml"].replace(
        "description: Roll back the last release", "description: Undo the release"
    )
    actual = copy.deepcopy(expectations(case, adapter)["tree"])
    rollback = next(entry for entry in actual if entry["path"] == "deploy rollback")
    rollback["description"] = "Undo the release (./deploy rollback)"

    with pytest.raises(pytest.fail.Exception) as failure:
        check_tree(adapter, workspace, case)

    message = str(failure.value)
    assert "-  description: Roll back the last release (./deploy rollback)" in message
    assert "+  description: Undo the release (./deploy rollback)" in message
    assert yaml.safe_load(message.partition("The actual tree:\n")[2]) == {
        "tree": actual
    }


def test_the_legacy_adapter_restores_the_global_state_that_lcli_changes(
    workspace: Workspace, monkeypatch: pytest.MonkeyPatch
) -> None:
    case = {
        "user": {
            "contract_state_tool.py": "def run():\n    return 1\n",
            "commands.yml": """\
                commands:
                  run:
                    type: function
                    args:
                      command: contract_state_tool.run
                """,
        }
    }
    state = (list(sys.argv), list(sys.path), Path.cwd(), os.environ["HOME"])
    logger = logging.getLogger("APP")
    monkeypatch.setattr(logger, "handlers", [])
    monkeypatch.setattr(logger, "level", logging.CRITICAL)

    tree = legacy.load_tree(workspace, case)

    run: legacy.TreeEntry = {
        "path": "run",
        "description": None,
        "runnable": True,
        "params": [],
    }
    assert run in tree
    assert (sys.argv, sys.path, Path.cwd(), os.environ["HOME"]) == state
    assert (logger.handlers, logger.level) == ([], logging.CRITICAL)
    assert "contract_state_tool" not in sys.modules
    assert legacy.App.FLAG_DEBUG not in legacy.App._flags


def test_each_app_of_the_legacy_adapter_builds_commands_for_itself(
    workspace: Workspace,
) -> None:
    # lcli caches its command builders in a class attribute, with the App they serve.
    for _ in range(2):
        with legacy.build_app(workspace) as app:
            helper = app.get_commands().get_command_by_path(["helper"])

            assert app.get_command_builder_factory().create(helper)._app is app
