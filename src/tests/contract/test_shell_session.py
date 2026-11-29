"""Contract tests of the shell session and the proxies (ADR-0009, F-40 to F-49, and the
bash versions of F-51).

``flex-cli`` without arguments starts the shell session: an interactive bash with the
project's environment. Each test runs it in the project of the ``project`` fixture, with
stdin from /dev/null, in its own process group and with a timeout (the cli fixture).
The flex .bashrc evaluates FLEX_FIRST_COMMAND early in the start-up, before the reload
hooks, env/.bashrc and the completion scripts. The tests set it to commands that record
what the session sees and exit, or, with at_prompt(), to commands that do so at the
first prompt, once the start-up is complete. A fake docker-compose records what the
container proxies run; the reload hooks run the real lcli.
"""

import json
import os
import shlex
import shutil
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import TypedDict

import pytest

from .harness import Cli, CliResult, CliTimeout, Workspace

pytestmark = [pytest.mark.integration, pytest.mark.shell]

# Seconds that a session may take, and that a session which hangs is given.
SESSION_TIMEOUT = 30
HANG_TIMEOUT = 3

PROXY_META = {
    "my-tool": {"container": "app", "executable": "tool"},
    "my-alias": {"alias": "aliased --from-alias"},
}
# The lines that env/.env and env/.env.template share.
ENV_LINES = f"""\
FLEX_BASH_PROXY=my-tool:my-alias
FLEX_BASH_PROXY_META='{json.dumps(PROXY_META)}'
FLEX_WORK_DIR=/app
LAYER=env
FROM_ENV=env
"""
ENV_FILE = ENV_LINES + "GREETING=hello\n"
ENV_TEMPLATE = ENV_LINES + 'GREETING="hello ${USER_NAME}"\n'
# Arguments that a shell would split, expand or unquote.
TRICKY_ARGUMENTS = ["a b", "it's", '"double"', "$HOME", "`id`;*", "", "line 1\nline 2"]
# What docker-compose prints when the container has no such work directory.
MISSING_WORK_DIR = (
    "OCI runtime exec failed: exec failed: unable to start container process: chdir "
    'to cwd ("/app") set in config.json failed: no such file or directory: unknown\n'
)
COMPLETION_FINDING = (
    "Finding: the flex .bashrc selects the completion scripts with the pattern @(...), "
    "which bash before 4.1 parses only with extglob: bash 3.2 reports a syntax error "
    "and loads none of them"
)
ENVSUBST = shutil.which("envsubst")

# Appends a JSON line to the file named by argv[1]: the process id and the process
# group of the shell that runs it, and the exported variables.
RECORDER = (
    "import json, os, sys; "
    "record = dict(pid=os.getppid(), pgid=os.getpgrp(), env=dict(os.environ)); "
    "print(json.dumps(record), file=open(sys.argv[1], 'a', encoding='utf-8'))"
)
# The files below the workspace root where ~/.bashrc records every interactive shell
# that starts (Shell.starts()), and where Shell.record() records (Shell.seen()).
STARTS = "starts.jsonl"
SEEN = "seen.jsonl"


class Record(TypedDict):
    """What a recorder saw: its shell's process id and process group, and the
    exported variables."""

    pid: int
    pgid: int
    env: dict[str, str]


def _bash_executables() -> list[str]:
    """/bin/bash, which is bash 3.2 on macOS, and the bash found on PATH, once each."""
    executables = ["/bin/bash"] if Path("/bin/bash").is_file() else []
    found = shutil.which("bash")
    if found is not None and Path(found).resolve() not in {
        Path(executable).resolve() for executable in executables
    }:
        executables.append(found)
    if not executables:
        raise RuntimeError("bash is required to run the shell session tests")
    return executables


BASH_EXECUTABLES = _bash_executables()


def bash_version(bash: str) -> tuple[int, int]:
    """The major and minor version of a bash executable."""
    output = subprocess.run(  # noqa: S603 -- Runs one of BASH_EXECUTABLES.
        [bash, "-c", 'echo "${BASH_VERSINFO[0]} ${BASH_VERSINFO[1]}"'],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=10,
        check=True,
    ).stdout
    major, minor = output.split()
    return int(major), int(minor)


