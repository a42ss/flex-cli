"""Interactive mode on a pseudo-terminal: lcli -i, as a user runs it.

The golden cases of test_interactive.py carry most of the coverage of interactive
mode. These few sessions check the real program: the configured commands run their
executables, a failure doesn't end the session, and the exit code. Each test waits
for explicit output instead of sleeping, with generous timeouts, and closes its
session. The pty_session fixture skips them where pseudo-terminals aren't available.
"""

import pytest

from .harness import PtySessions, Workspace

pytestmark = pytest.mark.integration

# A wrapper whose commands run fake executables in work/: ./check fails with exit
# code 3, and ./state prints the state that the prompt shows.
CONFIG = """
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
              rollback:
                type: cli
                description: Roll back the last release
                args:
                  command: ./deploy rollback
              check:
                type: cli
                description: Check the deployment
                args:
                  command: ./check
              cli_info:
                type: cli
                description: Show the deployment state
                args:
                  command: ./state
    """
# Seconds to wait for lcli to start, and for the other output, on a loaded machine.
START_TIMEOUT = 60
TIMEOUT = 30
# The prompt in the deploy context, with the output of ./state.
DEPLOY_PROMPT = r"^lcli deploy \(staging\)\n> "


@pytest.fixture
def project(workspace: Workspace) -> Workspace:
    """The workspace with CONFIG and its fake executables."""
    workspace.project_config("commands.yml", CONFIG)
    workspace.fake_executable("deploy", directory=".")
    workspace.fake_executable("check", directory=".", exit_code=3)
    workspace.fake_executable("state", stdout="staging\n", directory=".")
    return workspace


def runs(workspace: Workspace, name: str) -> list[list[str]]:
    """The arguments of each run of the fake executable ``name``."""
    return [call["argv"] for call in workspace.calls() if call["name"] == name]


@pytest.mark.feature("F-28", "F-29", "F-30", "F-31")
def test_a_command_of_the_chosen_context_runs_its_executable(
    project: Workspace, pty_session: PtySessions
) -> None:
    with pty_session("lcli", "-i") as session:
        session.expect(r"^lcli\n> ", timeout=START_TIMEOUT)
        session.send("/ deploy")
        session.expect(DEPLOY_PROMPT, timeout=TIMEOUT)
        session.send("rollback")
        session.expect(r"^Command: deploy rollback\n", timeout=TIMEOUT)
        session.expect(DEPLOY_PROMPT, timeout=TIMEOUT)
        session.send("q")
        session.expect(r"^Bye$", timeout=TIMEOUT)

        assert session.close(timeout=TIMEOUT) == 0
    assert runs(project, "deploy") == [["rollback"]]


@pytest.mark.feature("F-32", "F-34")
def test_a_failing_command_prints_its_exit_code_and_the_next_command_runs(
    project: Workspace, pty_session: PtySessions
) -> None:
    with pty_session("lcli", "-i", "deploy") as session:
        session.expect(DEPLOY_PROMPT, timeout=START_TIMEOUT)
        session.send("check")
        session.expect(
            r"^Command: deploy check\nWith errors \(exit code 3\)\n", timeout=TIMEOUT
        )
        session.expect(DEPLOY_PROMPT, timeout=TIMEOUT)
        session.send("rollback")
        session.expect(r"^Command: deploy rollback\n", timeout=TIMEOUT)
        session.expect(DEPLOY_PROMPT, timeout=TIMEOUT)
        session.send("q")
        session.expect(r"^Bye$", timeout=TIMEOUT)

        assert session.close(timeout=TIMEOUT) == 0
    # The failing command ran once: it doesn't run again through the shell.
    assert runs(project, "check") == [[]]
    assert runs(project, "deploy") == [["rollback"]]


@pytest.mark.feature("F-28", "F-30")
def test_lcli_i_with_a_path_starts_in_that_context(
    project: Workspace, pty_session: PtySessions
) -> None:
    with pty_session("lcli", "-i", "deploy") as session:
        session.expect(r"^\( L \| C \| L \| I \)$", timeout=START_TIMEOUT)
        session.expect(r"^Welcome to Local CLI interactive mode\.$", timeout=TIMEOUT)
        session.expect(DEPLOY_PROMPT, timeout=TIMEOUT)
        session.send("rollback")
        session.expect(r"^Command: deploy rollback\n", timeout=TIMEOUT)
        session.expect(DEPLOY_PROMPT, timeout=TIMEOUT)
        # Ctrl-D on an empty line; readline may echo it as ^D.
        session.send("\x04", end="")
        session.expect(r"Bye$", timeout=TIMEOUT)

        assert session.close(timeout=TIMEOUT) == 0
    assert runs(project, "deploy") == [["rollback"]]
