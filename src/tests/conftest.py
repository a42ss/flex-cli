import os
import sys
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from flex_framework.api.factory import Factory as ApiFactory
from flex_framework.console.input import Input
from flex_framework.object_manager import Factory as ObjectManagerFactory

# XDG base directories, relative to tmp_path. The *_HOME ones live in the isolated home.
XDG_DIRECTORIES = {
    "XDG_CONFIG_HOME": "home/.config",
    "XDG_CACHE_HOME": "home/.cache",
    "XDG_DATA_HOME": "home/.local/share",
    "XDG_STATE_HOME": "home/.local/state",
    "XDG_RUNTIME_DIR": "runtime",
    "XDG_CONFIG_DIRS": "etc/xdg",
    "XDG_DATA_DIRS": "usr/share",
}


@pytest.fixture
def isolated_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point HOME, every XDG_* variable and the cwd into tmp_path.

    Returns the isolated home directory (tmp_path / "home"). The cwd is a separate,
    empty directory (tmp_path / "work").
    """
    home = tmp_path / "home"
    work = tmp_path / "work"
    home.mkdir()
    work.mkdir()
    for name in [name for name in os.environ if name.startswith("XDG_")]:
        monkeypatch.delenv(name)
    for name, relative_path in XDG_DIRECTORIES.items():
        monkeypatch.setenv(name, str(tmp_path / relative_path))
    (tmp_path / XDG_DIRECTORIES["XDG_RUNTIME_DIR"]).mkdir(mode=0o700)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.chdir(work)
    return home


@pytest.fixture
def argv(monkeypatch: pytest.MonkeyPatch) -> Callable[..., list[str]]:
    """Return a function that sets sys.argv; the original is restored after the test.

    sys.argv is replaced by a copy right away, so in-place changes made by the code
    under test (for example ``sys.argv.remove(...)``) never leak into other tests.
    """
    monkeypatch.setattr(sys, "argv", list(sys.argv))

    def set_argv(*arguments: str) -> list[str]:
        monkeypatch.setattr(sys, "argv", list(arguments))
        return sys.argv

    return set_argv


@pytest.fixture(autouse=True)
def reset_singletons(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Run every test without the Input singleton or a cached pinject object graph."""
    monkeypatch.delattr(Input, "instance", raising=False)
    monkeypatch.setattr(ObjectManagerFactory, "object_manager", None)
    monkeypatch.setattr(ApiFactory, "object_manager", None)
    yield
    if "instance" in vars(Input):
        del Input.instance
