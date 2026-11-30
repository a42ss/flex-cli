"""Contract tests of the lcli command line: running configured and Python commands,
listing commands, flags, pass-through arguments, help, completion and exit codes
(ADR-0009: F-12 to F-15 and F-20 to F-27, and running the commands of F-16, F-18 and
F-19).

The configured commands run fake executables, which record each run in calls.jsonl;
the tests that run them check the complete list. The Python commands live in the user
configuration directory, whose code ADR-0010 trusts implicitly (C-05). Without a
terminal (stdin is /dev/null), lcli can't prompt; the tests that answer a prompt, or
interrupt a command, run lcli on a pseudo-terminal.
"""

import os
import re
import signal
from importlib import metadata

import pytest

from .harness import Cli, PtySessions, Workspace

pytestmark = pytest.mark.integration

# The version of the installed distribution.
VERSION = metadata.version("flex-cli")

# Seconds to wait for lcli to start, and for the other output, on a loaded machine.
START_TIMEOUT = 60
TIMEOUT = 30

# The configured commands of the project fixture. The commands of the wrapper
# "deploy" run its fake executables; "ops" is a group.
CONFIG = """
    commands:
      ops:
        type: group
        description: Operations commands
        commands:
          list_type: list
          servers:
            type: wrapper
            description: Manage the servers
            args:
              wrapper: base_wrapper
              command: servers-tool
      deploy:
        type: wrapper
        description: Deploy the application
        args:
          wrapper: base_wrapper
          command: deploy-tool
        commands:
          list_type: list
          release:
            type: cli
            description: Release the application
            args:
              command: deploy-tool release
          build:
            type: cli
            description: Build the application
            args:
              command: deploy-tool build
              cwd: app
          backup:
            type: bash-script
            description: Back up the database
            args:
              command: ./backup.sh
              script: ./backup.sh --all
          promote:
            type: cli
            description: Promote the release
            args:
              command: deploy-tool promote $environment ${environment}-db '$$5' $options
          check:
            type: cli
            description: Check the deployment
            args:
              command: check-tool --all
          versions:
            type: cli
            description: List the released versions
            args:
              command: versions-tool
              config:
                output: list
          cli_info:
            type: cli
            description: Show the released versions
            args:
              command: versions-tool
          broken:
            type: cli
            description: List what a failing command prints
            args:
              command: check-tool
              config:
                output: list
          commit:
            type: cli
            description: Commit the release notes
            args:
              command: deploy-tool commit
              params:
                message:
                  type: input
                  name: -message
                  message: "Commit message:"
                  output_format: "$name $value"
          publish:
            type: cli
            description: Publish the release
            args:
              command: deploy-tool publish
              params:
                region:
                  type: config
                  name: --region
                  required: true
                  config_path: region
                  output_format: "$name=$value"
          wait:
            type: cli
            description: Wait for a line from the terminal
            args:
              command: wait-tool; read answer
    commands_defaults:
      deploy:
        environment: staging
        options:
          --tag: [blue, green]
    """

# Python commands, with their modules in the user configuration directory.
PYTHON_CONFIG = """
    commands:
      numbers:
        type: function
        args:
          command: contract_numbers.Numbers
      explode:
        type: function
        args:
          command: contract_numbers.explode
      greeter:
        type: lcli
        args:
          command: contract_greeter.Greeter
    """
NUMBERS_MODULE = '''
    class Numbers:
        """Work with numbers."""

        def double(self, number):
            """Double a number."""
            return number * 2


    def explode():
        """Fail unexpectedly."""
        raise RuntimeError("the numbers exploded")
    '''
GREETER_MODULE = '''
    class Greeter:
        """Greet people: lcli builds it with the application object."""

        def __init__(self, app):
            self._app = app

        def hello(self, name="world"):
            """Greet someone."""
            return "Hello " + name
    '''

# The Git tool of the package, as src/lcli/config/samples/commands/git.yml exposes it.
GIT_TOOL = """
    commands:
      git:
        type: lcli
        args:
          command: lcli.tools.git.Git
    """

# A Python command that imports ansible, which the ansible extra installs, when it runs.
PLAYBOOKS_CONFIG = """
    commands:
      playbooks:
        type: function
        description: Run the playbooks
        args:
          command: contract_playbooks.run
    """
