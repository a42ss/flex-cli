import os
import subprocess
import sys
import unittest
from pathlib import Path

import pytest

import flex_cli

SRC = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize(
    ("module", "arguments", "expected_output"),
    [
        ("lcli", ("--", "--help"), "NAME"),
        ("flex_cli", ("--help",), "Flex cli"),
        ("flex_cli", ("--version",), f"flex-cli {flex_cli.__version__}"),
    ],
)
def test_cli_smoke(
    module: str,
    arguments: tuple[str, ...],
    expected_output: str,
    tmp_path: Path,
) -> None:
    env = os.environ.copy()
    env["HOME"] = str(tmp_path)
    python_path = [str(SRC)]
    if module == "lcli":
        (tmp_path / "sitecustomize.py").write_text(
            "import sys\nsys.modules['ansible'] = None\n"
        )
        python_path.insert(0, str(tmp_path))
    env["PYTHONPATH"] = os.pathsep.join(python_path)
    result = subprocess.run(  # noqa: S603 -- Tests launch a fixed module with controlled arguments.
        [sys.executable, "-m", module, *arguments],
        cwd=tmp_path,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )

    test_case = unittest.TestCase()
    test_case.assertEqual(result.returncode, 0, result.stderr)
    test_case.assertIn(expected_output, result.stdout + result.stderr)
