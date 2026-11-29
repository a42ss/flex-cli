import os
import pwd
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.integration

SRC = Path(__file__).resolve().parents[2]


def _modification_times(root: Path) -> dict[str, int] | None:
    """Return the mtime of root and of everything below it, or None if it's absent."""
    if not root.exists():
        return None
    times = {".": root.stat().st_mtime_ns}
    for path in root.rglob("*"):
        times[str(path.relative_to(root))] = path.lstat().st_mtime_ns
    return times


def test_lcli_help_with_isolated_home_leaves_the_real_home_untouched(
    isolated_home: Path,
) -> None:
    real_home = Path(pwd.getpwuid(os.getuid()).pw_dir)
    watched = [real_home / ".config" / ".lcli", real_home / ".flex-cli"]
    before = {path: _modification_times(path) for path in watched}

    result = subprocess.run(  # noqa: S603 -- Tests launch the current interpreter with fixed arguments.
        [sys.executable, "-m", "lcli", "--", "--help"],
        env={**os.environ, "PYTHONPATH": str(SRC)},
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert (result.stdout + result.stderr).startswith("NAME")
    assert (isolated_home / ".config" / ".lcli" / "log" / "lcli.log").is_file()
    assert {path: _modification_times(path) for path in watched} == before
