import json
import os
import subprocess
import textwrap
from collections.abc import Callable
from pathlib import Path

import pytest
from dotenv import dotenv_values

from flex_framework.environment.manager import Environment
from flex_framework.shell.bash import BashEmulator, BashEmulatorFlexAware

# Variables that bash sets itself; they can differ between the two shells that
# read_environment_variables() compares.
BASH_VARIABLES = {"SHLVL", "_", "PWD", "OLDPWD"}
RELOAD_MESSAGE = "Flex console have been triggered to force reload. (exit code 115)\n"


@pytest.fixture
def emulator(
    isolated_home: Path,
    argv: Callable[..., list[str]],
    monkeypatch: pytest.MonkeyPatch,
) -> Callable[[], BashEmulatorFlexAware]:
    """Return a factory for emulators that work in the isolated cwd."""
    argv("flex-cli")
    for name in [name for name in os.environ if name.startswith("FLEX_")]:
        monkeypatch.delenv(name)
    # The class computes this directory from the cwd at import time.
    monkeypatch.setattr(
        BashEmulatorFlexAware.Const,
        "FLEX_BASH_PROXY_DIR",
        str(Path.cwd() / ".flex-cli" / "cache" / "bin"),
    )
    return lambda: BashEmulatorFlexAware(Environment())


def _write(path: str, content: str) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(content, encoding="utf-8")


def _stub_execute(monkeypatch: pytest.MonkeyPatch, exit_codes: list[int]) -> list[str]:
    commands: list[str] = []
    codes = iter(exit_codes)

    def execute(
        shell: BashEmulatorFlexAware,
        command: str,
        cwd: str | None = None,
        append_arguments: bool = True,
    ) -> int:
        commands.append(command)
        return next(codes)

    monkeypatch.setattr(BashEmulatorFlexAware, "execute", execute)
    return commands


# read_environment_variables


