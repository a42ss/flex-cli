"""The adapter for today's implementation, flex-cli 0.3.7.

This is the only contract-test module that imports the code under test (lcli,
flex_framework, flex_ansible or fire); every other contract test observes the
programs from the outside. Later tasks add the functions that golden-case tests call,
together with the cases that need them.
"""

import contextlib
import functools
import importlib
import inspect
import io
import logging
import os
import shlex
import subprocess
import sys
import warnings
from collections.abc import Iterator, Mapping
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any, TypedDict

import pytest
from blessings import Terminal
from prompt_toolkit.completion import CompleteEvent, Completer
from prompt_toolkit.document import Document

import lcli
from lcli.__main__ import process_working_directory
from lcli.app import App
from lcli.app_mode import interactive
from lcli.app_mode.fire import Fire
from lcli.command import input as command_input
from lcli.command import subprocess as command_subprocess
from lcli.command.builders import CommandBuilderFactory
from lcli.command.subprocess import CommandRunner
from lcli.command.wrappers import ManualWrapper
from lcli.config import Command, CommandCollection, ConfigException
from lcli.input import prompt as input_prompt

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


# ----------------------------------------------------------------------------------
# Rendering (PLAN-0004-T04): the golden cases of cases/render/ (test_rendering.py).
# ----------------------------------------------------------------------------------


# A deprecation warning that Fire 0.7 triggers on Python 3.14 and newer when it calls a
# command.
FIRE_CALL_WARNINGS = r"'asyncio\.iscoroutinefunction' is deprecated"


class Rendering(TypedDict):
    """What a configured command runs: the results that render cases compare."""

    # The string that the command passes to /bin/sh -c; None when it runs nothing.
    command: str | None
    # The working directory of /bin/sh, relative to work/ ("." for work/ itself);
    # None when the command runs nothing.
    cwd: str | None
    # The parameters that the command prompted for, by key, in order.
    prompts: list[str]
    # The parameters whose prompt completes choices (list and autocomplete), by key,
    # mapped to the choices that it offers, in order.
    offered: dict[str, list[str]]
    # The commands that listed the choices of a parameter (choices_cmd), as argument
    # lists, in order. They don't run: their output comes from the case.
    choices_commands: list[list[str]]


