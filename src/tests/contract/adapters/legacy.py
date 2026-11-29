"""The adapter for today's implementation, flex-cli 0.3.7.

This is the only contract-test module that imports the code under test (lcli,
flex_framework, flex_ansible or fire); every other contract test observes the
programs from the outside. Later tasks add the functions that golden-case tests call,
together with the cases that need them.
"""

import contextlib
import importlib
import inspect
import logging
import os
import sys
import warnings
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any, TypedDict

import pytest

import lcli
from lcli.__main__ import process_working_directory
from lcli.app import App
from lcli.app_mode.fire import Fire
from lcli.command.builders import CommandBuilderFactory
from lcli.command.subprocess import CommandRunner
from lcli.command.wrappers import ManualWrapper
from lcli.config import Command, CommandCollection, ConfigException

from ..harness import Workspace

# The deliberate changes of ADR-0009 (C-NN) that this implementation has made: none,
# it's the baseline.
IMPLEMENTS: frozenset[str] = frozenset()

# The version of the implementation that this adapter drives.
VERSION: str = lcli.__version__


# ----------------------------------------------------------------------------------
# The application: lcli's App, built in-process from a case's configuration files.
# ----------------------------------------------------------------------------------

# Deprecation warnings that pinject's scan of the imported modules triggers on some
# Python versions, as in the lcli_app fixture of src/tests/conftest.py.
PINJECT_SCAN_WARNINGS = r"(typing\.(io|re)|'_UnionGenericAlias') is deprecated"


@contextlib.contextmanager
def build_app(
    workspace: Workspace,
    *arguments: str,
    user: Mapping[str, str] | None = None,
    project: Mapping[str, str] | None = None,
) -> Iterator[App]:
    """Build, in-process, the lcli App that ``lcli <arguments>`` builds in work/.

    ``user`` and ``project`` map relative file paths to file text, like the ``user``
    and ``project`` of a case. They're written below the user configuration directory
    (home/.config/.lcli/) and the project directory (work/.lcli/), so they can hold
    format-1 command files and the Python modules of lcli and function commands. The
    App is built as lcli's main() builds it, but without the configuration cache (as
    with -d), so that it always reads the files.

    Everything that building the App changes globally is restored when the block
    ends: HOME, the cwd, sys.argv, sys.path, App's class-level flags, the cached
    command builders, the handlers and the level of the APP logger, and the modules
    imported from the workspace.
    """
    for path, text in (user or {}).items():
        workspace.user_config(path, text)
    for path, text in (project or {}).items():
        workspace.project_config(path, text)
    importlib.invalidate_caches()
    logger = logging.getLogger("APP")
    handlers, level = list(logger.handlers), logger.level
    modules = set(sys.modules)
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("HOME", str(workspace.home))
        patch.chdir(workspace.work)
        patch.setattr(sys, "argv", ["lcli", *arguments])
        patch.setattr(sys, "path", list(sys.path))
        # No bytecode for the workspace's modules, which a case may change.
        patch.setattr(sys, "dont_write_bytecode", True)
        patch.setattr(App, "_flags", {})
        patch.setattr(CommandBuilderFactory, "_builders_instances_cache", {})
        try:
            with warnings.catch_warnings():
                warnings.filterwarnings(
                    "ignore", PINJECT_SCAN_WARNINGS, DeprecationWarning
                )
                app = App(
                    app_path=os.path.dirname(lcli.__file__),
                    cwd=process_working_directory(),
                    executable_name=lcli.EXECUTABLE_NAME,
                    init_params={"flags": [App.FLAG_DEBUG]},
                )
            yield app
        finally:
            for handler in [h for h in logger.handlers if h not in handlers]:
                logger.removeHandler(handler)
                handler.close()
            logger.setLevel(level)
            _forget_modules(set(sys.modules) - modules, workspace.root)


def _forget_modules(names: set[str], directory: Path) -> None:
    """Remove the modules ``names`` that were imported from below ``directory``."""
    root = directory.resolve()
    for name in names:
        file = getattr(sys.modules.get(name), "__file__", None)
        if file and Path(file).resolve().is_relative_to(root):
            del sys.modules[name]


# ----------------------------------------------------------------------------------
# Command trees: the golden cases of cases/tree/ (test_trees.py).
# ----------------------------------------------------------------------------------

# The management commands that ADR-0010 (rule 8) builds in and reserves: neutral trees
# leave out the top-level commands with these names.
RESERVED_NAMES = frozenset(
    {
        "cache",
        "completion",
        "config",
        "doctor",
        "help",
        "plugins",
        "proxy",
        "shell",
        "trust",
        "version",
    }
)


class TreeEntry(TypedDict):
    """A command of a neutral command tree."""

    # The names from the top level down to the command, separated by spaces.
    path: str
    description: str | None
    # Whether the command runs something, rather than only listing subcommands.
    runnable: bool
    params: list[str]