def recorder(path: Path) -> str:
    """A shell command that appends a Record to ``path``, as a JSON line."""
    return shlex.join([sys.executable, "-I", "-S", "-c", RECORDER, str(path)])


def read_records(path: Path) -> list[Record]:
    """The Records in ``path``, oldest first; none when it doesn't exist."""
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text("utf-8").splitlines()]


def at_prompt(*commands: str) -> str:
    """A FLEX_FIRST_COMMAND that runs ``commands`` at the first prompt, then exits 0.

    The session runs PROMPT_COMMAND before it shows its first prompt, once the
    start-up (the reload hooks, env/.bashrc and the completion scripts) is complete.
    """
    return "PROMPT_COMMAND=" + shlex.quote("; ".join([*commands, "exit 0"]))


def local_path(project: Workspace) -> list[str]:
    """flex-cli's own PATH entries, in order: .flex-cli/cache/bin, bin and bin/stack
    in the project directory."""
    work = project.work.resolve()
    return [
        str(work / ".flex-cli" / "cache" / "bin"),
        str(work / "bin"),
        str(work / "bin" / "stack"),
    ]


def runs(project: Workspace) -> list[tuple[str, list[str], str]]:
    """The name, arguments and working directory of each run of a fake."""
    return [(call["name"], call["argv"], call["cwd"]) for call in project.calls()]


class Shell:
    """Runs flex-cli's shell session in the project, with one bash."""

    def __init__(self, project: Workspace, cli: Cli, bash: str) -> None:
        self.project = project
        self.bash = bash
        self._cli = cli
        # The session, and the proxy scripts that it runs, use the first bash on PATH.
        directory = project.root / "bash" / bash.strip("/").replace("/", "-")
        directory.mkdir(parents=True, exist_ok=True)
        if not (directory / "bash").is_symlink():
            (directory / "bash").symlink_to(bash)
        self.path = [str(directory), *project.env()["PATH"].split(os.pathsep)]

    def env(
        self, changes: Mapping[str, str | None] | None = None
    ) -> dict[str, str | None]:
        """The variables for a program run in the project, updated by ``changes``.

        PATH starts with the bash; SHELL, which a login shell sets, is the shell that
        flex-cli runs the session's command line with.
        """
        path = os.pathsep.join(self.path)
        return {"SHELL": self.bash, "PATH": path, **(changes or {})}

    def run(
        self,
        first_command: str,
        *,
        env: Mapping[str, str | None] | None = None,
        timeout: float = SESSION_TIMEOUT,
    ) -> CliResult:
        """Run flex-cli, which starts the session that runs ``first_command``.

        ``env`` updates env(), as for the cli fixture.
        """
        variables = self.env({"FLEX_FIRST_COMMAND": first_command, **(env or {})})
        return self._cli("flex-cli", env=variables, timeout=timeout)

    def record(self) -> str:
        """A shell command that records what the session sees: see seen()."""
        return recorder(self.project.root / SEEN)

    def seen(self) -> list[Record]:
        """What record() recorded, oldest first."""
        return read_records(self.project.root / SEEN)

    def starts(self) -> list[Record]:
        """The interactive shells that started, which ~/.bashrc recorded."""
        return read_records(self.project.root / STARTS)