def render(workspace: Workspace, case: Mapping[str, Any]) -> Rendering:
    """Run the configured command of a render case, and return what it would run.

    The command line is ``lcli <command> [--<name> <value>]... [<extra_args>]``: the
    path ``case["command"]``, an option for each item of ``case["cli_values"]``, and
    the words of ``case["extra_args"]``. The App is built in-process from
    ``case["config"]``, the project's commands.yml, and runs as lcli's main() runs
    it, through Fire. subprocess.Popen records the call of the command's
    CommandRunner instead of starting a process. ParametersReader.read() takes the
    values of config parameters from the configuration as usual. It prompts with
    AskQuestions, whose prompt_toolkit prompts are replaced: they record the choices
    that the real completer offers, and answer from ``case["answers"]``, parameter
    keys mapped to answers. A choices_cmd doesn't run either: it is recorded, and
    its output is the text that ``case["choices_output"]`` maps the command to.
    Raises ValueError for a case that scripts the run wrongly, such as a path that
    doesn't reach a configured command, or a prompt without an answer.
    """
    arguments = _command_line(case)
    answers = _texts_of(case, "answers")
    listings = {
        " ".join(command.split()): output
        for command, output in _texts_of(case, "choices_output").items()
    }
    config = case.get("config")
    if not isinstance(config, str):
        raise ValueError("'config' must be the text of the project's commands.yml.")
    rendering: Rendering = {
        "command": None,
        "cwd": None,
        "prompts": [],
        "offered": {},
        "choices_commands": [],
    }
    runners: list[CommandRunner] = []
    processes: list[tuple[object, dict[str, Any]]] = []
    output = io.StringIO()
    exit_code: object = None
    run_command = CommandRunner.__call__

    @functools.wraps(run_command)
    def run(runner: CommandRunner, **values: Any) -> Any:
        runners.append(runner)
        return run_command(runner, **values)

    def prompts(questions: Mapping[str, Any]) -> _ScriptedPrompts:
        return _ScriptedPrompts(questions, rendering, answers)

    def popen(args: object, **options: Any) -> _FinishedProcess:
        processes.append((args, options))
        return _FinishedProcess()

    def choices(args: list[str], **options: Any) -> bytes:
        # ParametersReader.read() runs the choices_cmd of list and autocomplete
        # parameters, without a shell, before it prompts.
        rendering["choices_commands"].append(list(args))
        listing = listings.get(" ".join(args))
        if listing is None:
            raise ValueError(
                f"'choices_output' has no output for {shlex.join(args)!r}, which "
                "lists the choices of a parameter."
            )
        return listing.encode()

    with (
        build_app(workspace, *arguments, project={"commands.yml": config}) as app,
        pytest.MonkeyPatch.context() as patch,
    ):
        patch.setattr(CommandRunner, "__call__", run)
        patch.setattr(command_input, "AskQuestions", prompts)
        patch.setattr(
            command_input, "subprocess", SimpleNamespace(check_output=choices)
        )
        patch.setattr(
            command_subprocess,
            "subprocess",
            SimpleNamespace(
                Popen=popen, PIPE=subprocess.PIPE, DEVNULL=subprocess.DEVNULL
            ),
        )
        with (
            contextlib.redirect_stdout(output),
            contextlib.redirect_stderr(output),
            warnings.catch_warnings(),
        ):
            warnings.filterwarnings("ignore", FIRE_CALL_WARNINGS, DeprecationWarning)
            try:
                app.run()
            except SystemExit as error:
                # Fire exits after it prints help or a usage error.
                exit_code = error.code
    command_line = shlex.join(["lcli", *arguments])
    if not runners or exit_code not in (None, 0):
        raise ValueError(
            f"{command_line} didn't run a configured command:\n{output.getvalue()}"
        )
    if len(processes) > 1:
        raise ValueError(f"{command_line} ran {len(processes)} processes, not one.")
    for args, options in processes:
        if not (isinstance(args, str) and options.get("shell") is True):
            raise ValueError(f"{command_line} didn't run /bin/sh -c: {args!r}")
        rendering["command"] = args
        rendering["cwd"] = _relative_directory(options.get("cwd"), workspace.work)
    return rendering


class _ScriptedPrompts(input_prompt.AskQuestions):
    """AskQuestions, with which ParametersReader.read() prompts for the parameters of a
    command, with scripted prompts in place of prompt_toolkit's.

    It asks as AskQuestions does: with a text dialog (input_dialog) for an input
    parameter, and with a prompt that completes the choices (prompt) for the others.
    The scripted dialog and prompt record the choices that the prompt's completer
    offers when Tab is pressed on an empty line, and answer from a script.
    """

    def __init__(
        self,
        questions: Mapping[str, Any],
        rendering: Rendering,
        answers: Mapping[str, str],
    ) -> None:
        super().__init__(dict(questions))
        self._rendering = rendering
        self._answers = answers
        # The parameter that AskQuestions is asking for.
        self._key = ""

    def ask(self) -> dict[str, str]:
        keys = list(self._questions)
        missing = [key for key in keys if key not in self._answers]
        if missing:
            # Checked first: AskQuestions turns an error in a prompt into a
            # cancelled prompt.
            raise ValueError(
                f"'answers' has no answer for {', '.join(missing)}, which the command "
                "prompts for."
            )
        self._rendering["prompts"].extend(keys)
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(input_prompt, "input_dialog", self._dialog)
            patch.setattr(input_prompt, "prompt", self._prompt)
            answers: dict[str, str] = super().ask()
        return answers

    def ask_text(self, question: Mapping[str, Any]) -> str:
        self._key = question["name"]
        answer: str = super().ask_text(question)
        return answer

    def ask_autocompleter(self, question: Mapping[str, Any]) -> str:
        self._key = question["name"]
        answer: str = super().ask_autocompleter(question)
        return answer

    def _dialog(self, **options: object) -> SimpleNamespace:
        # ask_text() runs the application that input_dialog() returns.
        return SimpleNamespace(run=lambda: self._answers[self._key])

    def _prompt(self, message: str, *, completer: Completer, **options: object) -> str:
        offered = completer.get_completions(
            Document(""), CompleteEvent(completion_requested=True)
        )
        self._rendering["offered"][self._key] = [choice.text for choice in offered]
        return self._answers[self._key]