@pytest.mark.shell
def test_read_environment_variables_returns_new_and_changed_variables(
    emulator: Callable[[], BashEmulatorFlexAware], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SAME", "unchanged")
    monkeypatch.setenv("CHANGED", "old")
    _write(
        "vars.env",
        textwrap.dedent("""\
            PLAIN=value
            SPACED="two words"
            SINGLE='literal $HOME'
            EXPANDED=${PLAIN}-suffix
            export EXPORTED=yes
            SAME=unchanged
            CHANGED=new
            """),
    )

    values = emulator().read_environment_variables("vars.env")

    file_values = {k: v for k, v in values.items() if k not in BASH_VARIABLES}
    assert file_values == {
        "PLAIN": "value",
        "SPACED": "two words",
        "SINGLE": "literal $HOME",
        "EXPANDED": "value-suffix",
        "EXPORTED": "yes",
        "CHANGED": "new",
    }
    # Finding: variables that bash sets itself (such as SHLVL) can leak through.
    assert set(values) - set(file_values) <= BASH_VARIABLES


@pytest.mark.unit
def test_read_environment_variables_ignores_a_missing_file(
    emulator: Callable[[], BashEmulatorFlexAware],
) -> None:
    assert emulator().read_environment_variables("missing.env") == {}


# get_env_files and get_env_name


@pytest.mark.unit
@pytest.mark.parametrize(
    ("env_name", "expected"),
    [
        ("staging", ["env/.env", "env/staging/.env", "env/staging/extra.env"]),
        ("production", ["env/.env"]),
    ],
)
def test_get_env_files_lists_the_files_of_the_named_environment(
    emulator: Callable[[], BashEmulatorFlexAware], env_name: str, expected: list[str]
) -> None:
    shell = emulator()
    for path in [
        "env/.env",
        "env/staging/.env",
        "env/staging/extra.env",
        "env/staging/notes.txt",
        "env/other/.env",
    ]:
        _write(path, "")
    shell.env_name = env_name

    assert shell.get_env_files() == [os.path.join(os.getcwd(), p) for p in expected]


@pytest.mark.shell
@pytest.mark.parametrize(
    ("variable", "root_file", "env_dir_file", "expected"),
    [
        ("from-variable", "root", "env-dir", "from-variable"),
        (None, "root", "env-dir", "root"),
        (None, None, "env-dir", "env-dir"),
        (None, None, None, "local"),
    ],
)
def test_get_env_name_precedence(
    emulator: Callable[[], BashEmulatorFlexAware],
    monkeypatch: pytest.MonkeyPatch,
    variable: str | None,
    root_file: str | None,
    env_dir_file: str | None,
    expected: str,
) -> None:
    if variable is not None:
        monkeypatch.setenv("FLEX_SHELL_ENV_NAME", variable)
    if root_file is not None:
        _write(".env", f"FLEX_SHELL_ENV_NAME={root_file}\n")
    if env_dir_file is not None:
        _write("env/.env", f"FLEX_SHELL_ENV_NAME={env_dir_file}\nFROM_ENV_DIR=1\n")

    shell = emulator()

    assert shell.env_name == expected
    assert shell.env["FLEX_SHELL_ENV_NAME"] == expected
    if variable is None and env_dir_file is not None:
        assert shell.env["FROM_ENV_DIR"] == "1"


# init_env_variables


@pytest.mark.unit
def test_init_env_variables_prepends_the_local_paths_to_path(
    emulator: Callable[[], BashEmulatorFlexAware], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PATH", "/old/a:/usr/bin:/old/b:/bin")
    monkeypatch.setenv("FLEX_SHELL_PROXY_LOCAL_PATH", "/old/a:/old/b")
    shell = emulator()
    shell.env_name = "staging"

    shell.init_env_variables()

    cwd = os.getcwd()
    local_paths = [f"{cwd}/.flex-cli/cache/bin", f"{cwd}/bin", f"{cwd}/bin/stack"]
    assert shell.env["FLEX_SHELL_PROXY_ENV_NAME"] == "staging"
    assert shell.env["FLEX_SHELL_PROXY_LOCAL_PATH"] == ":".join(local_paths)
    assert shell.env["PATH"] == ":".join([*local_paths, "/usr/bin", "/bin"])


@pytest.mark.unit
def test_stripping_old_local_paths_skips_adjacent_duplicates(
    emulator: Callable[[], BashEmulatorFlexAware], monkeypatch: pytest.MonkeyPatch
) -> None:
    # Finding: entries are removed from the list while iterating over it.
    monkeypatch.setenv("PATH", "/old/a:/old/a:/usr/bin")
    monkeypatch.setenv("FLEX_SHELL_PROXY_LOCAL_PATH", "/old/a")

    assert emulator().env["PATH"] == "/old/a:/usr/bin"


@pytest.mark.shell
def test_init_env_variables_applies_the_env_files_in_order(
    emulator: Callable[[], BashEmulatorFlexAware],
) -> None:
    shell = emulator()
    _write("env/.env", "LAYER=base\nBASE_ONLY=1\n")
    _write("env/staging/.env", "LAYER=staging\n")
    _write("env/staging/extra.env", "EXTRA=1\n")
    shell.env_name = "staging"

    shell.init_env_variables()

    assert shell.env["LAYER"] == "staging"
    assert shell.env["BASE_ONLY"] == "1"
    assert shell.env["EXTRA"] == "1"


# init_bash_proxy_commands


@pytest.mark.unit
def test_init_bash_proxy_commands_exports_the_settings_of_known_commands(
    emulator: Callable[[], BashEmulatorFlexAware],
) -> None:
    shell = emulator()
    shell.env["FLEX_BASH_PROXY"] = "my-tool:my-alias:unknown"
    shell.env["FLEX_BASH_PROXY_META"] = json.dumps(
        {
            "my-tool": {"container": "app", "executable": "tool"},
            "my-alias": {"alias": "ls -la"},
        }
    )

    shell.init_bash_proxy_commands()

    proxy_dir = Path(BashEmulatorFlexAware.Const.FLEX_BASH_PROXY_DIR)
    assert sorted(path.name for path in proxy_dir.iterdir()) == ["my-alias", "my-tool"]
    assert shell.env["FLEX_CONTAINER_MY_TOOL"] == "app"
    assert shell.env["FLEX_CONTAINER_EXECUTABLE_MY_TOOL"] == "tool"
    assert shell.env["FLEX_ALIAS_MY_ALIAS"] == "ls -la"
    assert "FLEX_RELOAD_FLAG" not in shell.env


@pytest.mark.unit
@pytest.mark.parametrize(
    ("commands", "meta"), [("my-tool", "not json"), ("my-tool", None), (None, None)]
)
def test_init_bash_proxy_commands_requests_a_reload_without_readable_meta(
    emulator: Callable[[], BashEmulatorFlexAware],
    commands: str | None,
    meta: str | None,
) -> None:
    # Finding: even without any proxy command, a missing meta requests a reload.
    shell = emulator()
    if commands is not None:
        shell.env["FLEX_BASH_PROXY"] = commands
    if meta is not None:
        shell.env["FLEX_BASH_PROXY_META"] = meta

    shell.init_bash_proxy_commands()

    assert shell.env["FLEX_RELOAD_FLAG"] == "True"
    assert list(Path(BashEmulatorFlexAware.Const.FLEX_BASH_PROXY_DIR).iterdir()) == []


# emulate_bash, with execute stubbed


@pytest.mark.unit
def test_emulate_bash_restarts_the_shell_while_it_exits_with_115(
    emulator: Callable[[], BashEmulatorFlexAware],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("FLEX_CLI", "1")
    monkeypatch.setenv("FLEX_RELOAD_FLAG", "True")
    monkeypatch.setenv("FLEX_FIRST_COMMAND", "make test")
    commands = _stub_execute(monkeypatch, [115, 115, 0])
    shell = emulator()

    shell.emulate_bash()

    assert len(commands) == 3
    local_path = shell.env["FLEX_SHELL_PROXY_LOCAL_PATH"]
    for command in commands:
        assert command.startswith("/usr/bin/env bash --init-file <(echo '")
        assert f'export PATH="{local_path}:$PATH";' in command
        assert command.endswith("') -i -O expand_aliases ")
    assert capsys.readouterr().out == RELOAD_MESSAGE * 2
    assert "FLEX_RELOAD_FLAG" not in os.environ
    assert "FLEX_FIRST_COMMAND" not in os.environ
    proxy_dir = Path(BashEmulatorFlexAware.Const.FLEX_BASH_PROXY_DIR)
    assert dotenv_values(proxy_dir / "PATH-flex.env") == {"PATH": shell.env["PATH"]}
    assert dotenv_values(proxy_dir / "PATH-original.env") == {
        "PATH": os.environ["PATH"]
    }
    assert dotenv_values(proxy_dir / ".env") == {
        "FLEX_SHELL_PROXY_ENV_NAME": "local",
        "FLEX_SHELL_PROXY_LOCAL_PATH": local_path,
        "FLEX_RELOAD_FLAG": "True",
    }


@pytest.mark.unit
@pytest.mark.parametrize(
    ("arguments", "expected"),
    [
        ((), "/usr/bin/env bash -i"),
        # Quirk: up to two characters of arguments don't add "-c".
        (("ls",), "/usr/bin/env bash -i"),
        (("ls", "-la"), "/usr/bin/env bash -i -c "),
    ],
)
def test_emulate_bash_outside_a_flex_cli_session_runs_a_plain_shell(
    emulator: Callable[[], BashEmulatorFlexAware],
    argv: Callable[..., list[str]],
    monkeypatch: pytest.MonkeyPatch,
    arguments: tuple[str, ...],
    expected: str,
) -> None:
    commands = _stub_execute(monkeypatch, [0])
    shell = emulator()
    argv("flex-cli", *arguments)

    shell.emulate_bash()

    assert commands == [expected]


# The interactive-shell guard (no_interactive_shell in conftest.py)


@pytest.mark.shell
@pytest.mark.parametrize(
    "command",
    [
        "/usr/bin/env bash -i",
        "/usr/bin/env bash --init-file /dev/null -i -O expand_aliases",
        "true && bash -i",
        ["bash", "-il"],
        ["env", "-i", "bash"],
    ],
)
def test_guard_fails_a_test_that_starts_an_interactive_shell(
    command: str | list[str],
) -> None:
    with pytest.raises(pytest.fail.Exception, match="started an interactive shell"):
        subprocess.run(  # noqa: S603 -- The guard must stop these commands.
            command,
            shell=isinstance(command, str),  # noqa: S602
            stdin=subprocess.DEVNULL,
            timeout=5,
            check=False,
        )


@pytest.mark.shell
@pytest.mark.parametrize(
    "command",
    [
        ["/usr/bin/env", "-i", "bash", "--noprofile", "--norc", "-c", "true"],
        ["bash", "-o", "pipefail", "-c", "true"],
        "printf 'bash -i' > /dev/null",
    ],
)
def test_guard_lets_non_interactive_shells_run(command: str | list[str]) -> None:
    result = subprocess.run(  # noqa: S603 -- Fixed test commands.
        command,
        shell=isinstance(command, str),  # noqa: S602
        stdin=subprocess.DEVNULL,
        timeout=5,
        check=False,
    )

    assert result.returncode == 0


@pytest.mark.shell
def test_guard_stops_the_interactive_shells_of_the_emulator(
    emulator: Callable[[], BashEmulatorFlexAware],
) -> None:
    shell = emulator()
    shell.env["FLEX_SHELL_PROXY_LOCAL_PATH"] = "/local"

    with pytest.raises(pytest.fail.Exception, match="started an interactive shell"):
        shell.run_bash()
    with pytest.raises(pytest.fail.Exception, match="started an interactive shell"):
        BashEmulator.emulate_bash(shell)