@pytest.fixture
def project(workspace: Workspace) -> Workspace:
    """The workspace with a flex-cli project in work/ and the fakes on PATH.

    ./.env enables the session (FLEX_CLI=1); env/ holds the env files, a template of
    env/.env and env/.bashrc; bin/ and bin/stack/ exist. The proxy my-tool runs the
    executable tool in the container app, and my-alias runs the fake aliased. The real
    lcli is on PATH. ~/.bashrc exports FROM_HOME_BASHRC and records every interactive
    shell that starts.
    """
    workspace.project_file(".env", "FLEX_CLI=1\nROOT_ONLY=root\n")
    workspace.project_file("env/.env", ENV_FILE)
    workspace.project_file("env/.env.template", ENV_TEMPLATE)
    workspace.project_file(
        "env/local/.env", "LAYER=local\nFROM_LOCAL=local\nUSER_NAME=alice\n"
    )
    workspace.project_file("env/local/extra.env", "LAYER=extra\nFROM_EXTRA=extra\n")
    workspace.project_file("env/.bashrc", "export FROM_ENV_BASHRC=yes\n")
    (workspace.work / "bin" / "stack").mkdir(parents=True)
    (workspace.home / ".bashrc").write_text(
        f"export FROM_HOME_BASHRC=yes\n{recorder(workspace.root / STARTS)}\n",
        encoding="utf-8",
    )
    workspace.fake_executable("docker-compose", stdout="from the container\n")
    workspace.fake_executable("aliased")
    return workspace


@pytest.fixture
def shell(project: Workspace, cli: Cli) -> Shell:
    """The session with the first of BASH_EXECUTABLES (/bin/bash)."""
    return Shell(project, cli, BASH_EXECUTABLES[0])


@pytest.fixture(params=BASH_EXECUTABLES)
def proxy_shell(request: pytest.FixtureRequest, project: Workspace, cli: Cli) -> Shell:
    """For the tests of the proxy scripts: the session with each of BASH_EXECUTABLES
    in turn, as src/tests/unit/test_shell_scripts.py runs them."""
    return Shell(project, cli, request.param)


# F-40: the env files decide between the flex session and a plain bash.


@pytest.mark.feature("F-40")
@pytest.mark.parametrize("env_file", [".env", "env/.env"])
def test_flex_cli_in_either_env_file_starts_the_flex_session(
    project: Workspace, shell: Shell, env_file: str
) -> None:
    files = {".env": "ROOT_ONLY=root\n", "env/.env": ENV_FILE}
    files[env_file] += "FLEX_CLI=1\n"
    for path, text in files.items():
        project.project_file(path, text)

    result = shell.run(f"{shell.record()}; exit 0")

    assert result.returncode == 0, result.output
    assert len(shell.seen()) == 1
    assert (project.work / ".flex-cli" / "cache" / "bin").is_dir()


@pytest.mark.feature("F-40")
def test_without_flex_cli_flex_cli_starts_a_plain_bash(
    project: Workspace, shell: Shell
) -> None:
    project.project_file(".env", "ROOT_ONLY=root\n")

    result = shell.run(f"{shell.record()}; exit 0")

    assert result.returncode == 0, result.output
    assert shell.seen() == []
    assert not (project.work / ".flex-cli" / "cache" / "bin").exists()
    # An interactive bash started: it sourced ~/.bashrc. It has the variables of ./.env
    # and ./env/.env, and nothing of the flex session.
    [start] = shell.starts()
    assert (start["env"]["ROOT_ONLY"], start["env"]["GREETING"]) == ("root", "hello")
    absent = {"FLEX_CLI", "FROM_LOCAL", "FLEX_SHELL_PROXY_LOCAL_PATH"}
    assert not absent & set(start["env"])


def test_with_flex_shell_env_name_set_the_env_files_do_not_enable_the_session(
    project: Workspace, shell: Shell
) -> None:
    # Gap: ADR-0009 doesn't say that when FLEX_SHELL_ENV_NAME is set in the
    # environment, flex-cli doesn't look for FLEX_CLI in ./.env and ./env/.env, so it
    # starts a plain bash unless FLEX_CLI is set in the environment too.
    result = shell.run(f"{shell.record()}; exit 0", env={"FLEX_SHELL_ENV_NAME": "dev"})

    assert result.returncode == 0, result.output
    assert shell.seen() == []
    assert len(shell.starts()) == 1
    assert not (project.work / ".flex-cli" / "cache" / "bin").exists()


# F-41 and F-42: the session's environment.


