import inspect
import json
import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

import lcli
from lcli.app import App
from lcli.app_mode.fire import Fire
from lcli.command.subprocess import CommandRunner
from lcli.command.wrappers import ManualWrapper

pytestmark = pytest.mark.integration

SRC = Path(__file__).resolve().parents[2]
FIXTURE_CONFIGS = Path(__file__).resolve().parents[1] / "fixtures" / "configs"

# Representative command configs, loaded on top of the built-in defaults.
CONFIGS: dict[str, Path | None] = {
    "defaults": None,
    "gitw": Path(lcli.__file__).parent / "config/samples/commands/gitw.yml",
    "wrapper_with_params": FIXTURE_CONFIGS / "wrapper_with_params.yml",
}


def _commands(name: str) -> str | None:
    config_file = CONFIGS[name]
    return None if config_file is None else config_file.read_text(encoding="utf-8")


def _doc(node: object) -> str | None:
    return inspect.cleandoc(node.__doc__) if node.__doc__ else None


def _dotted_name(node: object) -> str:
    return f"{getattr(node, '__module__', '')}.{getattr(node, '__qualname__', '')}"


def _describe(node: object) -> dict[str, object]:
    """Describe a Fire command tree with sorted keys and no addresses or paths."""
    if isinstance(node, ManualWrapper):
        return {
            "doc": _doc(node),
            "commands": {key: _describe(node[key]) for key in sorted(node)},
        }
    if isinstance(node, CommandRunner):
        # The runner keeps its command config and defaults in private attributes.
        params = node._command.args.params
        return {
            "type": "CommandRunner",
            "doc": _doc(node),
            "params": {}
            if params is None
            else {name: params.get_param(name).type for name in sorted(params)},
            "defaults": sorted(node._local_variables.get_all()),
        }
    if inspect.isroutine(node) or inspect.isclass(node):
        kind = "class" if inspect.isclass(node) else "function"
        return {"type": kind, "target": _dotted_name(node), "doc": _doc(node)}
    members = {
        name: _describe(getattr(node, name))
        for name in sorted(dir(node))
        if not name.startswith("_") and callable(getattr(node, name))
    }
    return {"type": _dotted_name(type(node)), "doc": _doc(node), "members": members}


@pytest.mark.parametrize("name", list(CONFIGS))
def test_fire_command_tree_matches_snapshot(
    name: str,
    lcli_app: Callable[..., App],
    snapshot: Callable[[str, str], None],
) -> None:
    app = lcli_app(commands=_commands(name))

    tree = Fire(app).get_available_commands([])

    snapshot(
        json.dumps(_describe(tree), indent=2, sort_keys=True) + "\n",
        f"fire/{name}.tree.json",
    )


@pytest.mark.parametrize("name", list(CONFIGS))
def test_lcli_help_matches_snapshot(
    name: str, isolated_home: Path, snapshot: Callable[[str, str], None]
) -> None:
    commands = _commands(name)
    if commands is not None:
        (Path.cwd() / ".lcli").mkdir()
        (Path.cwd() / ".lcli" / "commands.yml").write_text(commands, encoding="utf-8")

    result = subprocess.run(  # noqa: S603 -- Tests launch the current interpreter with fixed arguments.
        [sys.executable, "-m", "lcli", "--", "--help"],
        # Interpreter warnings (for example SyntaxWarnings printed while a dependency
        # is compiled for the first time) depend on the environment, not on lcli.
        env={
            **os.environ,
            "PYTHONPATH": str(SRC),
            "NO_COLOR": "1",
            "PYTHONWARNINGS": "ignore",
        },
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    snapshot(result.stdout + result.stderr, f"fire/{name}.help.txt")
