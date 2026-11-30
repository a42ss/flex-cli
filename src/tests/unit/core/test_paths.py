"""Tests of flex_cli.core.paths: ADR-0008 and the directories of ADR-0010 rule 2."""

import dataclasses
import inspect
import os
import stat
import sys
import types
from collections.abc import Callable
from pathlib import Path

import platformdirs
import pytest

from flex_cli.core.paths import Paths, ensure_dir, resolve_paths

pytestmark = pytest.mark.unit

XDG_VARIABLES = (
    "XDG_CONFIG_HOME",
    "XDG_CACHE_HOME",
    "XDG_STATE_HOME",
    "XDG_CONFIG_DIRS",
)
PLATFORMDIRS_FUNCTIONS = (
    "user_config_dir",
    "user_cache_dir",
    "user_state_dir",
    "site_config_dir",
)

# A call of the fake platformdirs: the function name and its bound arguments.
PlatformdirsCall = tuple[str, dict[str, object]]


@pytest.fixture
def home(tmp_path: Path) -> Path:
    home = tmp_path / "home"
    home.mkdir()
    return home


@pytest.fixture
def fake_platformdirs(monkeypatch: pytest.MonkeyPatch) -> list[PlatformdirsCall]:
    """Replace the platformdirs module with a fake; return the calls it receives.

    The fake checks every call against the signature of the real function and
    returns /platformdirs/<function name>.
    """
    calls: list[PlatformdirsCall] = []
    fake = types.ModuleType("platformdirs")

    def recorder(name: str) -> Callable[..., str]:
        signature = inspect.signature(getattr(platformdirs, name))

        def directory(*args: object, **kwargs: object) -> str:
            calls.append((name, dict(signature.bind(*args, **kwargs).arguments)))
            return f"/platformdirs/{name}"

        return directory

    for name in PLATFORMDIRS_FUNCTIONS:
        setattr(fake, name, recorder(name))
    monkeypatch.setitem(sys.modules, "platformdirs", fake)
    return calls


def make_project(directory: Path) -> Path:
    """Create <directory>/.flex-cli/config and return it."""
    config = directory / ".flex-cli" / "config"
    config.mkdir(parents=True)
    return config


def test_paths_has_the_fields_of_the_plan() -> None:
    assert [field.name for field in dataclasses.fields(Paths)] == [
        "home",
        "cwd",
        "user_config",
        "user_cache",
        "user_state",
        "log_dir",
        "config_cache_dir",
        "trust_file",
        "history_dir",
        "system_config",
        "project_dirs",
        "project_root",
        "project_cache",
        "legacy_user_config",
        "legacy_project_config",
        "legacy_log_dir",
    ]


def test_paths_are_immutable(home: Path) -> None:
    paths = resolve_paths({"HOME": str(home)}, home)

    with pytest.raises(dataclasses.FrozenInstanceError):
        paths.cwd = home / "elsewhere"  # type: ignore[misc]


@pytest.mark.parametrize("cwd", [".", "repo/service"])
def test_a_relative_cwd_is_rejected(home: Path, cwd: str) -> None:
    with pytest.raises(ValueError, match="^cwd must be an absolute path"):
        resolve_paths({"HOME": str(home)}, Path(cwd))


@pytest.mark.parametrize("xdg", ["set", "unset"])
def test_resolve_paths_creates_no_file_or_directory(tmp_path: Path, xdg: str) -> None:
    home = tmp_path / "home"
    cwd = home / "repo" / "service"
    make_project(home / "repo")
    make_project(cwd)
    environ = {"HOME": str(home)}
    if xdg == "set":
        environ |= {name: str(tmp_path / "xdg" / name) for name in XDG_VARIABLES}
    before = sorted(tmp_path.rglob("*"))

    paths = resolve_paths(environ, cwd)

    assert sorted(tmp_path.rglob("*")) == before
    assert paths.project_root == cwd
    assert paths.project_cache is not None
    assert not paths.project_cache.exists()


def test_xdg_variables_set_the_user_and_system_directories(home: Path) -> None:
    environ = {
        "HOME": str(home),
        "XDG_CONFIG_HOME": "/xdg/config",
        "XDG_CACHE_HOME": "/xdg/cache",
        "XDG_STATE_HOME": "/xdg/state",
        "XDG_CONFIG_DIRS": "/xdg/first:/xdg/second",
    }

    paths = resolve_paths(environ, home, platform="linux")

    assert paths.user_config == Path("/xdg/config/flex-cli")
    assert paths.user_cache == Path("/xdg/cache/flex-cli")
    assert paths.user_state == Path("/xdg/state/flex-cli")
    assert paths.log_dir == Path("/xdg/state/flex-cli/log")
    assert paths.config_cache_dir == Path("/xdg/cache/flex-cli/config")
    assert paths.trust_file == Path("/xdg/state/flex-cli/trust.json")
    assert paths.history_dir == Path("/xdg/state/flex-cli/history")
    assert paths.system_config == (
        Path("/xdg/second/flex-cli"),
        Path("/xdg/first/flex-cli"),
        Path("/etc/flex-cli"),
    )


