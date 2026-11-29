import os
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

XDG_BASE_DIRECTORIES = {
    "XDG_CONFIG_HOME",
    "XDG_CACHE_HOME",
    "XDG_DATA_HOME",
    "XDG_STATE_HOME",
    "XDG_RUNTIME_DIR",
    "XDG_CONFIG_DIRS",
    "XDG_DATA_DIRS",
}


@pytest.fixture
def foreign_xdg_variable(monkeypatch: pytest.MonkeyPatch) -> str:
    monkeypatch.setenv("XDG_DOWNLOAD_DIR", "/home/someone/Downloads")
    return "XDG_DOWNLOAD_DIR"


def test_isolated_home_moves_home_xdg_directories_and_cwd_into_tmp_path(
    foreign_xdg_variable: str, isolated_home: Path, tmp_path: Path
) -> None:
    xdg_variables = {
        name: value for name, value in os.environ.items() if name.startswith("XDG_")
    }

    assert os.environ["HOME"] == str(isolated_home)
    assert Path.home() == isolated_home
    assert isolated_home.parent == tmp_path
    assert Path.cwd() == tmp_path / "work"
    assert foreign_xdg_variable not in xdg_variables
    assert set(xdg_variables) == XDG_BASE_DIRECTORIES
    assert all(Path(value).is_relative_to(tmp_path) for value in xdg_variables.values())
    assert Path(os.environ["XDG_CONFIG_HOME"]) == isolated_home / ".config"
    assert Path(os.environ["XDG_RUNTIME_DIR"]).is_dir()


def test_argv_replaces_sys_argv(argv: Callable[..., list[str]]) -> None:
    arguments = argv("lcli", "--", "--help")

    assert sys.argv == ["lcli", "--", "--help"]
    assert arguments is sys.argv
