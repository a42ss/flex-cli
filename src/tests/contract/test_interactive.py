r"""Golden cases of interactive mode: input lines in, commands run and output out.

Each case in cases/interactive/*.yaml runs against every adapter. A case has:

- ``features``: the ADR-0009 features that it covers;
- ``config``: the text of the project's command file, work/.lcli/commands.yml
  (format 1);
- optionally ``user``: files, as relative path to file text, written below the user
  configuration directory (home/.config/.lcli/), such as the Python modules of
  ``lcli`` and ``function`` commands;
- optionally ``start``: the arguments after ``lcli -i``, such as ``[deploy]``;
- ``input``: the lines that the user types, in order; ``"\x04"`` is Ctrl-D, pressed
  on an empty line;
- optionally ``choose``: the answers to the chooser of ``/``, in order: the label of a
  choice, the text of a button (``CANCEL``, ``RESET``), or null for closing it
  without a choice (Escape or Ctrl-C);
- optionally ``results``: what configured commands do when they run, by path: the
  lines that the command prints, or ``{exit_code: N}`` when it fails. Other
  configured commands print nothing and succeed;
- optionally ``complete``: texts typed at the last prompt, after the input, before
  pressing Tab;
- ``expect``, the results of the session:
  - ``context``: the final context, the command path that the prompt is in (``""``
    at the top level);
  - ``ran``: the configured commands that ran, by path, in order, including the
    ``cli_info`` command of the context, which runs whenever the prompt is
    refreshed;
  - ``fallback``: the command lines that ran through the shell, in order, compared
    by their shell words (shell_words.py): the blanks between words don't matter;
  - ``chooser`` (default ``[]``): what the chooser of ``/`` offered each time it
    opened, as ``{choices, buttons}``;
  - ``completions`` (default ``{}``): each text of ``complete`` mapped to the sorted
    candidates that Tab offers;
  - ``cleared`` (default 1): how many times the screen was cleared; interactive
    mode clears it when it starts;
  - ``output``: fragments of the transcript, which must appear in this order. The
    transcript is what the terminal shows, without trailing spaces: the greeting,
    then for each line the prompt and the line, followed by what running it
    printed; then the prompt that waits for more input, unless a line ended the
    session, and what completing printed.

A failing case prints the actual session as YAML. See "Golden cases" and
"Pseudo-terminal sessions" in docs/development/testing.md.
"""

import difflib
import re
import sys
from pathlib import Path
from types import ModuleType
from typing import Any, NoReturn

import pytest
import yaml

from .adapters import expectations, legacy
from .harness import Workspace
from .shell_words import shell_words

pytestmark = pytest.mark.integration

CASES = Path(__file__).resolve().parent / "cases" / "interactive"

# The results that every case must expect, and the defaults of the others.
REQUIRED = ("context", "ran", "fallback", "output")
DEFAULTS: dict[str, Any] = {"chooser": [], "completions": {}, "cleared": 1}

# Defects of lcli 0.3.7 that contradict ADR-0009.
COMPLETION_FINDING = (
    "Finding: after / and a partial name, Tab offers nothing, because lcli looks the "
    "partial name up as a path instead of completing it, contradicting F-33"
)
VERBOSE_FINDING = (
    "Finding: interactive mode reads args.config.verbose of the context, such as the "
    "wrapper, instead of the command that runs, contradicting F-34"
)
# Two wrappers: the command release of deploy sets verbose to false, and build sets
# it to false for itself but not for its command compile.
VERBOSE_CONFIG = """
commands:
  groups:
    type: group
    commands:
      list_type: list
      deploy:
        type: wrapper
        description: Deploy the application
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
              config:
                verbose: false
      build:
        type: wrapper
        description: Build the application
        args:
          wrapper: base_wrapper
          command: ./build
          config:
            verbose: false
        commands:
          list_type: list
          compile:
            type: cli
            description: Compile the sources
            args:
              command: ./build compile
"""


class _Dumper(yaml.SafeDumper):
    """Writes text that spans several lines as a literal block."""


def _represent_text(dumper: yaml.SafeDumper, text: str) -> yaml.ScalarNode:
    style = "|" if "\n" in text else None
    return dumper.represent_scalar("tag:yaml.org,2002:str", text, style=style)


_Dumper.add_representer(str, _represent_text)


def load_case(path: Path) -> dict[str, Any]:
    case = yaml.safe_load(path.read_text("utf-8"))
    if not isinstance(case, dict):
        raise ValueError(f"{path.name}: a golden case must be a mapping.")
    return case