PLAYBOOKS_MODULE = '''
    def run():
        """Run the playbooks."""
        import ansible.cli  # noqa: F401
    '''
# A sitecustomize.py that blocks ansible, whether or not it's installed: importing it
# raises ModuleNotFoundError. It creates the file "blocked" next to itself when it runs.
NO_ANSIBLE = """
    import pathlib
    import sys

    sys.modules["ansible"] = None
    pathlib.Path(__file__).with_name("blocked").touch()
    """


@pytest.fixture
def project(workspace: Workspace) -> Workspace:
    """The workspace with CONFIG, the fake executables that it runs and work/app/."""
    workspace.project_config("commands.yml", CONFIG)
    workspace.fake_executable("deploy-tool", stdout="deployed\n")
    workspace.fake_executable("check-tool", stdout="checking\n", exit_code=3)
    workspace.fake_executable("versions-tool", stdout="v1.0\n  v1.1  \n\nv1.2\n")
    workspace.fake_executable("wait-tool", stdout="waiting\n")
    workspace.fake_executable("backup.sh", directory=".")
    (workspace.work / "app").mkdir()
    return workspace


@pytest.fixture
def python_commands(workspace: Workspace) -> Workspace:
    """The workspace with PYTHON_CONFIG and its modules."""
    workspace.user_config("commands.yml", PYTHON_CONFIG)
    workspace.user_config("contract_numbers.py", NUMBERS_MODULE)
    workspace.user_config("contract_greeter.py", GREETER_MODULE)
    return workspace


def runs(workspace: Workspace) -> list[tuple[str, list[str]]]:
    """The name and the arguments of each run of a fake executable."""
    return [(call["name"], call["argv"]) for call in workspace.calls()]


def lists(output: str, name: str, description: str) -> bool:
    """Whether the help ``output`` lists the command ``name`` with ``description``:
    the name, then the description after spaces or on the next line."""
    entry = rf"^\s*{re.escape(name)}\s+{re.escape(description)}$"
    return re.search(entry, output, re.MULTILINE) is not None


def _commit_with_an_answer(
    workspace: Workspace, pty_session: PtySessions, answer: str
) -> list[str]:
    """Run lcli deploy commit on a terminal and answer its prompt with ``answer``;
    return the arguments of the single run of deploy-tool."""
    with pty_session("lcli", "deploy", "commit") as session:
        session.expect("Commit message:", timeout=START_TIMEOUT)
        session.send(answer)
        # The prompt is a dialog today: Enter moves to its OK button, and a second
        # Enter presses it. An inline prompt (C-08) gets the answer from the first.
        session.send("")
        session.expect("deployed", timeout=TIMEOUT)
        assert session.close(timeout=TIMEOUT) == 0
    (call,) = workspace.calls()
    assert call["name"] == "deploy-tool"
    return call["argv"]


@pytest.mark.feature("F-12")
@pytest.mark.parametrize(
    ("command", "directory"),
    [
        pytest.param("release", ".", id="default"),
        pytest.param("build", "app", id="cwd"),
    ],
)
def test_a_cli_command_runs_in_its_cwd(
    project: Workspace, cli: Cli, command: str, directory: str
) -> None:
    result = cli("lcli", "deploy", command)

    assert result.returncode == 0, result.output
    assert [(call["argv"], call["cwd"]) for call in project.calls()] == [
        ([command], os.path.normpath(project.work / directory))
    ]


@pytest.mark.feature("F-12")
def test_a_bash_script_command_runs_its_script(project: Workspace, cli: Cli) -> None:
    result = cli("lcli", "deploy", "backup")

    assert result.returncode == 0, result.output
    # args.script runs, with its arguments, instead of args.command.
    assert runs(project) == [("backup.sh", ["--all"])]


@pytest.mark.feature("F-13")
def test_variables_reach_the_arguments_of_the_executable(
    project: Workspace, cli: Cli
) -> None:
    result = cli("lcli", "deploy", "promote")

    assert result.returncode == 0, result.output
    assert runs(project) == [
        (
            "deploy-tool",
            [
                "promote",
                "staging",
                "staging-db",
                "$5",
                "--tag",
                "blue",
                "--tag",
                "green",
            ],
        )
    ]