def test_unset_xdg_variables_get_their_defaults(home: Path) -> None:
    paths = resolve_paths({"HOME": str(home)}, home, platform="linux")

    state = home / ".local" / "state" / "flex-cli"
    assert paths.user_config == home / ".config" / "flex-cli"
    assert paths.user_cache == home / ".cache" / "flex-cli"
    assert paths.user_state == state
    assert paths.log_dir == state / "log"
    assert paths.config_cache_dir == home / ".cache" / "flex-cli" / "config"
    assert paths.trust_file == state / "trust.json"
    assert paths.history_dir == state / "history"
    assert paths.system_config == (Path("/etc/xdg/flex-cli"), Path("/etc/flex-cli"))


@pytest.mark.parametrize("value", ["", "relative/dir"], ids=["empty", "relative"])
def test_empty_or_relative_xdg_variables_are_ignored(home: Path, value: str) -> None:
    environ = {"HOME": str(home)} | dict.fromkeys(XDG_VARIABLES, value)

    paths = resolve_paths(environ, home, platform="linux")

    assert paths == resolve_paths({"HOME": str(home)}, home, platform="linux")


def test_empty_and_relative_entries_of_xdg_config_dirs_are_skipped(home: Path) -> None:
    environ = {"HOME": str(home), "XDG_CONFIG_DIRS": "relative::/etc/one:./two:/etc/3"}

    paths = resolve_paths(environ, home, platform="linux")

    assert paths.system_config == (
        Path("/etc/3/flex-cli"),
        Path("/etc/one/flex-cli"),
        Path("/etc/flex-cli"),
    )


@pytest.mark.parametrize("platform", ["linux", "darwin"])
def test_linux_and_macos_follow_xdg_without_platformdirs(
    home: Path, fake_platformdirs: list[PlatformdirsCall], platform: str
) -> None:
    paths = resolve_paths({"HOME": str(home)}, home, platform=platform)

    assert paths.user_config == home / ".config" / "flex-cli"
    assert fake_platformdirs == []


def test_windows_uses_platformdirs_for_the_user_and_system_directories(
    home: Path, fake_platformdirs: list[PlatformdirsCall]
) -> None:
    environ = {"HOME": str(home)} | dict.fromkeys(XDG_VARIABLES, "/xdg")

    paths = resolve_paths(environ, home, platform="win32")

    assert paths.user_config == Path("/platformdirs/user_config_dir")
    assert paths.user_cache == Path("/platformdirs/user_cache_dir")
    assert paths.user_state == Path("/platformdirs/user_state_dir")
    assert paths.log_dir == Path("/platformdirs/user_state_dir/log")
    assert paths.config_cache_dir == Path("/platformdirs/user_cache_dir/config")
    assert paths.trust_file == Path("/platformdirs/user_state_dir/trust.json")
    assert paths.history_dir == Path("/platformdirs/user_state_dir/history")
    assert paths.system_config == (Path("/platformdirs/site_config_dir"),)
    # No ensure_exists=True: resolving creates nothing on Windows either.
    assert fake_platformdirs == [
        (name, {"appname": "flex-cli", "appauthor": False})
        for name in PLATFORMDIRS_FUNCTIONS
    ]


def test_home_comes_from_the_home_variable(tmp_path: Path) -> None:
    home = tmp_path / "other-home"

    paths = resolve_paths({"HOME": str(home)}, tmp_path, platform="linux")

    assert paths.home == home
    assert paths.user_config == home / ".config" / "flex-cli"
    assert paths.legacy_user_config == home / ".config" / ".lcli"
    assert paths.legacy_log_dir == home / ".flex-cli" / "log"


@pytest.mark.parametrize(
    "environ",
    [{}, {"HOME": ""}, {"HOME": "relative/home"}],
    ids=["unset", "empty", "relative"],
)
def test_an_unusable_home_variable_falls_back_to_path_home(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, environ: dict[str, str]
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path / "account"))  # what Path.home() returns

    paths = resolve_paths(environ, tmp_path)

    assert paths.home == tmp_path / "account"


def test_legacy_locations_ignore_xdg_variables(home: Path) -> None:
    cwd = home / "project"
    environ = {"HOME": str(home)} | dict.fromkeys(XDG_VARIABLES, "/xdg")

    paths = resolve_paths(environ, cwd, platform="linux")

    assert paths.legacy_user_config == home / ".config" / ".lcli"
    assert paths.legacy_project_config == cwd / ".lcli"
    assert paths.legacy_log_dir == home / ".flex-cli" / "log"


def test_nested_project_directories_are_listed_from_the_outermost(home: Path) -> None:
    repo = home / "repo"
    cwd = repo / "services" / "api"
    outer = make_project(repo)
    inner = make_project(cwd)

    paths = resolve_paths({"HOME": str(home)}, cwd)

    assert paths.project_dirs == (outer, inner)
    assert paths.project_root == cwd
    assert paths.project_cache == cwd / ".flex-cli" / "cache"


