"""Contract tests of the flex-cli application: options, handlers, exit codes and logs.

No test starts the shell session: every flex-cli run passes --version, --help, or
-handler with a handler path, and runs of the proxy handler pass -cex.
"""

import re
from importlib import metadata

import pytest

from .harness import Cli, PtySessions, Workspace

pytestmark = pytest.mark.integration

# The version of the installed distribution, which flex-cli --version prints.
VERSION = metadata.version("flex-cli")
# A command that prints "ready" once it runs, then waits to be interrupted.
SLEEPER = "#!/bin/sh\necho ready\nexec sleep 60\n"


def _interrupt_a_proxied_command(workspace: Workspace, pty_session: PtySessions) -> int:
    """Press Ctrl-C while flex-cli proxies a command; return flex-cli's exit code."""
    sleeper = workspace.project_file("sleeper", SLEEPER, mode=0o755)
    with pty_session(
        "flex-cli", "-handler", "flex/bash/proxy", "-cex", sleeper
    ) as session:
        session.expect("^ready$")
        session.send("\x03", end="")
        return session.close()


@pytest.mark.feature("F-35")
def test_version_prints_the_name_and_the_version(cli: Cli) -> None:
    result = cli("flex-cli", "--version")

    assert (result.returncode, result.stdout) == (0, f"flex-cli {VERSION}\n")


@pytest.mark.feature("F-35")
def test_help_lists_the_options(cli: Cli) -> None:
    # Changes with C-18: flex-cli shell and flex-cli proxy replace -handler, -cwd and
    # -cex, which become legacy options.
    result = cli("flex-cli", "--help")

    assert result.returncode == 0, result.output
    for option in ("-handler", "-cwd", "-cex", "--version"):
        assert re.search(rf"(?<![\w-]){option}\b", result.stdout), option


@pytest.mark.feature("F-35", "F-36")
def test_the_proxy_runs_the_executable_with_the_arguments_in_the_directory(
    workspace: Workspace, cli: Cli
) -> None:
    tool = workspace.fake_executable("tool")
    project = workspace.work / "project"
    project.mkdir()

    result = cli(
        "flex-cli",
        "-handler",
        "flex/bash/proxy",
        "-cwd",
        project,
        "-cex",
        tool,
        "a",
        "b c",
    )

    calls = [(call["name"], call["argv"], call["cwd"]) for call in workspace.calls()]
    assert result.returncode == 0, result.output
    assert calls == [("tool", ["a", "b c"], str(project))]


@pytest.mark.feature("F-36")
def test_the_proxy_exits_with_the_exit_code_of_the_executable(
    workspace: Workspace, cli: Cli
) -> None:
    tool = workspace.fake_executable(
        "tool", stdout="out\n", stderr="err\n", exit_code=7
    )

    result = cli("flex-cli", "-handler", "flex/bash/proxy", "-cex", tool)

    assert (result.returncode, result.stdout) == (7, "out\n")
    assert "err\n" in result.stderr


@pytest.mark.feature("F-36")
def test_a_handler_path_without_a_handler_exits_254(cli: Cli) -> None:
    # Changes with C-14 and C-18 if the legacy -handler option reports such a path as a
    # usage error, which exits 2.
    result = cli("flex-cli", "-handler", "flex/bash")

    assert (result.returncode, result.stdout) == (
        254,
        "Unable to find the requested handler\n",
    )


@pytest.mark.feature("F-36")
def test_an_interrupted_proxy_exits_0(
    workspace: Workspace, pty_session: PtySessions
) -> None:
    # Changes with C-14: an interrupted proxy exits 130 (R-35).
    assert _interrupt_a_proxied_command(workspace, pty_session) == 0


@pytest.mark.feature("F-36")
@pytest.mark.xfail(strict=True, reason="C-14: an interrupted proxy exits 130")
def test_an_interrupted_proxy_exits_130(
    workspace: Workspace, pty_session: PtySessions
) -> None:
    assert _interrupt_a_proxied_command(workspace, pty_session) == 130


@pytest.mark.feature("F-36", "F-39")
def test_flex_cli_logs_its_runs_and_errors_below_the_home_directory(
    workspace: Workspace, cli: Cli
) -> None:
    # Changes with C-01: the logs move to $XDG_STATE_HOME/flex-cli/log/.
    logs = workspace.home / ".flex-cli" / "log"

    cli("flex-cli", "-handler", "flex/bash")

    assert {"application.log", "debug.log", "profiler.log"} <= {
        path.name for path in logs.iterdir()
    }
    application_log = (logs / "application.log").read_text("utf-8")
    assert "Unable to find the requested handler" in application_log


@pytest.mark.feature("F-39")
@pytest.mark.parametrize(
    ("flags", "logged"),
    [(["-v"], True), (["-d"], True), ([], False)],
    ids=["verbose", "debug", "default"],
)
def test_lcli_logs_its_start_at_the_level_that_its_flags_set(
    workspace: Workspace, cli: Cli, flags: list[str], logged: bool
) -> None:
    # Changes with C-01: the log moves to $XDG_STATE_HOME/flex-cli/log/.
    log = workspace.home / ".config" / ".lcli" / "log" / "lcli.log"

    result = cli("lcli", *flags, "helper", "commands")

    assert result.returncode == 0, result.output
    assert ("start" in log.read_text("utf-8")) is logged


# Every container proxy runs flex-cli -handler flex/bash/proxy ... "$@"
# (src/flex_framework/shell/bash_proxy_symlink), so the arguments of the proxied
# command go through flex-cli's own option parser. It takes --version, -h and
# unambiguous abbreviations of its options from anywhere on the command line, and an
# abbreviation of two options, such as -c for -cwd and -cex, is a usage error, so the
# command never receives them. F-43 says that the arguments are passed literally.
@pytest.mark.feature("F-35", "F-43")
@pytest.mark.xfail(
    strict=True,
    reason="Finding: flex-cli consumes option-like proxy arguments, contradicting F-43",
)
@pytest.mark.parametrize(
    "arguments",
    [
        pytest.param(["index.php", "--version"], id="version"),
        pytest.param(["index.php", "--ver"], id="abbreviation"),
        pytest.param(["index.php", "-h"], id="help"),
        pytest.param(["-c", "user.name=me", "commit"], id="ambiguous-abbreviation"),
        pytest.param(["--version", "-h", "-c", "x"], id="several"),
    ],
)
def test_the_proxy_passes_option_like_arguments_to_the_executable(
    workspace: Workspace, cli: Cli, arguments: list[str]
) -> None:
    tool = workspace.fake_executable("tool")
    project = workspace.work / "project"
    project.mkdir()

    result = cli(
        "flex-cli",
        "-handler",
        "flex/bash/proxy",
        "-cwd",
        project,
        "-cex",
        tool,
        *arguments,
    )

    calls = [(call["name"], call["argv"], call["cwd"]) for call in workspace.calls()]
    assert result.returncode == 0, result.output
    assert calls == [("tool", arguments, str(project))]