def cases() -> list[Any]:
    """The interactive cases, marked with their features."""
    return [
        pytest.param(
            path.name,
            id=path.stem,
            marks=pytest.mark.feature(*load_case(path)["features"]),
        )
        for path in sorted(CASES.glob("*.yaml"))
    ]


def as_yaml(data: object, flow: bool | None = None) -> str:
    """``data`` as YAML; lists of scalars in flow style unless ``flow`` is False."""
    return yaml.dump(
        data,
        Dumper=_Dumper,
        sort_keys=False,
        allow_unicode=True,
        default_flow_style=flow,
        width=4096,
    )


def unmatched_fragment(output: str, fragments: list[str]) -> str | None:
    """The first of ``fragments`` that doesn't appear in ``output`` after the
    previous ones, or None when they all appear in this order."""
    position = 0
    for fragment in fragments:
        found = output.find(fragment, position)
        if found < 0:
            return fragment
        position = found + len(fragment)
    return None


def comparable(key: str, value: Any) -> Any:
    """The result ``value`` of ``key`` as the cases compare it: the command lines of
    ``fallback`` split into shell words. A line that /bin/sh can't split stays
    text, so that it differs from every split line."""
    if key != "fallback" or not isinstance(value, list):
        return value
    lines: list[Any] = []
    for line in value:
        try:
            lines.append(shell_words(line))
        except ValueError:
            lines.append(line)
    return lines


def check_session(session: dict[str, Any], expected: dict[str, Any]) -> None:
    """Fail, printing the actual session as YAML, unless it is the expected one."""
    missing = [key for key in REQUIRED if key not in expected]
    if missing:
        raise ValueError(f"The case doesn't expect {', '.join(missing)}.")
    problems = []
    for key in ("context", "ran", "fallback", *DEFAULTS):
        want = comparable(key, expected.get(key, DEFAULTS.get(key)))
        actual = comparable(key, session[key])
        if actual != want:
            diff = difflib.unified_diff(
                as_yaml({key: want}, flow=False).splitlines(keepends=True),
                as_yaml({key: actual}, flow=False).splitlines(keepends=True),
                "expect",
                "actual",
            )
            problems.append(f"The {key} differs from expect.{key}:\n{''.join(diff)}")
    fragment = unmatched_fragment(session["output"], expected["output"])
    if fragment is not None:
        problems.append(
            "The output doesn't contain this fragment of expect.output after the "
            f"previous ones:\n{fragment}"
        )
    if problems:
        pytest.fail(
            "\n".join(problems) + f"\nThe actual session:\n{as_yaml(session)}",
            pytrace=False,
        )


@pytest.mark.parametrize("name", cases())
def test_the_session_matches_the_case(
    name: str, adapter: ModuleType, workspace: Workspace
) -> None:
    case = load_case(CASES / name)

    session = adapter.run_session(workspace, case)

    check_session(dict(session), expectations(case, adapter))


@pytest.mark.parametrize("name", cases())
def test_the_case_expects_known_results_also_after_each_change(name: str) -> None:
    # The legacy adapter doesn't use expect_after, so typos in it would go unnoticed.
    case = load_case(CASES / name)
    keys = {*REQUIRED, *DEFAULTS}

    entries = {"expect": case["expect"], **case.get("expect_after", {})}

    assert set(REQUIRED) <= set(case["expect"])
    for entry, results in entries.items():
        assert set(results) <= keys, f"{entry} expects {sorted(set(results) - keys)}"


def test_a_changed_case_fails_and_prints_the_actual_session(
    adapter: ModuleType, workspace: Workspace
) -> None:
    case = load_case(CASES / "failed_command.yaml")
    case["results"]["deploy release"] = {"exit_code": 4}
    case["expect"]["context"] = "tools"
    session = dict(adapter.run_session(workspace, case))

    with pytest.raises(pytest.fail.Exception) as failure:
        check_session(session, expectations(case, adapter))

    message = str(failure.value)
    assert "-context: tools\n+context: deploy\n" in message
    assert "this fragment of expect.output after the previous ones" in message
    assert yaml.safe_load(message.partition("The actual session:\n")[2]) == session
    assert "\nWith errors (exit code 4)\n" in session["output"]


def test_output_fragments_must_appear_in_order() -> None:
    output = "lcli\n> q\nBye"

    assert unmatched_fragment(output, ["lcli\n", "> q", "Bye"]) is None
    assert unmatched_fragment(output, ["Bye", "> q"]) == "> q"
    assert unmatched_fragment(output, ["Bye\n"]) == "Bye\n"