@pytest.mark.feature("F-15", "F-27")
def test_a_failing_command_streams_its_output_and_exits_with_its_code(
    project: Workspace, cli: Cli
) -> None:
    result = cli("lcli", "deploy", "check")

    assert (result.returncode, result.stdout) == (3, "checking\n")
    assert runs(project) == [("check-tool", ["--all"])]


# F-15's json mode has no test on purpose: output: json can't be configured, because
# the schema allows only list (enum [list]). The user decided to leave it out after
# PLAN-0004-T04 was blocked (commit 10419de); F-15 needs a plan or ADR correction.
@pytest.mark.feature("F-15")
@pytest.mark.parametrize(
    ("command", "tool", "stdout"),
    [
        pytest.param("versions", "versions-tool", "v1.0\nv1.1\nv1.2\n", id="list"),
        pytest.param("cli_info", "versions-tool", "v1.0\nv1.1\nv1.2\n", id="cli_info"),
        pytest.param("broken", "check-tool", "", id="failing-list"),
    ],
)
def test_a_list_command_prints_its_lines(
    project: Workspace, cli: Cli, command: str, tool: str, stdout: str
) -> None:
    # The lines are stripped, without the empty ones. A command named cli_info always
    # lists; a failing list command lists nothing and exits 0.
    result = cli("lcli", "deploy", command)

    assert (result.returncode, result.stdout) == (0, stdout)
    assert runs(project) == [(tool, [])]


@pytest.mark.feature("F-16")
def test_a_function_command_runs_a_method_with_its_arguments(
    python_commands: Workspace, cli: Cli
) -> None:
    result = cli("lcli", "numbers", "double", "3")

    assert (result.returncode, result.stdout) == (0, "6\n")


@pytest.mark.feature("F-16")
def test_a_method_of_an_lcli_tool_runs(python_commands: Workspace, cli: Cli) -> None:
    result = cli("lcli", "greeter", "hello", "--name", "Ana")

    assert (result.returncode, result.stdout) == (0, "Hello Ana\n")


@pytest.mark.feature("F-18")
def test_version_prints_the_version(cli: Cli) -> None:
    # Changes with C-11: --version prints "flex-cli <version>" whatever the program
    # name.
    result = cli("lcli", "--version")

    assert (result.returncode, result.stdout) == (0, f"Version: {VERSION}\n")


@pytest.mark.feature("F-18")
@pytest.mark.xfail(
    strict=True,
    reason="C-11: --version prints flex-cli <version> whatever the program name",
)
def test_version_prints_flex_cli_and_the_version(cli: Cli) -> None:
    result = cli("lcli", "--version")

    assert (result.returncode, result.stdout) == (0, f"flex-cli {VERSION}\n")


@pytest.mark.feature("F-19")
def test_git_status_runs_git_status(workspace: Workspace, cli: Cli) -> None:
    workspace.project_config("commands.yml", GIT_TOOL)
    workspace.fake_executable("git", stdout="nothing to commit\n")

    result = cli("lcli", "git", "status")

    assert (result.returncode, result.stdout) == (0, "nothing to commit\n")
    assert runs(workspace) == [("git", ["status"])]


@pytest.mark.feature("F-20")
@pytest.mark.parametrize("program", ["lcli", "fcli"])
def test_without_arguments_the_top_level_commands_are_listed(
    project: Workspace, cli: Cli, program: str
) -> None:
    # Changes with C-11: Click renders the help; the names, the nesting and the
    # descriptions stay.
    result = cli(program)

    assert result.returncode == 0, result.output
    assert lists(result.output, "deploy", "Deploy the application")
    assert lists(result.output, "ops", "Operations commands")
    assert lists(result.output, "helper", "Application helper")
    assert "Release the application" not in result.output
    assert project.calls() == []


@pytest.mark.feature("F-21")
@pytest.mark.parametrize(
    ("path", "name", "description"),
    [
        pytest.param("ops", "servers", "Manage the servers", id="group"),
        pytest.param(
            "deploy",
            "release",
            "Release the application (deploy-tool release)",
            id="wrapper",
        ),
    ],
)
def test_the_path_of_a_group_lists_its_commands(
    project: Workspace, cli: Cli, path: str, name: str, description: str
) -> None:
    result = cli("lcli", path)

    assert result.returncode == 0, result.output
    assert lists(result.output, name, description)
    assert project.calls() == []