@pytest.mark.feature("F-41")
def test_the_session_exports_the_env_files_the_later_ones_winning(
    shell: Shell,
) -> None:
    result = shell.run(
        f"{shell.record()}; exit 0",
        env={"LAYER": "process", "FROM_PROCESS": "process"},
    )

    assert result.returncode == 0, result.output
    [seen] = shell.seen()
    names = ["LAYER", "FROM_ENV", "FROM_LOCAL", "FROM_EXTRA", "FROM_PROCESS"]
    assert {name: seen["env"].get(name) for name in [*names, "ROOT_ONLY"]} == {
        # env/.env, env/local/.env, then env/local/*.env: each file overrides the
        # files before it and the environment that flex-cli started with.
        "LAYER": "extra",
        "FROM_ENV": "env",
        "FROM_LOCAL": "local",
        "FROM_EXTRA": "extra",
        "FROM_PROCESS": "process",
        # ./.env only enables the session and names its environment.
        "ROOT_ONLY": None,
    }


@pytest.mark.feature("F-41")
@pytest.mark.parametrize("where", ["environment", ".env"])
def test_flex_shell_env_name_selects_the_env_directory(
    project: Workspace, shell: Shell, where: str
) -> None:
    project.project_file("env/dev/.env", "LAYER=dev\nFROM_DEV=dev\n")
    env: dict[str, str | None] = {}
    if where == ".env":
        project.project_file(".env", "FLEX_CLI=1\nFLEX_SHELL_ENV_NAME=dev\n")
    else:
        # With the name in the environment, FLEX_CLI must be there too (see the Gap
        # test above).
        env.update(FLEX_SHELL_ENV_NAME="dev", FLEX_CLI="1")

    result = shell.run(f"{shell.record()}; exit 0", env=env)

    assert result.returncode == 0, result.output
    [seen] = shell.seen()
    names = ["LAYER", "FROM_DEV", "FROM_LOCAL", "FLEX_SHELL_PROXY_ENV_NAME"]
    assert {name: seen["env"].get(name) for name in names} == {
        "LAYER": "dev",
        "FROM_DEV": "dev",
        "FROM_LOCAL": None,
        "FLEX_SHELL_PROXY_ENV_NAME": "dev",
    }


@pytest.mark.feature("F-42")
def test_path_starts_with_the_project_directories(
    project: Workspace, shell: Shell
) -> None:
    result = shell.run(f"{shell.record()}; exit 0")

    assert result.returncode == 0, result.output
    [seen] = shell.seen()
    entries = seen["env"]["PATH"].split(os.pathsep)
    local = local_path(project)
    assert entries[: len(local)] == local
    # The rest of PATH follows in order (today the start-up adds the local entries
    # twice).
    assert list(dict.fromkeys(entries)) == [*local, *shell.path]
    assert seen["env"]["FLEX_SHELL_PROXY_LOCAL_PATH"] == os.pathsep.join(local)
    assert seen["env"]["FLEX_SHELL_PROXY_ENV_NAME"] == "local"


# F-43 to F-45: the proxy scripts, run with each bash, which covers the bash versions
# of F-51.


@pytest.mark.feature("F-43", "F-51")
def test_a_container_proxy_runs_docker_compose_exec_in_the_work_dir(
    project: Workspace, proxy_shell: Shell
) -> None:
    work = project.work.resolve()
    (work / "src").mkdir()

    result = proxy_shell.run(
        f"{shlex.join(['my-tool', *TRICKY_ARGUMENTS])}; "
        "cd src && FLEX_WORK_DIR=CWD my-tool test; exit 0"
    )

    assert result.returncode == 0, result.output
    assert "from the container" in result.stdout
    exec_tool = ["exec", "--workdir", "/app", "app", "tool", *TRICKY_ARGUMENTS]
    # CWD in FLEX_WORK_DIR means the current directory.
    exec_in_src = ["exec", "--workdir", str(work / "src"), "app", "tool", "test"]
    assert runs(project) == [
        ("docker-compose", exec_tool, str(work)),
        ("docker-compose", exec_in_src, str(work / "src")),
    ]


