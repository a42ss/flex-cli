import os
import subprocess
import sys
import textwrap
import unittest
from pathlib import Path

import pytest

SRC = Path(__file__).parents[2]


def _run_lcli(
    args: list[str], cwd: Path, home: Path, pythonpath: list[Path]
) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["HOME"] = str(home)
    env["PYTHONPATH"] = os.pathsep.join(str(path) for path in pythonpath)
    return subprocess.run(  # noqa: S603 -- Tests launch the current interpreter with fixed arguments.
        [sys.executable, "-m", "lcli", *args],
        cwd=cwd,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )


def test_help_works_without_ansible(tmp_path: Path) -> None:
    sitecustomize = tmp_path / "sitecustomize.py"
    sitecustomize.write_text("import sys\nsys.modules['ansible'] = None\n")

    result = _run_lcli(["--", "--help"], tmp_path, tmp_path, [tmp_path, SRC])

    test_case = unittest.TestCase()
    test_case.assertEqual(result.returncode, 0)
    output = result.stdout + result.stderr
    test_case.assertTrue(output.startswith("NAME"))
    test_case.assertIn("lcli", output)


def test_unknown_cli_command_is_skipped_with_warning(tmp_path: Path) -> None:
    (tmp_path / "sitecustomize.py").write_text(
        "import sys\nsys.modules['ansible'] = None\n"
    )
    config_dir = tmp_path / ".lcli"
    config_dir.mkdir()
    (config_dir / "commands.yml").write_text(
        textwrap.dedent("""\
            commands:
              groups:
                type: group
                commands:
                  list_type: list
                  unsupported:
                    type: cli
                    args:
                      command: "true"
            """)
    )

    result = _run_lcli(["-d", "--", "--help"], tmp_path, tmp_path, [tmp_path, SRC])

    test_case = unittest.TestCase()
    test_case.assertEqual(result.returncode, 0)
    test_case.assertTrue((result.stdout + result.stderr).startswith("NAME"))
    log_file = tmp_path / ".config" / ".lcli" / "log" / "lcli.log"
    test_case.assertIn(
        "Unable to find a proper command builder for command: unsupported",
        log_file.read_text(),
    )


def test_ansible_builder_registers_once_with_optional_dependency_stubs(
    tmp_path: Path,
) -> None:
    script = textwrap.dedent("""\
        import sys
        from types import ModuleType

        modules = {}
        for name in (
            "ansible",
            "ansible.cli",
            "ansible.cli.playbook",
            "ansible.playbook",
        ):
            module = ModuleType(name)
            module.__path__ = []
            modules[name] = module
            sys.modules[name] = module

        modules["ansible"].cli = modules["ansible.cli"]
        modules["ansible"].playbook = modules["ansible.playbook"]
        modules["ansible.cli.playbook"].PlaybookCLI = object
        modules["ansible.playbook"].Playbook = object

        from lcli.command import CommandBuilderFactory
        from lcli.command.builders import LcliBuilder, SimpleBuilder, WrappersBuilder
        from flex_ansible.command.wrapper.ansible import AnsibleWrapper

        builders = CommandBuilderFactory._builders_available
        assert len(builders) == len(set(builders))
        assert builders.count(LcliBuilder) == 1
        assert builders.count(SimpleBuilder) == 1
        assert builders.count(WrappersBuilder) == 1
        assert builders.count(AnsibleWrapper._Builder) == 1
        """)
    env = os.environ.copy()
    env["PYTHONPATH"] = str(SRC)

    result = subprocess.run(  # noqa: S603 -- Tests launch the current interpreter with fixed code.
        [sys.executable, "-c", script],
        cwd=tmp_path,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )

    unittest.TestCase().assertEqual(result.returncode, 0, result.stderr)


@pytest.mark.parametrize(
    ("missing_module", "expected_message"),
    [
        ("dependency_that_is_missing", "Missing module: dependency_that_is_missing"),
        ("ansible", 'pip install "flex-cli[ansible]"'),
    ],
)
def test_missing_module_diagnostic_is_written_to_stderr(
    tmp_path: Path, missing_module: str, expected_message: str
) -> None:
    sitecustomize = tmp_path / "sitecustomize.py"
    sitecustomize.write_text(
        textwrap.dedent("""\
            import builtins

            original_import = builtins.__import__

            def import_with_missing_dependency(name, *args, **kwargs):
                if name == "lcli.app":
                    raise ModuleNotFoundError(
                        "No module named '{}'",
                        name={},
                    )
                return original_import(name, *args, **kwargs)

            builtins.__import__ = import_with_missing_dependency
            """).format(missing_module, repr(missing_module))
    )

    result = _run_lcli(["--", "--help"], tmp_path, tmp_path, [tmp_path, SRC])

    test_case = unittest.TestCase()
    test_case.assertEqual(result.returncode, 1)
    test_case.assertIn(expected_message, result.stderr)
    test_case.assertEqual(result.stdout, "")