def load_tree(workspace: Workspace, case: Mapping[str, Any]) -> list[TreeEntry]:
    """Return the neutral command tree that ``lcli`` exposes for a tree case.

    The tree consists of the objects that Fire exposes, from
    Fire.get_available_commands([]): the groups (ManualWrapper), the CommandRunner
    attributes of wrappers, and the public methods and nested classes of Python
    objects. An entry's description is the documentation that Fire shows. Its params
    are the configured parameters of a command runner, or the parameters of a Python
    callable (for a class, of its constructor). The entries are sorted by path,
    without the names that start with "-", the top-level RESERVED_NAMES and the h()
    method of tools (D-04).
    """
    with build_app(
        workspace, user=case.get("user"), project=case.get("project")
    ) as app:
        return _neutral_tree(Fire(app).get_available_commands([]), ())


def resolve(workspace: Workspace, case: Mapping[str, Any], path: str) -> str | None:
    """Return the tree path of the command that ``lcli <path>`` reaches, or None.

    ``path`` is command names separated by spaces. As lcli does, the first name is
    looked up among the top-level commands and then, transparently, in the groups
    (F-09); the other names are the subcommands below it. The result is the path of
    the command in load_tree()'s tree, or None when ``lcli <path>`` doesn't reach a
    command of the neutral tree.
    """
    words = path.split()
    if not words:
        raise ValueError("resolve() needs a command path.")
    with build_app(
        workspace, *words, user=case.get("user"), project=case.get("project")
    ) as app:
        found = _lookup(app.get_commands(), words[0])
        # Fire exposes the found command alone, without the groups around it.
        parent = () if found is None else _location(app.get_commands(), found)[:-1]
        tree = _neutral_tree(Fire(app).get_available_commands(words), parent)
    target = " ".join((*parent, *words))
    return target if any(entry["path"] == target for entry in tree) else None


def _neutral_tree(node: object, parent: tuple[str, ...]) -> list[TreeEntry]:
    entries = [
        entry
        for path, entry in _walk(node, parent)
        if path[0] not in RESERVED_NAMES
        and not any(name.startswith("-") for name in path)
    ]
    return sorted(entries, key=lambda entry: entry["path"].split(" "))


def _walk(
    node: object, parent: tuple[str, ...]
) -> Iterator[tuple[tuple[str, ...], TreeEntry]]:
    for name, member in _members(node):
        path = (*parent, name)
        yield (
            path,
            {
                "path": " ".join(path),
                "description": inspect.getdoc(member),
                "runnable": isinstance(member, CommandRunner)
                or inspect.isroutine(member),
                "params": _params(node, name, member),
            },
        )
        yield from _walk(member, path)


def _members(node: object) -> list[tuple[str, object]]:
    """The subcommands of a node of the tree that Fire exposes."""
    if isinstance(node, ManualWrapper):
        return [(name, node[name]) for name in node]
    if isinstance(node, CommandRunner) or inspect.isroutine(node):
        return []
    members = []
    for name in dir(node):
        if name.startswith("_"):
            continue
        member = getattr(node, name)
        if name == "h" and inspect.isroutine(member):
            continue  # The completion helper of tools (D-04).
        if (
            inspect.isroutine(member)
            or inspect.isclass(member)
            or isinstance(member, CommandRunner)
        ):
            members.append((name, member))
    return members


def _params(owner: object, name: str, member: object) -> list[str]:
    if isinstance(member, CommandRunner):
        # The runner keeps its command's configuration in a private attribute.
        return list(member._command.args.params or [])
    if not (inspect.isroutine(member) or inspect.isclass(member)):
        return []
    names = list(inspect.signature(member).parameters)
    if inspect.isclass(owner) and inspect.isfunction(
        inspect.getattr_static(owner, name)
    ):
        # Fire calls the methods of a class on an instance: without self.
        return names[1:]
    return names


def _lookup(commands: CommandCollection, name: str) -> Command | None:
    """The command that Fire.get_available_commands() finds for a path that starts
    with ``name``, or None when it exposes every command instead."""
    try:
        return commands.get_command_by_path([name], return_first_executable=True)
    except ConfigException:
        return None


def _location(commands: CommandCollection, target: Command) -> tuple[str, ...]:
    """The names of ``target`` and the groups above it in the tree that Fire exposes,
    where a group named "groups" is merged into its parent (F-09)."""
    for key in commands:
        command = commands.get_command(key)
        if command is target:
            return (key,)
        if command.is_group():
            with contextlib.suppress(LookupError):
                inner = _location(command.commands, target)
                return inner if key == "groups" else (key, *inner)
    raise LookupError(f"{target.name} isn't in the command tree.")