@pytest.mark.feature("F-43", "F-51")
def test_a_container_proxy_retries_without_the_work_dir_when_it_is_missing(
    project: Workspace, proxy_shell: Shell
) -> None:
    project.fake_executable("docker-compose", stderr=MISSING_WORK_DIR, exit_code=126)

    result = proxy_shell.run("my-tool test; exit 0")

    assert result.returncode == 0, result.output
    assert [call["argv"] for call in project.calls()] == [
        ["exec", "--workdir", "/app", "app", "tool", "test"],
        ["exec", "app", "tool", "test"],
    ]


@pytest.mark.feature("F-43", "F-51")
@pytest.mark.xfail(
    strict=True,
    reason="C-19: the container proxy exits with the status of the proxied command "
    "and shows its stderr",
)
def test_a_failing_proxied_command_fails_the_proxy_and_shows_its_stderr(
    project: Workspace, proxy_shell: Shell
) -> None:
    project.fake_executable("docker-compose", stderr="boom\n", exit_code=3)
    status, stderr = project.root / "status", project.root / "stderr"

    proxy_shell.run(
        f"my-tool test 2> {shlex.quote(str(stderr))}; "
        f"echo $? > {shlex.quote(str(status))}; exit 0"
    )

    assert status.read_text("utf-8") == "3\n"
    assert "boom" in stderr.read_text("utf-8")


@pytest.mark.feature("F-44", "F-51")
def test_an_alias_proxy_passes_its_arguments_literally(
    project: Workspace, proxy_shell: Shell
) -> None:
    result = proxy_shell.run(f"{shlex.join(['my-alias', *TRICKY_ARGUMENTS])}; exit 0")

    assert result.returncode == 0, result.output
    assert runs(project) == [
        ("aliased", ["--from-alias", *TRICKY_ARGUMENTS], str(project.work.resolve()))
    ]


@pytest.mark.feature("F-45", "F-51")
def test_proxies_work_outside_the_session_with_its_snapshots(
    project: Workspace, proxy_shell: Shell, cli: Cli
) -> None:
    assert proxy_shell.run("exit 0").returncode == 0
    # After the session, the env files change: the proxies keep the session's values.
    project.project_file("env/.env", ENV_FILE.replace("/app", "/changed"))
    cache = project.work / ".flex-cli" / "cache" / "bin"

    tool = cli(cache / "my-tool", *TRICKY_ARGUMENTS, env=proxy_shell.env())
    alias = cli(cache / "my-alias", *TRICKY_ARGUMENTS, env=proxy_shell.env())

    assert (tool.returncode, alias.returncode) == (0, 0), tool.output + alias.output
    work = str(project.work.resolve())
    exec_tool = ["exec", "--workdir", "/app", "app", "tool", *TRICKY_ARGUMENTS]
    assert runs(project) == [
        ("docker-compose", exec_tool, work),
        ("aliased", ["--from-alias", *TRICKY_ARGUMENTS], work),
    ]


# F-46 to F-49: the start-up, the reload and the shell proxy.


@pytest.mark.feature("F-46", "F-48")
def test_the_start_up_sources_the_bashrc_files_and_runs_the_reload_hooks(
    project: Workspace, shell: Shell
) -> None:
    stale = project.user_config("cache/stale-entry", "stale\n")

    result = shell.run(at_prompt(shell.record()))

    assert result.returncode == 0, result.output
    [seen] = shell.seen()
    names = ["FLEX_CLI", "FROM_HOME_BASHRC", "FROM_ENV_BASHRC"]
    assert {name: seen["env"].get(name) for name in names} == {
        "FLEX_CLI": "true",
        "FROM_HOME_BASHRC": "yes",
        "FROM_ENV_BASHRC": "yes",
    }
    # Changes with C-20: the hooks will run flex-cli cache clear and flex-cli
    # completion bash. Today they clear lcli's cache and write lcli's completion.
    assert not stale.exists()
    completion = project.work / ".flex-cli" / "cache" / "bin" / "bash_completion.d"
    lcli_completion = completion / "lcli-bash-completion.sh"
    assert "# bash completion support for lcli" in lcli_completion.read_text("utf-8")


