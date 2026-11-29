import json
import subprocess
import sys
import unittest
from pathlib import Path

import pytest

from flex_framework.environment.manager import Environment
from flex_framework.shell.bash import BashEmulatorFlexAware
from flex_framework.shell.proxy import SimpleShellProxy


def test_shell_proxy_passes_arguments_literally(
    monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    arguments = ["a b", "$HOME", '"q"', "`id`", "it's"]
    monkeypatch.setenv("SHELL", "/bin/bash")
    monkeypatch.setattr(sys, "argv", ["simple-shell-proxy", *arguments])
    proxy = SimpleShellProxy(Environment(), env_path_to_remove=[])

    return_code = proxy.execute("printf '<%s>\\n'")

    test_case = unittest.TestCase()
    test_case.assertEqual(return_code, 0)
    test_case.assertEqual(
        capfd.readouterr().out,
        '<a b>\n<$HOME>\n<"q">\n<`id`>\n<it\'s>\n',
    )


def test_clean_cache_removes_only_the_cache_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cache_dir = tmp_path / "cache with space;name" / "bin"
    sibling_dir = cache_dir.parent / "sibling"
    cache_dir.mkdir(parents=True)
    (cache_dir / "cached-file").write_text("cached")
    sibling_dir.mkdir()
    (sibling_dir / "keep-file").write_text("keep")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        BashEmulatorFlexAware.Const, "FLEX_BASH_PROXY_DIR", str(cache_dir)
    )
    emulator = BashEmulatorFlexAware(Environment())

    emulator.clean_cache_directory()

    test_case = unittest.TestCase()
    test_case.assertFalse(cache_dir.exists())
    test_case.assertTrue((sibling_dir / "keep-file").is_file())


def test_init_bash_proxy_commands_creates_symlinks_without_subprocess(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    proxy_dir = tmp_path / "cache with space;name" / "bin"
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv(BashEmulatorFlexAware.Const.FLEX_SHELL_ENV_NAME, raising=False)
    monkeypatch.setattr(
        BashEmulatorFlexAware.Const, "FLEX_BASH_PROXY_DIR", str(proxy_dir)
    )
    emulator = BashEmulatorFlexAware(Environment())
    emulator.env[emulator.Const.FLEX_BASH_PROXY] = "container-command:alias-command"
    emulator.env[emulator.Const.FLEX_BASH_PROXY_META] = json.dumps(
        {
            "container-command": {
                "container": "builder",
                "executable": "bash",
            },
            "alias-command": {"alias": "ls -la"},
        }
    )

    def fail_if_called(*args: object, **kwargs: object) -> None:
        raise AssertionError("symlink initialization must not invoke subprocess")

    monkeypatch.setattr(subprocess, "call", fail_if_called)

    emulator.init_bash_proxy_commands()

    test_case = unittest.TestCase()
    proxy_link = proxy_dir / "container-command"
    alias_link = proxy_dir / "alias-command"
    test_case.assertTrue(proxy_link.is_symlink())
    test_case.assertTrue(alias_link.is_symlink())
    test_case.assertEqual(
        proxy_link.resolve(),
        Path(__file__).parents[2] / "flex_framework" / "shell" / "bash_proxy_symlink",
    )
    test_case.assertEqual(
        alias_link.resolve(),
        Path(__file__).parents[2] / "flex_framework" / "shell" / "bash_alias_symlink",
    )


def test_read_environment_variables_handles_shell_characters_in_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("FLEX_TEST_VALUE", raising=False)
    emulator = BashEmulatorFlexAware(Environment())
    env_file = tmp_path / "environment file;touch injected"
    env_file.write_text("FLEX_TEST_VALUE=from-file\n", encoding="utf-8")

    values = emulator.read_environment_variables(str(env_file))

    assert values["FLEX_TEST_VALUE"] == "from-file"
    assert not (tmp_path / "injected").exists()