def test_the_nearest_project_directory_above_the_cwd_is_the_root(home: Path) -> None:
    repo = home / "repo"
    config = make_project(repo)
    cwd = repo / "src" / "module"
    cwd.mkdir(parents=True)

    paths = resolve_paths({"HOME": str(home)}, cwd)

    assert paths.project_dirs == (config,)
    assert paths.project_root == repo
    assert paths.project_cache == repo / ".flex-cli" / "cache"


def test_without_a_project_directory_there_is_no_project_root(home: Path) -> None:
    cwd = home / "plain"
    cwd.mkdir()

    paths = resolve_paths({"HOME": str(home)}, cwd)

    assert paths.project_dirs == ()
    assert paths.project_root is None
    assert paths.project_cache is None


@pytest.mark.parametrize("config", ["missing", "a file"])
def test_a_flex_cli_directory_needs_a_config_directory(home: Path, config: str) -> None:
    cwd = home / "project"
    (cwd / ".flex-cli" / "cache").mkdir(parents=True)
    if config == "a file":
        (cwd / ".flex-cli" / "config").write_text("", encoding="utf-8")

    paths = resolve_paths({"HOME": str(home)}, cwd)

    assert paths.project_dirs == ()


def test_a_cwd_outside_home_skips_the_ancestors_of_home(
    tmp_path: Path, home: Path
) -> None:
    make_project(tmp_path)  # tmp_path is an ancestor of $HOME
    srv = make_project(tmp_path / "srv")
    cwd = tmp_path / "srv" / "app" / "src"
    app = make_project(cwd)

    paths = resolve_paths({"HOME": str(home)}, cwd)

    assert paths.project_dirs == (srv, app)


def test_a_cwd_outside_home_walks_up_to_the_root(tmp_path: Path) -> None:
    # $HOME shares only / with the cwd, so the walk checks every other ancestor.
    config = make_project(tmp_path)
    cwd = tmp_path / "a" / "b"
    cwd.mkdir(parents=True)

    paths = resolve_paths({"HOME": "/nonexistent/home"}, cwd)

    assert paths.project_root == tmp_path
    assert paths.project_dirs[-1] == config


def test_a_cwd_equal_to_home_has_no_project_directories(home: Path) -> None:
    make_project(home)

    paths = resolve_paths({"HOME": str(home)}, home)

    assert paths.project_dirs == ()
    assert paths.project_root is None


def test_the_legacy_flex_cli_directory_in_home_is_never_a_project(home: Path) -> None:
    (home / ".flex-cli" / "log").mkdir(parents=True)
    make_project(home)
    cwd = home / "work"
    cwd.mkdir()

    paths = resolve_paths({"HOME": str(home)}, cwd)

    assert paths.project_dirs == ()
    assert paths.project_root is None


@pytest.mark.parametrize("link", ["home", "cwd"])
def test_home_is_skipped_through_symbolic_links(tmp_path: Path, link: str) -> None:
    real_home = tmp_path / "real-home"
    make_project(real_home)
    make_project(real_home / "project")
    linked_home = tmp_path / "linked-home"
    linked_home.symlink_to(real_home, target_is_directory=True)
    home, cwd = (
        (linked_home, real_home / "project")
        if link == "home"
        else (real_home, linked_home / "project")
    )

    paths = resolve_paths({"HOME": str(home)}, cwd)

    assert paths.project_dirs == (cwd / ".flex-cli" / "config",)


@pytest.mark.skipif(
    sys.platform == "win32" or os.geteuid() == 0,
    reason="needs POSIX permissions that apply to the user",
)
def test_an_unreadable_flex_cli_directory_is_not_a_project(home: Path) -> None:
    cwd = home / "project"
    make_project(cwd)
    (cwd / ".flex-cli").chmod(0)
    try:
        paths = resolve_paths({"HOME": str(home)}, cwd)
    finally:
        (cwd / ".flex-cli").chmod(0o700)

    assert paths.project_dirs == ()


def test_ensure_dir_creates_the_directory_and_its_parents(tmp_path: Path) -> None:
    path = tmp_path / "state" / "flex-cli" / "log"

    assert ensure_dir(path) == path
    assert path.is_dir()


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX permissions")
def test_ensure_dir_makes_a_new_directory_private(tmp_path: Path) -> None:
    path = ensure_dir(tmp_path / "log")

    assert stat.S_IMODE(path.stat().st_mode) & 0o077 == 0


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX permissions")
def test_ensure_dir_keeps_an_existing_directory(tmp_path: Path) -> None:
    path = tmp_path / "log"
    path.mkdir()
    path.chmod(0o755)
    (path / "flex-cli.log").write_text("kept", encoding="utf-8")

    assert ensure_dir(path) == path
    assert stat.S_IMODE(path.stat().st_mode) == 0o755
    assert (path / "flex-cli.log").read_text(encoding="utf-8") == "kept"


def test_ensure_dir_fails_when_a_file_has_the_path(tmp_path: Path) -> None:
    path = tmp_path / "log"
    path.write_text("", encoding="utf-8")

    with pytest.raises(FileExistsError):
        ensure_dir(path)
