import os
import shutil
import subprocess
import unittest
from pathlib import Path

import pytest

SRC = Path(__file__).parents[2]


def _available_bash_executables() -> list[str]:
    executables = []
    system_bash = Path("/bin/bash")
    if system_bash.is_file():
        executables.append(str(system_bash))

    path_bash = shutil.which("bash")
    if path_bash is not None and Path(path_bash).resolve() not in {
        Path(executable).resolve() for executable in executables
    }:
        executables.append(path_bash)

    if not executables:
        raise RuntimeError("bash is required to run the shell script tests")
    return executables


@pytest.mark.parametrize("bash_executable", _available_bash_executables())
def test_alias_script_preserves_arguments(tmp_path: Path, bash_executable: str) -> None:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    alias_script = SRC / "flex_framework" / "shell" / "bash_alias_symlink"
    alias_link = bin_dir / "my-alias"
    alias_link.symlink_to(alias_script)

    env = os.environ.copy()
    env["HOME"] = str(tmp_path)
    env["FLEX_ALIAS_MY_ALIAS"] = 'printf "<%s>\\n"'
    env["FLEX_SHELL_PROXY_ENV_NAME"] = "test"
    env["PATH"] = os.pathsep.join(
        (str(Path(bash_executable).parent), env.get("PATH", ""))
    )
    result = subprocess.run(  # noqa: S603 -- Tests invoke a controlled shell fixture.
        [bash_executable, str(alias_link), "a b", '"q"', "$HOME"],
        cwd=tmp_path,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )

    test_case = unittest.TestCase()
    test_case.assertEqual(result.returncode, 0, result.stderr)
    test_case.assertEqual(result.stdout, '<a b>\n<"q">\n<$HOME>\n')


@pytest.mark.parametrize("bash_executable", _available_bash_executables())
def test_proxy_script_passes_container_and_arguments(
    tmp_path: Path, bash_executable: str
) -> None:
    bin_dir = tmp_path / "bin"
    stub_dir = tmp_path / "stubs"
    bin_dir.mkdir()
    stub_dir.mkdir()
    proxy_script = SRC / "flex_framework" / "shell" / "bash_proxy_symlink"
    proxy_link = bin_dir / "my-tool"
    proxy_link.symlink_to(proxy_script)

    flex_cli_stub = stub_dir / "flex-cli"
    flex_cli_stub.write_text("#!/bin/sh\nprintf '%s\\n' \"$@\"\n")
    flex_cli_stub.chmod(0o755)
    docker_compose_stub = stub_dir / "docker-compose"
    docker_compose_stub.write_text("#!/bin/sh\nexit 0\n")
    docker_compose_stub.chmod(0o755)

    env = os.environ.copy()
    env["HOME"] = str(tmp_path)
    env["FLEX_CONTAINER_MY_TOOL"] = "app"
    env["FLEX_CONTAINER_EXECUTABLE_MY_TOOL"] = "tool"
    env["FLEX_SHELL_PROXY_ENV_NAME"] = "test"
    env["FLEX_CWD"] = "/cwd"
    env["FLEX_WORK_DIR"] = "/workdir"
    env["PATH"] = os.pathsep.join(
        (
            str(stub_dir),
            str(Path(bash_executable).parent),
            env.get("PATH", ""),
        )
    )
    original_arguments = ["a b", "$HOME"]
    result = subprocess.run(  # noqa: S603 -- Tests invoke a controlled shell fixture.
        [bash_executable, str(proxy_link), *original_arguments],
        cwd=tmp_path,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )

    expected_arguments = [
        "-handler",
        "flex/bash/proxy",
        "-cwd",
        "/cwd",
        "-cex",
        str(docker_compose_stub),
        "exec",
        "--workdir",
        "/workdir",
        "app",
        "tool",
        *original_arguments,
    ]
    test_case = unittest.TestCase()
    test_case.assertEqual(result.returncode, 0, result.stderr)
    test_case.assertEqual(result.stdout.splitlines(), expected_arguments)