@pytest.mark.feature("F-22")
def test_a_flag_after_the_command_path_is_recognized(
    project: Workspace, cli: Cli
) -> None:
    # Changes with C-01: the log moves to $XDG_STATE_HOME/flex-cli/log/.
    log = project.home / ".config" / ".lcli" / "log" / "lcli.log"

    result = cli("lcli", "deploy", "release", "-v")

    assert result.returncode == 0, result.output
    assert runs(project) == [("deploy-tool", ["release"])]
    # -v logs at the info level (F-39).
    assert "start" in log.read_text("utf-8")


@pytest.mark.feature("F-22")
def test_the_cwd_option_reads_the_project_configuration_of_the_directory(
    workspace: Workspace, cli: Cli
) -> None:
    workspace.project_file("project/.lcli/commands.yml", CONFIG)
    workspace.fake_executable("deploy-tool")

    result = cli("lcli", "--cwd", workspace.work / "project", "deploy", "release")

    assert result.returncode == 0, result.output
    assert runs(workspace) == [("deploy-tool", ["release"])]


@pytest.mark.feature("F-23")
def test_the_app_code_before_a_path_is_ignored(cli: Cli) -> None:
    aliased = cli("lcli", "lcli", "helper", "commands")

    assert aliased == cli("lcli", "helper", "commands")
    assert (aliased.returncode, aliased.stdout) == (0, "All\n")


@pytest.mark.feature("F-24")
def test_the_words_after_a_dash_are_appended_to_the_command(
    project: Workspace, cli: Cli
) -> None:
    # Changes with C-12: a lone - prints a deprecation warning.
    result = cli("lcli", "deploy", "release", "-", "--force", "now")

    assert result.returncode == 0, result.output
    assert runs(project) == [("deploy-tool", ["release", "--force", "now"])]


@pytest.mark.feature("F-24")
@pytest.mark.xfail(
    strict=True,
    reason="C-12: the arguments after -- are passed literally, as separate arguments",
)
def test_the_arguments_after_dash_dash_arrive_literally(
    project: Workspace, cli: Cli
) -> None:
    arguments = ["a b", "c$d", 'it"s', "*"]

    result = cli("lcli", "deploy", "release", "--", *arguments)

    assert result.returncode == 0, result.output
    assert runs(project) == [("deploy-tool", ["release", *arguments])]


@pytest.mark.feature("F-14", "F-25")
@pytest.mark.parametrize(
    "arguments",
    [
        pytest.param(["--message", "x"], id="value-given"),
        pytest.param([], id="value-missing"),
    ],
)
def test_without_a_terminal_a_command_that_prompts_runs_nothing(
    project: Workspace, cli: Cli, arguments: list[str]
) -> None:
    # Changes with C-08: a value given on the command line isn't prompted for, and a
    # missing value exits 2 when prompting isn't possible.
    result = cli("lcli", "deploy", "commit", *arguments)

    assert result.returncode == 0, result.output
    assert project.calls() == []


@pytest.mark.feature("F-14")
def test_a_missing_required_config_value_stops_the_command(
    project: Workspace, cli: Cli
) -> None:
    # Changes with C-08: a missing required value exits 2 with a message (R-31).
    result = cli("lcli", "deploy", "publish")

    assert result.returncode == 0, result.output
    assert "--region" in result.stdout
    assert "is required" in result.stdout
    assert project.calls() == []


@pytest.mark.feature("F-14", "F-25")
@pytest.mark.xfail(
    strict=True, reason="C-08: a value given on the command line isn't prompted for"
)
def test_a_value_given_on_the_command_line_is_not_prompted_for(
    project: Workspace, cli: Cli
) -> None:
    result = cli("lcli", "deploy", "commit", "--message", "x")

    assert result.returncode == 0, result.output
    assert runs(project) == [("deploy-tool", ["commit", "-message", "x"])]