class _FinishedProcess:
    """Stands in for the process of a configured command: it printed nothing and
    succeeded."""

    returncode = 0

    def communicate(self, *arguments: object, **options: object) -> tuple[bytes, bytes]:
        return b"", b""


def _command_line(case: Mapping[str, Any]) -> list[str]:
    """The words after ``lcli`` that run the command of a render case."""
    path = case.get("command")
    if not (isinstance(path, str) and path.split()):
        raise ValueError("'command' must be a command path, such as 'deploy release'.")
    options = [
        word
        for name, value in _texts_of(case, "cli_values").items()
        for word in (f"--{name}", value)
    ]
    extra = case.get("extra_args") or []
    if not (isinstance(extra, list) and all(isinstance(word, str) for word in extra)):
        raise ValueError("'extra_args' must be a list of strings, such as [-, now].")
    return [*path.split(), *options, *extra]


def _texts_of(case: Mapping[str, Any], key: str) -> dict[str, str]:
    """``case[key]``: a mapping of names to strings, empty when the key is missing."""
    values = case.get(key) or {}
    if not (
        isinstance(values, Mapping)
        and all(isinstance(n, str) and isinstance(v, str) for n, v in values.items())
    ):
        raise ValueError(f"'{key}' must map names to strings, such as {{message: x}}.")
    return dict(values)


def _relative_directory(directory: object, base: Path) -> str:
    """The working directory ``directory`` of a process started in ``base`` (None:
    ``base`` itself), relative to ``base`` when it's inside it."""
    path = Path(os.path.normpath(base / str(directory or ".")))
    return path.relative_to(base).as_posix() if path.is_relative_to(base) else str(path)


# ----------------------------------------------------------------------------------
# Interactive sessions (PLAN-0004-T05): the golden cases of cases/interactive/
# (test_interactive.py).
# ----------------------------------------------------------------------------------

# In the input of a case: Ctrl-D, pressed on an empty line.
CTRL_D = "\x04"

# The characters that end the word that Tab completes: the default of Python's
# readline module, which cmd.Cmd keeps.
COMPLETER_DELIMITERS = " \t\n`~!@#$%^&*()-=+[{]}\\|;:'\",<>/?"


class ChooserOffer(TypedDict):
    """What the chooser of / offered: the labels of its choices, and its buttons."""

    choices: list[str]
    buttons: list[str]


class Session(TypedDict):
    """The results of an interactive session that golden cases compare."""

    # The command path of the final context, names separated by spaces; "" at the
    # top level.
    context: str
    # The configured commands that ran, by tree path, in order.
    ran: list[str]
    # The command lines that ran through the shell, in order.
    fallback: list[str]
    # What the chooser offered, each time it opened.
    chooser: list[ChooserOffer]
    # Each text of the case's "complete", mapped to the candidates that Tab offers.
    completions: dict[str, list[str]]
    # How many times the screen was cleared.
    cleared: int
    # What the terminal showed, without trailing spaces.
    output: str


