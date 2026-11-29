import os
import subprocess
import sys
import unittest
from pathlib import Path

import flex_cli

SRC = Path(__file__).parents[2]


def _run_flex_cli(tmp_path: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["HOME"] = str(tmp_path)
    env["PYTHONPATH"] = str(SRC)

    return subprocess.run(  # noqa: S603 -- Tests launch the current interpreter and fixed module.
        [sys.executable, "-m", "flex_cli", *arguments],
        cwd=tmp_path,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )


def test_version_prints_and_exits_without_starting_shell(tmp_path: Path) -> None:
    result = _run_flex_cli(tmp_path, "--version")
    test_case = unittest.TestCase()

    test_case.assertEqual(result.returncode, 0, result.stderr)
    test_case.assertEqual(result.stdout, f"flex-cli {flex_cli.__version__}\n")


def test_help_does_not_list_flush_cache(tmp_path: Path) -> None:
    result = _run_flex_cli(tmp_path, "--help")
    test_case = unittest.TestCase()

    test_case.assertEqual(result.returncode, 0, result.stderr)
    test_case.assertNotIn("--flush-cache", result.stdout)
