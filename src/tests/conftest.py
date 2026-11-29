import logging
import os
import sys
import warnings
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from flex_framework.api.factory import Factory as ApiFactory
from flex_framework.console.input import Input
from flex_framework.object_manager import Factory as ObjectManagerFactory

if TYPE_CHECKING:
    from lcli.app import App

SNAPSHOTS_DIR = Path(__file__).parent / "fixtures" / "snapshots"
PINJECT_SCAN_WARNINGS = r"(typing\.(io|re)|'_UnionGenericAlias') is deprecated"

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


@pytest.fixture
def snapshot() -> Callable[[str, str], None]:
    """Return ``check(actual, name)``, comparing text with a golden file.

    Golden files live under src/tests/fixtures/snapshots/<name>. With
    ``UPDATE_SNAPSHOTS=1`` in the environment, check() writes them instead.
    """
    update = os.environ.get("UPDATE_SNAPSHOTS") == "1"

    def check(actual: str, name: str) -> None:
        golden_file = SNAPSHOTS_DIR / name
        if update:
            golden_file.parent.mkdir(parents=True, exist_ok=True)
            if not golden_file.is_file() or golden_file.read_text("utf-8") != actual:
                golden_file.write_text(actual, encoding="utf-8")
            return
        if not golden_file.is_file():
            pytest.fail(
                f"Snapshot {name} doesn't exist. Review the output and create it with "
                "UPDATE_SNAPSHOTS=1 make test."
            )
        assert actual == golden_file.read_text("utf-8"), (
            f"Output differs from snapshot {name}. If the change is intended, "
            "regenerate it with UPDATE_SNAPSHOTS=1 make test and review the diff."
        )

    return check


@pytest.fixture
def lcli_app(
    isolated_home: Path,
    argv: Callable[..., list[str]],
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[Callable[..., "App"]]:
    """Return ``create(*arguments, commands=None)``, building an in-process lcli App.

    create() writes ``commands`` (YAML text) to .lcli/commands.yml in the isolated
    cwd, sets sys.argv to ``["lcli", *arguments]`` and returns the App. Terminal
    styling is disabled, so output doesn't depend on a TTY. The App's global side
    effects (class-level flags, cached builders, sys.path entries and log handlers)
    are undone after the test.
    """
    from blessings import Terminal

    import lcli
    from lcli.app import App
    from lcli.command.builders import CommandBuilderFactory

    plain_terminal = Terminal(force_styling=None)
    monkeypatch.setattr(App, "translator", plain_terminal)
    monkeypatch.setattr(App, "__", plain_terminal)
    monkeypatch.setattr(App, "_flags", {})
    monkeypatch.setattr(CommandBuilderFactory, "_builders_instances_cache", {})
    monkeypatch.setattr(sys, "path", list(sys.path))
    logger = logging.getLogger("APP")
    original_handlers = list(logger.handlers)

    def create(*arguments: str, commands: str | None = None) -> App:
        if commands is not None:
            config_dir = Path.cwd() / ".lcli"
            config_dir.mkdir(exist_ok=True)
            (config_dir / "commands.yml").write_text(commands, encoding="utf-8")
        argv("lcli", *arguments)
        with warnings.catch_warnings():
            # App.init_object_manager() lets pinject scan every imported module, which
            # touches deprecated typing internals on some Python versions.
            warnings.filterwarnings("ignore", PINJECT_SCAN_WARNINGS, DeprecationWarning)
            return App(
                app_path=os.path.dirname(lcli.__file__),
                cwd=os.getcwd(),
                executable_name="lcli",
                init_params={},
            )

    yield create
    for handler in [h for h in logger.handlers if h not in original_handlers]:
        logger.removeHandler(handler)
        handler.close()