def run_session(workspace: Workspace, case: Mapping[str, Any]) -> Session:
    """Run the interactive session of a case: ``lcli -i <start>``, then its input.

    The App is built in-process from ``case["config"]``, the project's commands.yml,
    and the files of ``case["user"]``. LcliPrompt runs with the stubs of
    src/tests/integration/test_interactive_navigation.py: a command runner that
    records the configured commands and does what ``case["results"]`` scripts, an
    _invoke_shell that records the command lines instead of running them, a screen
    clearing that only counts, and a chooser that answers from ``case["choose"]``.
    In place of cmd's loop, LcliPrompt.run() writes the greeting and, for each line
    of ``case["input"]``, the prompt and the line, and runs the line with onecmd(),
    until a line ends the session. Then each text of ``case["complete"]`` is
    completed at the last prompt, as readline does on Tab. Raises ValueError for a
    case that scripts the session wrongly.
    """
    start = _strings_of(case, "start")
    lines = _strings_of(case, "input")
    texts = _strings_of(case, "complete")
    answers = _answers_of(case)
    results = _scripted_results(case.get("results") or {})
    session: Session = {
        "context": "",
        "ran": [],
        "fallback": [],
        "chooser": [],
        "completions": {},
        "cleared": 0,
        "output": "",
    }
    prompts: list[interactive.LcliPrompt] = []
    errors: list[Exception] = []
    screen = io.StringIO()
    with build_app(
        workspace,
        "-i",
        *start,
        user=case.get("user"),
        project={"commands.yml": case["config"]},
    ) as app:

        def run_configured_command(runner: CommandRunner, **arguments: str) -> Any:
            try:
                # The tree path of the wrapper that the command belongs to.
                wrapper = _location(app.get_commands(), runner._parent_command)
            except Exception as error:
                # LcliPrompt would take the error for a command that doesn't exist.
                errors.append(error)
                raise
            path = " ".join((*wrapper, runner._command.name))
            session["ran"].append(path)
            return _configured_result(runner._command, results.get(path))

        def invoke_shell(
            prompt: interactive.LcliPrompt, command: str, output: str = "implicit"
        ) -> list[str] | None:
            session["fallback"].append(prompt.get_full_shell_command(command))
            return [] if output == "list" else None

        def run(prompt: interactive.LcliPrompt) -> None:
            prompts.append(prompt)
            _feed(prompt, lines)

        def chooser(questions: Mapping[str, Any]) -> _ScriptedChooser:
            return _ScriptedChooser(questions, session["chooser"], answers)

        def clear(arguments: list[str], check: bool) -> None:
            # Stands in for the subprocess.run() that clears the screen.
            session["cleared"] += 1

        plain = Terminal(force_styling=None)
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(CommandRunner, "__call__", run_configured_command)
            patch.setattr(interactive.LcliPrompt, "_invoke_shell", invoke_shell)
            patch.setattr(interactive.LcliPrompt, "run", run)
            patch.setattr(interactive, "subprocess", SimpleNamespace(run=clear))
            patch.setattr(interactive, "AskQuestions", chooser)
            # Text without colors, as on a terminal that doesn't support them.
            patch.setattr(App, "translator", plain)
            patch.setattr(App, "__", plain)
            with (
                contextlib.redirect_stdout(screen),
                contextlib.redirect_stderr(screen),
            ):
                app.run()
                (prompt,) = prompts
                session["completions"] = {
                    text: _complete(prompt, text) for text in texts
                }
    if errors:
        raise errors[0]
    if answers:
        raise ValueError(f"The chooser of / didn't ask for the answers {answers}.")
    session["context"] = prompt.current_command
    session["output"] = "\n".join(
        line.rstrip() for line in screen.getvalue().split("\n")
    )
    return session


class _ScriptedChooser:
    """Stands in for AskQuestions, the full-screen chooser of /.

    It records what it offers, and answers from a script: the label of a choice, the
    text of a button, or None for closing it without a choice (Escape or Ctrl-C).
    """

    def __init__(
        self,
        questions: Mapping[str, Any],
        offers: list[ChooserOffer],
        answers: list[str | None],
    ) -> None:
        question = questions["command"]
        choices = question["choices"]
        # Names, or values mapped to the labels shown ({"CANCEL": "N/A"}).
        labels = choices if isinstance(choices, dict) else {c: c for c in choices}
        buttons = [button["text"] for button in question["buttons"].values()]
        self._values = {str(label): value for value, label in labels.items()}
        self._values.update({text: text for text in buttons})
        self._answers = answers
        offers.append(
            {"choices": [str(label) for label in labels.values()], "buttons": buttons}
        )

    def ask(self) -> dict[str, str]:
        if not self._answers:
            raise ValueError("The chooser of / opened, but 'choose' has no answer.")
        answer = self._answers.pop(0)
        if answer is None:
            raise interactive.InterruptedInputException("Closed", {})
        if answer not in self._values:
            raise ValueError(
                f"The chooser of / doesn't offer {answer!r}, only "
                f"{', '.join(self._values)}."
            )
        return {"command": self._values[answer]}