def test_fallback_command_lines_are_compared_by_their_shell_words() -> None:
    expected = {
        "context": "deploy",
        "ran": [],
        "fallback": [
            "/opt/acme/bin/acme deploy",
            "/opt/acme/bin/acme deploy release --version 2",
        ],
        "output": [],
    }
    session = {
        **DEFAULTS,
        "context": "deploy",
        "ran": [],
        "fallback": [
            " /opt/acme/bin/acme   deploy ",
            "/opt/acme/bin/acme deploy\trelease --version 2\n",
        ],
        "output": "",
    }

    check_session(session, expected)

    session["fallback"][1] = "/opt/acme/bin/acme deploy release '--version 2'"
    with pytest.raises(pytest.fail.Exception, match="The fallback differs"):
        check_session(session, expected)


@pytest.mark.feature("F-33")
def test_tab_after_a_slash_completes_a_partial_name(
    adapter: ModuleType, workspace: Workspace, request: pytest.FixtureRequest
) -> None:
    if adapter is legacy:
        request.applymarker(pytest.mark.xfail(strict=True, reason=COMPLETION_FINDING))
    case = load_case(CASES / "completion_at_the_top_level.yaml")
    case["complete"] = ["/ de", "/ deploy ro"]

    completions = adapter.run_session(workspace, case)["completions"]

    assert "deploy" in completions["/ de"]
    assert "rollback" in completions["/ deploy ro"]


@pytest.mark.feature("F-34")
@pytest.mark.parametrize(
    ("path", "echoed"),
    [
        pytest.param("deploy release", False, id="verbose-false-on-the-command"),
        pytest.param("build compile", True, id="verbose-false-on-the-wrapper"),
    ],
)
def test_the_echo_follows_the_verbose_setting_of_the_command(
    adapter: ModuleType,
    workspace: Workspace,
    request: pytest.FixtureRequest,
    path: str,
    echoed: bool,
) -> None:
    if adapter is legacy:
        request.applymarker(pytest.mark.xfail(strict=True, reason=VERBOSE_FINDING))
    context, name = path.split()
    case = {"config": VERBOSE_CONFIG, "start": [context], "input": [name]}

    session = adapter.run_session(workspace, case)

    assert session["ran"] == [path]
    assert (f"\nCommand: {path}\n" in session["output"]) is echoed, session["output"]


def test_the_legacy_adapter_undoes_its_stubs(workspace: Workspace) -> None:
    def state() -> tuple[object, ...]:
        prompt = legacy.interactive.LcliPrompt
        return (
            legacy.CommandRunner.__call__,
            prompt.run,
            prompt._invoke_shell,
            legacy.interactive.AskQuestions,
            legacy.interactive.subprocess,
            legacy.App.translator,
            vars(legacy.App)["__"],
            sys.modules.get("readline"),
        )

    before = state()

    legacy.run_session(workspace, load_case(CASES / "completion_in_a_context.yaml"))

    assert state() == before


@pytest.mark.parametrize(
    ("script", "problem"),
    [
        ({"choose": []}, "The chooser of / opened, but 'choose' has no answer."),
        ({"choose": ["deploy", "tools"]}, "didn't ask for the answers ['tools']"),
        ({"choose": ["release"]}, "doesn't offer 'release', only deploy, helper,"),
        ({"choose": "deploy"}, "'choose' must be a list"),
        ({"input": ["/", None]}, "'input' must be a list of strings"),
        ({"results": {"deploy release": {"exit_code": 0}}}, "'results.deploy release'"),
    ],
    ids=["no-answer", "unused-answer", "not-offered", "answers", "input", "results"],
)
def test_the_legacy_adapter_rejects_a_case_that_scripts_the_session_wrongly(
    workspace: Workspace, script: dict[str, Any], problem: str
) -> None:
    case = {"config": load_case(CASES / "chooser.yaml")["config"], "input": ["/"]}

    with pytest.raises(ValueError, match=re.escape(problem)):
        legacy.run_session(workspace, {**case, **script})


def test_the_legacy_adapter_fails_when_a_command_has_no_path(
    workspace: Workspace, monkeypatch: pytest.MonkeyPatch
) -> None:
    # LcliPrompt runs a command through the shell after any error, so the adapter
    # raises the error after the session instead.
    def nowhere(*arguments: object) -> NoReturn:
        raise LookupError("The command isn't in the tree.")

    monkeypatch.setattr(legacy, "_location", nowhere)

    with pytest.raises(LookupError, match="The command isn't in the tree."):
        legacy.run_session(workspace, load_case(CASES / "failed_command.yaml"))