@pytest.mark.feature("F-46")
@pytest.mark.parametrize("bash", BASH_EXECUTABLES)
def test_the_session_loads_the_scripts_of_the_completion_directory(
    project: Workspace, cli: Cli, bash: str, request: pytest.FixtureRequest
) -> None:
    if bash_version(bash) < (4, 1):
        request.applymarker(pytest.mark.xfail(strict=True, reason=COMPLETION_FINDING))
    # The start-up rebuilds the default directory, .flex-cli/cache/bin/
    # bash_completion.d; FLEX_BASH_COMPLETION_COMPAT_DIR names another one.
    project.project_file(
        "completion/tools.sh",
        """
        _project_tools() { :; }
        complete -F _project_tools tools
        """,
    )
    function_type = project.root / "type"

    result = Shell(project, cli, bash).run(
        at_prompt(f"type -t _project_tools > {shlex.quote(str(function_type))}"),
        env={"FLEX_BASH_COMPLETION_COMPAT_DIR": str(project.work / "completion")},
    )

    assert result.returncode == 0, result.output
    assert function_type.read_text("utf-8") == "function\n"


@pytest.mark.feature("F-46", "F-47")
def test_exit_115_starts_a_second_session(shell: Shell) -> None:
    result = shell.run(f"{shell.record()}; exit 115")

    assert result.returncode == 0, result.output
    assert "force reload" in result.stdout
    assert len(shell.starts()) == 2
    # The second session doesn't run FLEX_FIRST_COMMAND again.
    assert len(shell.seen()) == 1


@pytest.mark.feature("F-47")
@pytest.mark.skipif(ENVSUBST is None, reason="envsubst isn't installed")
def test_flex_reload_renders_the_env_template_and_reloads(
    project: Workspace, shell: Shell
) -> None:
    assert ENVSUBST is not None
    tools = project.root / "tools"
    tools.mkdir()
    (tools / "envsubst").symlink_to(ENVSUBST)
    shell.path.append(str(tools))

    result = shell.run("flex_reload")

    assert result.returncode == 0, result.output
    assert "force reload" in result.stdout
    rendered = ENV_LINES + 'GREETING="hello alice"\n'
    assert (project.work / "env" / ".env").read_text("utf-8") == rendered
    assert [start["env"]["GREETING"] for start in shell.starts()] == [
        "hello",
        "hello alice",
    ]


@pytest.mark.feature("F-47")
def test_flex_cli_exits_0_whatever_the_session_exits_with(shell: Shell) -> None:
    # Changes with C-14: flex-cli will exit with the session's exit status.
    assert shell.run("exit 4").returncode == 0


@pytest.mark.feature("F-47")
@pytest.mark.xfail(strict=True, reason="C-14: flex-cli exits with the session's status")
def test_flex_cli_exits_with_the_exit_status_of_the_session(shell: Shell) -> None:
    assert shell.run("exit 4").returncode == 4


@pytest.mark.feature("F-49")
def test_the_shell_proxy_removes_the_flex_cli_path_entries(
    project: Workspace, shell: Shell
) -> None:
    result = shell.run(at_prompt(shell.record(), "my-tool test"))

    assert result.returncode == 0, result.output
    cache_bin = local_path(project)[0]
    [seen] = shell.seen()
    [call] = project.calls()
    assert cache_bin in seen["env"]["PATH"].split(os.pathsep)
    assert cache_bin not in call["env"]["PATH"].split(os.pathsep)


# The safety of the tests themselves.


def test_a_session_that_hangs_is_killed_with_its_process_group(shell: Shell) -> None:
    with pytest.raises(CliTimeout) as caught:
        shell.run("sleep 600", timeout=HANG_TIMEOUT)

    with pytest.raises(ProcessLookupError):
        os.killpg(caught.value.pgid, 0)
    # ~/.bashrc recorded the session's interactive bash: it ran in that process group,
    # so it's gone too.
    starts = shell.starts()
    assert len(starts) == 1, f"The session didn't start within {HANG_TIMEOUT} s."
    assert starts[0]["pgid"] == caught.value.pgid
    with pytest.raises(ProcessLookupError):
        os.kill(starts[0]["pid"], 0)