def _strings_of(case: Mapping[str, Any], key: str) -> list[str]:
    """``case[key]``: a list of strings, empty when the key is missing."""
    values = case.get(key) or []
    if not (isinstance(values, list) and all(isinstance(v, str) for v in values)):
        raise ValueError(f"'{key}' must be a list of strings, such as [\"?\"].")
    return list(values)


def _answers_of(case: Mapping[str, Any]) -> list[str | None]:
    """``case["choose"]``: a list of strings and nulls, empty when it's missing."""
    answers = case.get("choose") or []
    if not (
        isinstance(answers, list)
        and all(answer is None or isinstance(answer, str) for answer in answers)
    ):
        raise ValueError("'choose' must be a list of labels, button texts and nulls.")
    return list(answers)


def _scripted_results(results: Mapping[str, Any]) -> dict[str, list[str] | int]:
    """Check ``case["results"]``, paths mapped to the lines that a command prints or
    to ``{exit_code: N}``, and return the paths mapped to the lines or to N."""
    scripted: dict[str, list[str] | int] = {}
    for path, result in results.items():
        if isinstance(result, list) and all(isinstance(line, str) for line in result):
            scripted[path] = result
        elif (
            isinstance(result, Mapping)
            and set(result) == {"exit_code"}
            and type(result["exit_code"]) is int
            and 0 < result["exit_code"] < 256
        ):
            scripted[path] = result["exit_code"]
        else:
            raise ValueError(
                f"'results.{path}' must be the lines that the command prints, or "
                "{exit_code: N} with N from 1 to 255."
            )
    return scripted


def _configured_result(command: Command, result: list[str] | int | None) -> Any:
    """Do what CommandRunner.__call__ does for ``command`` when its process prints
    the lines ``result``, or fails with the exit code ``result``."""
    lists = command.type != "bash-script" and (
        command.name == "cli_info"
        or command.args.config.get("output", "implicit") == "list"
    )
    if isinstance(result, int):
        if lists:
            return []
        raise interactive.CommandFailedError(result)
    if lists:
        return list(result or [])
    # The process of an implicit command prints to the terminal.
    for line in result or []:
        print(line)
    return None


def _feed(prompt: interactive.LcliPrompt, lines: list[str]) -> None:
    """Do what cmd's loop does with the input ``lines``, and write what a terminal
    shows: the greeting, then for each line the prompt and the line, before onecmd()
    runs it, and at the end the prompt that waits for more input."""
    if prompt.intro:
        prompt.stdout.write(f"{prompt.intro}\n")
    for line in lines:
        prompt.stdout.write(prompt.prompt)
        if line == CTRL_D:
            # cmd's loop reads the end of the input as the line EOF.
            line = "EOF"
        else:
            prompt.stdout.write(f"{line}\n")
        if prompt.onecmd(line):
            return
    prompt.stdout.write(prompt.prompt)


def _complete(prompt: interactive.LcliPrompt, text: str) -> list[str]:
    """The candidates that Tab offers at the end of ``text``, which readline gets
    from LcliPrompt.complete(); sorted, without duplicates, as readline shows them."""
    begin = max(text.rfind(character) for character in COMPLETER_DELIMITERS) + 1
    readline = ModuleType("readline")
    vars(readline).update(
        get_line_buffer=lambda: text,
        get_begidx=lambda: begin,
        get_endidx=lambda: len(text),
    )
    candidates: list[str] = []
    with pytest.MonkeyPatch.context() as patch:
        patch.setitem(sys.modules, "readline", readline)
        while (candidate := prompt.complete(text[begin:], len(candidates))) is not None:
            candidates.append(candidate)
    return sorted(set(candidates))