@pytest.mark.feature("F-14")
@pytest.mark.xfail(
    strict=True,
    reason="C-08: a missing value exits 2 when it's required or can't be prompted for",
)
@pytest.mark.parametrize(
    "command",
    [
        pytest.param("commit", id="input-without-a-terminal"),
        pytest.param("publish", id="required-config"),
    ],
)
def test_a_missing_required_value_exits_2(
    project: Workspace, cli: Cli, command: str
) -> None:
    result = cli("lcli", "deploy", command)

    assert result.returncode == 2, result.output
    assert project.calls() == []


@pytest.mark.feature("F-14")
def test_an_answer_with_spaces_reaches_the_executable_as_several_words(
    project: Workspace, pty_session: PtySessions
) -> None:
    # Changes with C-07: parameter values are inserted shell-quoted.
    argv = _commit_with_an_answer(project, pty_session, "hello world")

    assert argv == ["commit", "-message", "hello", "world"]


@pytest.mark.feature("F-14")
@pytest.mark.xfail(
    strict=True, reason="C-07: parameter values are inserted shell-quoted"
)
def test_an_answer_with_spaces_reaches_the_executable_as_one_argument(
    project: Workspace, pty_session: PtySessions
) -> None:
    argv = _commit_with_an_answer(project, pty_session, "hello world")

    assert argv == ["commit", "-message", "hello world"]


@pytest.mark.feature("F-26")
def test_dash_dash_help_prints_the_help(project: Workspace, cli: Cli) -> None:
    # Changes with C-13: --help replaces -- --help, which keeps working with a
    # deprecation warning.
    result = cli("lcli", "--", "--help")

    assert result.returncode == 0, result.output
    assert lists(result.output, "deploy", "Deploy the application")


@pytest.mark.feature("F-26")
def test_dash_dash_completion_prints_a_bash_completion_script(cli: Cli) -> None:
    # Changes with C-13: flex-cli completion bash replaces -- --completion, which
    # keeps working with a deprecation warning.
    result = cli("lcli", "--", "--completion")

    assert result.returncode == 0, result.output
    assert "# bash completion support for lcli" in result.stdout


@pytest.mark.feature("F-27")
def test_sigint_to_the_process_group_of_a_running_command_exits_130(
    project: Workspace, pty_session: PtySessions
) -> None:
    # deploy wait runs wait-tool, then waits for a line from the terminal.
    with pty_session("lcli", "deploy", "wait") as session:
        session.expect(r"^waiting$", timeout=START_TIMEOUT)
        os.killpg(session.pid, signal.SIGINT)

        assert session.close(timeout=TIMEOUT) == 130
    assert runs(project) == [("wait-tool", [])]


@pytest.mark.feature("F-27")
def test_an_unexpected_error_exits_1_with_a_message(
    python_commands: Workspace, cli: Cli
) -> None:
    result = cli("lcli", "explode")

    assert result.returncode == 1, result.output
    assert "Unexpected error" in result.stderr
    assert "the numbers exploded" in result.stderr


# lcli prints the install hint for a ModuleNotFoundError of ansible that reaches its
# main(). flex-cli's own Ansible integration never lets one through today: lcli.command
# ignores a missing ansible when it imports flex_ansible, and wrappers and Python
# targets are imported with pydoc.locate, which wraps the error. So a wrapper of
# flex_ansible is dropped (exit 2, R-28), and a Python target in flex_ansible fails
# with "Unexpected error" and no hint (exit 1). The hint shows when a command's own
# code imports ansible while it runs, as here.
@pytest.mark.feature("F-27")
def test_a_command_that_needs_the_missing_ansible_extra_exits_1_with_a_hint(
    workspace: Workspace, cli: Cli
) -> None:
    workspace.project_config("commands.yml", PLAYBOOKS_CONFIG)
    workspace.user_config("contract_playbooks.py", PLAYBOOKS_MODULE)
    blocker = workspace.project_file("no-ansible/sitecustomize.py", NO_ANSIBLE).parent

    result = cli("lcli", "playbooks", env={"PYTHONPATH": str(blocker)})

    assert (blocker / "blocked").exists(), "lcli didn't run the sitecustomize.py"
    assert result.returncode == 1, result.output
    assert "flex-cli[ansible]" in result.stderr
