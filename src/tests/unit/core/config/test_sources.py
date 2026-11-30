"""Tests of flex_cli.core.config.sources: ADR-0010 rules 1 to 3, 7 and 10.

Each test builds its directories below tmp_path and points HOME, XDG_CONFIG_HOME and
XDG_CONFIG_DIRS there, so `discover` sees no real configuration directory.
"""

import dataclasses
import os
import sys
import textwrap
from collections.abc import Hashable, Mapping, Sequence
from pathlib import Path, PurePosixPath
from typing import Any

import pytest

from flex_cli.core.config.sources import (
    ConfigFile,
    Discovery,
    RootReader,
    SkippedSource,
    discover,
)
from flex_cli.core.config.yaml import ConfigurationWarning, load_yaml
from flex_cli.core.errors import ConfigurationError
from flex_cli.core.paths import resolve_paths

pytestmark = pytest.mark.unit

posix = pytest.mark.skipif(sys.platform == "win32", reason="POSIX permissions")
as_user = pytest.mark.skipif(
    sys.platform == "win32" or os.geteuid() == 0,
    reason="needs POSIX permissions and ownership that apply to the user",
)


@pytest.fixture
def home(tmp_path: Path) -> Path:
    home = tmp_path / "home"
    home.mkdir()
    return home


@pytest.fixture
def environ(tmp_path: Path, home: Path) -> dict[str, str]:
    return {
        "HOME": str(home),
        "XDG_CONFIG_HOME": str(home / ".config"),
        "XDG_CONFIG_DIRS": str(tmp_path / "etc" / "xdg"),
    }


@pytest.fixture
def user(home: Path) -> Path:
    """The user configuration directory of `environ`."""
    return home / ".config" / "flex-cli"


@pytest.fixture
def cwd(home: Path) -> Path:
    """A cwd without project directories."""
    cwd = home / "work"
    cwd.mkdir()
    return cwd


@pytest.fixture
def other_user(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> int:
    """Make the current user another user than the owner of tmp_path; return the owner.

    The tests that use it skip when they run as root: root would own tmp_path, and
    rule 10 accepts what root owns.
    """
    owner = os.stat(tmp_path).st_uid
    monkeypatch.setattr(os, "geteuid", lambda: owner + 1)
    return owner


def write(path: Path, text: str = "version: 2\n") -> Path:
    """Write the dedented `text` to `path`, creating its directory; return `path`."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(text), encoding="utf-8")
    return path


def read_yaml(path: Path) -> Mapping[Hashable, Any]:
    return load_yaml(path).data


class RecordingReader:
    """A `read_root` that reads YAML and records the files it reads."""

    def __init__(self) -> None:
        self.files: list[Path] = []

    def __call__(self, path: Path) -> Mapping[Hashable, Any]:
        self.files.append(path)
        return load_yaml(path).data


def find(
    environ: Mapping[str, str],
    cwd: Path,
    *,
    extra_dirs: Sequence[Path] = (),
    read_root: RootReader = read_yaml,
) -> Discovery:
    """`discover` for the paths of `environ` and `cwd`, without /etc/flex-cli.

    resolve_paths always adds the real /etc/flex-cli, which the test can't control.
    """
    paths = resolve_paths(environ, cwd)
    system = tuple(
        path for path in paths.system_config if path != Path("/etc/flex-cli")
    )
    paths = dataclasses.replace(paths, system_config=system)
    return discover(paths, environ=environ, extra_dirs=extra_dirs, read_root=read_root)


def listing(discovery: Discovery, base: Path) -> list[tuple[str, str]]:
    """The layer and the path relative to `base` of each file, in merge order."""
    return [
        (file.layer, file.path.relative_to(base).as_posix()) for file in discovery.files
    ]


def file_paths(discovery: Discovery) -> list[Path]:
    return [file.path for file in discovery.files]


# The merge order (rules 1, 2, 3 and 7)


def test_the_merge_order_of_system_user_nested_projects_an_include_and_a_plugin(
    tmp_path: Path, home: Path, environ: dict[str, str], user: Path
) -> None:
    write(tmp_path / "etc/xdg/flex-cli/config.yaml")
    write(user / "commands/user.yaml")
    write(user / "config.yaml")
    repo = home / "repo"
    write(repo / ".flex-cli/config/commands/build.yml")
    write(repo / ".flex-cli/config/config.yaml", "include: [../../shared]\n")
    write(repo / "shared/commands/shared.yaml")
    write(repo / "shared/config.yaml")
    cwd = repo / "service"
    write(cwd / ".flex-cli/config/plugins/docker/commands/docker.yaml")
    write(cwd / ".flex-cli/config/plugins/docker/config.yaml")
    write(cwd / ".flex-cli/config/config.yaml")

    discovery = find(environ, cwd)

    assert listing(discovery, tmp_path) == [
        ("system", "etc/xdg/flex-cli/config.yaml"),
        ("user", "home/.config/flex-cli/commands/user.yaml"),
        ("user", "home/.config/flex-cli/config.yaml"),
        ("project", "home/repo/shared/commands/shared.yaml"),
        ("project", "home/repo/shared/config.yaml"),
        ("project", "home/repo/.flex-cli/config/commands/build.yml"),
        ("project", "home/repo/.flex-cli/config/config.yaml"),
        (
            "project",
            "home/repo/service/.flex-cli/config/plugins/docker/commands/docker.yaml",
        ),
        ("project", "home/repo/service/.flex-cli/config/plugins/docker/config.yaml"),
        ("project", "home/repo/service/.flex-cli/config/config.yaml"),
    ]
    assert discovery.skipped == ()
    assert discovery.warnings == ()


def test_command_files_merge_by_relative_path_before_the_root_file(
    environ: dict[str, str], user: Path, cwd: Path
) -> None:
    for name in [
        "config.yaml",
        "commands/b.yml",
        "commands/a.yaml",
        "commands/a-b.yaml",
        "commands/a/z.yaml",
        "commands/a/b/c.yml",
        "commands/B.yaml",
    ]:
        write(user / name)

    discovery = find(environ, cwd)

    commands = [
        "commands/B.yaml",
        "commands/a/b/c.yml",
        "commands/a/z.yaml",
        "commands/a-b.yaml",
        "commands/a.yaml",
        "commands/b.yml",
    ]
    assert listing(discovery, user) == [
        *(("user", name) for name in commands),
        ("user", "config.yaml"),
    ]
    assert commands == sorted(commands, key=PurePosixPath)


def test_other_files_and_names_that_start_with_a_dot_are_ignored(
    environ: dict[str, str], user: Path, cwd: Path
) -> None:
    write(user / "commands/up.yaml")
    write(user / "commands/README.md")
    write(user / "commands/up.yaml.orig")
    write(user / "commands/.up.yaml")
    write(user / "commands/._up.yaml")
    write(user / "commands/.git/config.yml")
    (user / "commands/empty.yaml").mkdir()
    write(user / "config.yml")
    write(user / "commands.yml")

    discovery = find(environ, cwd)

    assert listing(discovery, user) == [("user", "commands/up.yaml")]


@posix
def test_links_to_files_are_read_and_links_to_directories_not_followed(
    tmp_path: Path, environ: dict[str, str], user: Path, cwd: Path
) -> None:
    shared = write(tmp_path / "shared/up.yaml", "version: 2\ncommands: {}\n")
    (user / "commands").mkdir(parents=True)
    (user / "commands/up.yaml").symlink_to(shared)
    (user / "commands/shared").symlink_to(shared.parent, target_is_directory=True)
    (user / "commands/gone.yaml").symlink_to(tmp_path / "missing.yaml")

    discovery = find(environ, cwd)

    assert listing(discovery, user) == [("user", "commands/up.yaml")]
    assert discovery.files[0].size == shared.stat().st_size
    assert discovery.skipped == ()


def test_a_config_file_has_its_directory_size_and_modification_time(
    environ: dict[str, str], user: Path, cwd: Path
) -> None:
    command = write(user / "commands/tools/up.yaml", "version: 2\ncommands: {}\n")
    root = write(user / "config.yaml")
    os.utime(command, ns=(1_700_000_000_123_456_789, 1_700_000_000_123_456_789))

    discovery = find(environ, cwd)

    assert discovery.files == (
        ConfigFile(
            path=command,
            layer="user",
            directory=user,
            size=24,
            mtime_ns=command.stat().st_mtime_ns,
        ),
        ConfigFile(
            path=root,
            layer="user",
            directory=user,
            size=11,
            mtime_ns=root.stat().st_mtime_ns,
        ),
    )
    assert discovery.files[0].mtime_ns // 1_000_000_000 == 1_700_000_000


@posix
def test_links_that_loop_are_skipped_as_unreadable(
    tmp_path: Path, environ: dict[str, str], user: Path, cwd: Path
) -> None:
    system_commands = tmp_path / "etc/xdg/flex-cli/commands"
    system_commands.parent.mkdir(parents=True)
    system_commands.symlink_to("commands")
    (user / "commands").mkdir(parents=True)
    (user / "commands/up.yaml").symlink_to("up.yaml")
    extra = tmp_path / "extra"
    extra.symlink_to("extra")

    discovery = find(environ, cwd, extra_dirs=[extra])

    assert discovery.files == ()
    reason = "can't be read: Too many levels of symbolic links"
    assert discovery.skipped == (
        SkippedSource(system_commands, reason),
        SkippedSource(user / "commands/up.yaml", reason),
        SkippedSource(extra, reason),
    )


@posix
def test_entries_of_another_type_than_expected_are_ignored(
    tmp_path: Path, environ: dict[str, str], user: Path, cwd: Path
) -> None:
    write(user / "commands")
    (user / "config.yaml").mkdir()
    system = tmp_path / "etc/xdg/flex-cli"
    (system / "commands").mkdir(parents=True)
    (system / "commands/linked.yaml").symlink_to(tmp_path, target_is_directory=True)
    (system / "plugins").symlink_to(tmp_path / "missing", target_is_directory=True)

    discovery = find(environ, cwd)

    assert discovery == Discovery(files=(), skipped=(), warnings=())


def test_discover_creates_nothing(
    tmp_path: Path, home: Path, environ: dict[str, str], user: Path
) -> None:
    write(user / "config.yaml", "include: [../../missing]\n")
    cwd = home / "repo"
    write(cwd / ".flex-cli/config/plugins/tools/config.yaml")
    before = sorted(tmp_path.rglob("*"))

    find(environ, cwd, extra_dirs=[tmp_path / "extra"])

    assert sorted(tmp_path.rglob("*")) == before


# The layers (rule 2)


def test_system_directories_come_in_the_order_of_paths(
    tmp_path: Path, home: Path, cwd: Path
) -> None:
    environ = {
        "HOME": str(home),
        "XDG_CONFIG_DIRS": f"{tmp_path / 'first'}:{tmp_path / 'second'}",
    }
    write(tmp_path / "first/flex-cli/config.yaml")
    write(tmp_path / "second/flex-cli/config.yaml")

    discovery = find(environ, cwd)

    assert listing(discovery, tmp_path) == [
        ("system", "second/flex-cli/config.yaml"),
        ("system", "first/flex-cli/config.yaml"),
    ]


def test_the_legacy_user_directory_comes_first_with_one_deprecation_warning(
    home: Path, environ: dict[str, str], user: Path, cwd: Path
) -> None:
    legacy = home / ".config/.lcli"
    write(legacy / "commands/one.yml")
    write(legacy / "commands/two.yml")
    write(legacy / "commands.yml")
    write(legacy / "config.yaml")
    write(user / "config.yaml")

    discovery = find(environ, cwd)

    assert listing(discovery, home / ".config") == [
        ("user", ".lcli/commands/one.yml"),
        ("user", ".lcli/commands/two.yml"),
        ("user", ".lcli/commands.yml"),
        ("user", "flex-cli/config.yaml"),
    ]
    assert discovery.warnings == (
        ConfigurationWarning(
            f"deprecated configuration directory, use {user} instead", file=legacy
        ),
    )


def test_a_legacy_directory_without_configuration_gives_no_warning(
    home: Path, environ: dict[str, str], cwd: Path
) -> None:
    write(home / ".config/.lcli/log/lcli.log", "")
    write(home / ".config/.lcli/cache", "")
    write(cwd / ".lcli/tool.py", "")

    discovery = find(environ, cwd)

    assert discovery == Discovery(files=(), skipped=(), warnings=())


def test_the_legacy_cwd_directory_comes_right_before_the_cwds_own_directory(
    home: Path, environ: dict[str, str]
) -> None:
    repo = home / "repo"
    write(repo / ".flex-cli/config/config.yaml")
    cwd = repo / "service"
    write(cwd / ".lcli/commands/up.yml")
    write(cwd / ".lcli/commands.yml")
    write(cwd / ".flex-cli/config/config.yaml")

    discovery = find(environ, cwd)

    assert listing(discovery, repo) == [
        ("project", ".flex-cli/config/config.yaml"),
        ("project", "service/.lcli/commands/up.yml"),
        ("project", "service/.lcli/commands.yml"),
        ("project", "service/.flex-cli/config/config.yaml"),
    ]
    assert discovery.warnings == (
        ConfigurationWarning(
            "deprecated configuration directory, "
            f"use {cwd / '.flex-cli/config'} instead",
            file=cwd / ".lcli",
        ),
    )


def test_without_its_own_directory_the_legacy_cwd_directory_comes_last(
    home: Path, environ: dict[str, str]
) -> None:
    repo = home / "repo"
    write(repo / ".flex-cli/config/config.yaml")
    cwd = repo / "service"
    write(cwd / ".lcli/commands.yml")

    discovery = find(environ, cwd)

    assert listing(discovery, repo) == [
        ("project", ".flex-cli/config/config.yaml"),
        ("project", "service/.lcli/commands.yml"),
    ]


def test_root_true_stops_the_project_walk_without_reading_above(
    home: Path, environ: dict[str, str]
) -> None:
    repo = home / "repo"
    outer = write(repo / ".flex-cli/config/config.yaml", "include: [\n")
    write(repo / ".flex-cli/config/commands/outer.yaml")
    write(repo / "app/.flex-cli/config/config.yaml", "root: true\n")
    cwd = repo / "app/service"
    write(cwd / ".flex-cli/config/config.yaml")
    reader = RecordingReader()

    discovery = find(environ, cwd, read_root=reader)

    assert listing(discovery, repo) == [
        ("project", "app/.flex-cli/config/config.yaml"),
        ("project", "app/service/.flex-cli/config/config.yaml"),
    ]
    assert outer not in reader.files


def test_root_true_in_the_cwd_keeps_the_legacy_cwd_directory(
    home: Path, environ: dict[str, str]
) -> None:
    repo = home / "repo"
    write(repo / ".flex-cli/config/config.yaml")
    cwd = repo / "service"
    write(cwd / ".lcli/commands.yml")
    write(cwd / ".flex-cli/config/config.yaml", "root: true\n")

    discovery = find(environ, cwd)

    assert listing(discovery, repo) == [
        ("project", "service/.lcli/commands.yml"),
        ("project", "service/.flex-cli/config/config.yaml"),
    ]


def test_root_true_stops_nothing_outside_the_project_directories(
    home: Path, environ: dict[str, str], user: Path
) -> None:
    write(user / "config.yaml", "root: true\n")
    repo = home / "repo"
    write(repo / ".flex-cli/config/config.yaml")
    cwd = repo / "service"
    write(cwd / ".flex-cli/config/config.yaml", "include: [team]\n")
    write(cwd / ".flex-cli/config/team/config.yaml", "root: true\n")
    write(cwd / ".flex-cli/config/plugins/tools/config.yaml", "root: true\n")

    discovery = find(environ, cwd)

    assert listing(discovery, home) == [
        ("user", ".config/flex-cli/config.yaml"),
        ("project", "repo/.flex-cli/config/config.yaml"),
        ("project", "repo/service/.flex-cli/config/team/config.yaml"),
        ("project", "repo/service/.flex-cli/config/plugins/tools/config.yaml"),
        ("project", "repo/service/.flex-cli/config/config.yaml"),
    ]


def test_extra_directories_come_last_the_environment_variable_first(
    tmp_path: Path, home: Path, environ: dict[str, str]
) -> None:
    cwd = home / "repo"
    write(cwd / ".flex-cli/config/config.yaml")
    for name in ["env-a", "env-b", "option-a", "option-b"]:
        write(tmp_path / name / "config.yaml")
    environ["FLEX_CLI_CONFIG_PATH"] = os.pathsep.join(
        [str(tmp_path / "env-b"), "", str(tmp_path / "env-a"), ""]
    )

    discovery = find(
        environ, cwd, extra_dirs=[tmp_path / "option-b", tmp_path / "option-a"]
    )

    assert listing(discovery, tmp_path) == [
        ("project", "home/repo/.flex-cli/config/config.yaml"),
        ("extra", "env-b/config.yaml"),
        ("extra", "env-a/config.yaml"),
        ("extra", "option-b/config.yaml"),
        ("extra", "option-a/config.yaml"),
    ]
    assert discovery.warnings == ()


def test_extra_directories_are_relative_to_the_cwd_with_a_tilde_for_home(
    home: Path, environ: dict[str, str], cwd: Path
) -> None:
    write(cwd / "env/config.yaml")
    write(home / "tilde/config.yaml")
    write(cwd / "option/config.yaml")
    environ["FLEX_CLI_CONFIG_PATH"] = os.pathsep.join(["env", "~/tilde"])

    discovery = find(environ, cwd, extra_dirs=[Path("option/../option")])

    assert file_paths(discovery) == [
        cwd / "env/config.yaml",
        home / "tilde/config.yaml",
        cwd / "option/config.yaml",
    ]


def test_a_missing_extra_directory_is_a_warning(
    tmp_path: Path, environ: dict[str, str], cwd: Path
) -> None:
    write(tmp_path / "notes.txt")
    environ["FLEX_CLI_CONFIG_PATH"] = str(tmp_path / "missing")

    discovery = find(environ, cwd, extra_dirs=[tmp_path / "notes.txt"])

    assert discovery.files == ()
    assert discovery.warnings == (
        ConfigurationWarning(
            "configuration directory does not exist", file=tmp_path / "missing"
        ),
        ConfigurationWarning(
            "configuration directory is not a directory", file=tmp_path / "notes.txt"
        ),
    )


# Includes (rule 3)


def test_included_directories_come_right_before_the_including_directory(
    tmp_path: Path, home: Path, environ: dict[str, str], user: Path, cwd: Path
) -> None:
    write(user / "config.yaml", f"include: [team, ~/shared, {tmp_path / 'other'}]\n")
    write(user / "commands/user.yaml")
    write(user / "team/config.yaml")
    write(home / "shared/commands/shared.yaml")
    write(tmp_path / "other/config.yaml")

    discovery = find(environ, cwd)

    assert [(file.layer, file.path, file.directory) for file in discovery.files] == [
        ("user", user / "team/config.yaml", user / "team"),
        ("user", home / "shared/commands/shared.yaml", home / "shared"),
        ("user", tmp_path / "other/config.yaml", tmp_path / "other"),
        ("user", user / "commands/user.yaml", user),
        ("user", user / "config.yaml", user),
    ]


def test_includes_nest(
    home: Path, environ: dict[str, str], user: Path, cwd: Path
) -> None:
    write(user / "config.yaml", "include: [../../a]\n")
    write(home / "a/config.yaml", "include: [../b]\n")
    write(home / "b/config.yaml")

    discovery = find(environ, cwd)

    assert file_paths(discovery) == [
        home / "b/config.yaml",
        home / "a/config.yaml",
        user / "config.yaml",
    ]


def test_a_directory_included_twice_is_added_twice_and_read_once(
    home: Path, environ: dict[str, str], user: Path, cwd: Path
) -> None:
    write(user / "config.yaml", "include: [../../a, ../../b]\n")
    write(home / "a/config.yaml", "include: [../shared]\n")
    write(home / "b/config.yaml", "include: [../shared]\n")
    shared = write(home / "shared/config.yaml", "include: [missing]\n")
    reader = RecordingReader()

    discovery = find(environ, cwd, read_root=reader)

    assert listing(discovery, home) == [
        ("user", "shared/config.yaml"),
        ("user", "a/config.yaml"),
        ("user", "shared/config.yaml"),
        ("user", "b/config.yaml"),
        ("user", ".config/flex-cli/config.yaml"),
    ]
    assert reader.files == [
        user / "config.yaml",
        home / "a/config.yaml",
        shared,
        home / "b/config.yaml",
    ]
    assert discovery.warnings == (
        ConfigurationWarning(
            f"included directory {home / 'shared/missing'} does not exist", file=shared
        ),
    )


def test_a_missing_included_directory_is_a_warning(
    environ: dict[str, str], user: Path, cwd: Path
) -> None:
    root = write(user / "config.yaml", "include: [missing, notes.txt, team]\n")
    write(user / "notes.txt")
    write(user / "team/config.yaml")

    discovery = find(environ, cwd)

    assert file_paths(discovery) == [user / "team/config.yaml", root]
    assert discovery.warnings == (
        ConfigurationWarning(
            f"included directory {user / 'missing'} does not exist", file=root
        ),
        ConfigurationWarning(
            f"included directory {user / 'notes.txt'} is not a directory", file=root
        ),
    )


def test_an_include_cycle_is_an_error_at_the_include_that_closes_it(
    home: Path, environ: dict[str, str], user: Path, cwd: Path
) -> None:
    write(user / "config.yaml", "include: [../../team]\n")
    team = write(
        home / "team/config.yaml",
        """\
        version: 2
        include:
          - ../other
          - ../.config/flex-cli
        """,
    )

    with pytest.raises(ConfigurationError) as raised:
        find(environ, cwd)

    error = raised.value
    assert (error.file, error.line, error.key_path) == (team, 4, "include")
    assert str(error) == (
        f"{team}:4: include: the includes form a cycle: "
        f"{user} -> {home / 'team'} -> {user}"
    )


def test_a_directory_that_includes_itself_is_an_error(
    environ: dict[str, str], user: Path, cwd: Path
) -> None:
    root = write(user / "config.yaml", "version: 2\ninclude: [.]\n")

    with pytest.raises(ConfigurationError) as raised:
        find(environ, cwd)

    assert str(raised.value) == (
        f"{root}:2: include: the includes form a cycle: {user} -> {user}"
    )


@posix
def test_a_cycle_through_a_symbolic_link_is_an_error(
    home: Path, environ: dict[str, str], user: Path, cwd: Path
) -> None:
    root = write(user / "config.yaml", "include: [../../alias]\n")
    (home / "alias").symlink_to(user, target_is_directory=True)

    with pytest.raises(ConfigurationError) as raised:
        find(environ, cwd)

    assert str(raised.value) == (
        f"{root}:1: include: the includes form a cycle: {user} -> {home / 'alias'}"
    )


@pytest.mark.parametrize(
    ("text", "line"),
    [
        pytest.param("include: ../team\n", 1, id="a-string"),
        pytest.param("include:\n  - team\n  - 42\n", 3, id="an-item-that-is-no-string"),
    ],
)
def test_include_must_be_a_list_of_paths(
    environ: dict[str, str], user: Path, cwd: Path, text: str, line: int
) -> None:
    root = write(user / "config.yaml", text)

    with pytest.raises(ConfigurationError) as raised:
        find(environ, cwd)

    assert str(raised.value) == (
        f"{root}:{line}: include: must be a list of directory paths"
    )


@pytest.mark.parametrize(
    "text",
    [
        pytest.param("version: 2\n", id="no-include-key"),
        pytest.param("include: [\n", id="invalid-yaml"),
    ],
)
def test_an_include_error_without_a_position_names_line_1(
    environ: dict[str, str], user: Path, cwd: Path, text: str
) -> None:
    root = write(user / "config.yaml", text)

    with pytest.raises(ConfigurationError) as raised:
        find(environ, cwd, read_root=lambda path: {"include": ["."]})

    assert (raised.value.file, raised.value.line) == (root, 1)


# Directory plugins (rule 7)


def test_plugins_come_before_their_parent_after_its_includes_by_name(
    home: Path, environ: dict[str, str], user: Path, cwd: Path
) -> None:
    write(user / "config.yaml", "include: [../../team]\n")
    write(home / "team/config.yaml")
    write(user / "plugins/b-tools/commands/b.yaml")
    write(user / "plugins/a-tools/config.yaml")
    write(user / "commands/user.yaml")

    discovery = find(environ, cwd)

    assert [(file.path, file.directory) for file in discovery.files] == [
        (home / "team/config.yaml", home / "team"),
        (user / "plugins/a-tools/config.yaml", user / "plugins/a-tools"),
        (user / "plugins/b-tools/commands/b.yaml", user / "plugins/b-tools"),
        (user / "commands/user.yaml", user),
        (user / "config.yaml", user),
    ]
    assert {file.layer for file in discovery.files} == {"user"}


def test_a_plugin_adds_its_own_includes_and_plugins_first(
    environ: dict[str, str], user: Path, cwd: Path
) -> None:
    tools = user / "plugins/tools"
    write(tools / "config.yaml", "include: [vendor]\n")
    write(tools / "vendor/config.yaml")
    write(tools / "plugins/nested/config.yaml")

    discovery = find(environ, cwd)

    assert listing(discovery, tools) == [
        ("user", "vendor/config.yaml"),
        ("user", "plugins/nested/config.yaml"),
        ("user", "config.yaml"),
    ]


def test_files_and_names_that_start_with_a_dot_in_plugins_are_ignored(
    environ: dict[str, str], user: Path, cwd: Path
) -> None:
    write(user / "plugins/README.md")
    write(user / "plugins/.disabled/config.yaml")
    write(user / "plugins/tools/config.yaml")

    discovery = find(environ, cwd)

    assert listing(discovery, user) == [("user", "plugins/tools/config.yaml")]


@posix
def test_links_in_plugins_are_followed(
    tmp_path: Path, environ: dict[str, str], user: Path, cwd: Path
) -> None:
    checkout = tmp_path / "checkout"
    write(checkout / "docker-tools/config.yaml")
    plugins = user / "plugins"
    plugins.mkdir(parents=True)
    (plugins / "docker-tools").symlink_to(
        checkout / "docker-tools", target_is_directory=True
    )
    (plugins / "gone").symlink_to(checkout / "gone", target_is_directory=True)
    (plugins / "file").symlink_to(checkout / "docker-tools/config.yaml")

    discovery = find(environ, cwd)

    assert listing(discovery, plugins) == [("user", "docker-tools/config.yaml")]
    assert discovery.warnings == ()


@posix
def test_a_plugin_that_leads_back_to_an_including_directory_is_skipped(
    environ: dict[str, str], user: Path, cwd: Path
) -> None:
    root = write(user / "config.yaml")
    (user / "plugins").mkdir()
    loop = user / "plugins/loop"
    loop.symlink_to(user, target_is_directory=True)

    discovery = find(environ, cwd)

    assert file_paths(discovery) == [root]
    reason = f"the includes form a cycle: {user} -> {loop}"
    assert discovery.skipped == (SkippedSource(loop, reason),)
    assert discovery.warnings == (
        ConfigurationWarning(f"skipped: {reason}", file=loop),
    )


# Root files


def test_read_root_reads_the_root_files_only(
    environ: dict[str, str], user: Path, cwd: Path
) -> None:
    root = write(user / "config.yaml")
    write(user / "commands/up.yaml")
    write(cwd / "elsewhere/config.yaml")
    reader = RecordingReader()

    find(environ, cwd, read_root=reader)

    assert reader.files == [root]


def test_an_error_of_read_root_goes_through(
    environ: dict[str, str], user: Path, cwd: Path
) -> None:
    root = write(user / "config.yaml", "include: [\n")

    with pytest.raises(ConfigurationError) as raised:
        find(environ, cwd)

    assert raised.value.file == root


def test_a_root_file_that_read_root_cannot_read_is_skipped(
    environ: dict[str, str], user: Path, cwd: Path
) -> None:
    root = write(user / "config.yaml", "include: [team]\n")
    write(user / "team/config.yaml")
    write(user / "commands/up.yaml")

    def read_root(path: Path) -> Mapping[Hashable, Any]:
        raise PermissionError(13, "Permission denied", str(path))

    discovery = find(environ, cwd, read_root=read_root)

    assert file_paths(discovery) == [user / "commands/up.yaml"]
    reason = "can't be read: Permission denied"
    assert discovery.skipped == (SkippedSource(root, reason),)
    assert discovery.warnings == (
        ConfigurationWarning(f"skipped: {reason}", file=root),
    )


# Ownership and permissions (rule 10)


@posix
def test_a_file_that_every_user_can_write_to_is_skipped(
    environ: dict[str, str], user: Path, cwd: Path
) -> None:
    write(user / "commands/safe.yaml")
    unsafe = write(user / "commands/unsafe.yaml")
    unsafe.chmod(0o666)
    root = write(user / "config.yaml")

    discovery = find(environ, cwd)

    assert file_paths(discovery) == [user / "commands/safe.yaml", root]
    assert discovery.skipped == (SkippedSource(unsafe, "writable by every user"),)
    assert discovery.warnings == (
        ConfigurationWarning("skipped: writable by every user", file=unsafe),
    )


@posix
def test_a_directory_that_every_user_can_write_to_is_skipped_with_its_files(
    environ: dict[str, str], user: Path, cwd: Path
) -> None:
    write(user / "commands/shared/up.yaml")
    write(user / "commands/shared/deep/down.yaml")
    write(user / "commands/up.yaml")
    (user / "commands/shared").chmod(0o777)

    discovery = find(environ, cwd)

    assert file_paths(discovery) == [user / "commands/up.yaml"]
    assert discovery.skipped == (
        SkippedSource(user / "commands/shared", "writable by every user"),
    )


@posix
def test_a_configuration_directory_that_every_user_can_write_to_is_skipped(
    tmp_path: Path, home: Path, environ: dict[str, str], cwd: Path
) -> None:
    system = tmp_path / "etc/xdg/flex-cli"
    write(system / "config.yaml", "include: [../../../home/team]\n")
    write(system / "commands/up.yaml")
    write(home / "team/config.yaml")
    system.chmod(0o757)

    discovery = find(environ, cwd)

    assert discovery.files == ()
    assert discovery.skipped == (SkippedSource(system, "writable by every user"),)


@posix
def test_a_root_file_that_every_user_can_write_to_is_skipped_with_its_keys(
    home: Path, environ: dict[str, str]
) -> None:
    repo = home / "repo"
    write(repo / ".flex-cli/config/config.yaml")
    cwd = repo / "service"
    root = write(cwd / ".flex-cli/config/config.yaml", "root: true\ninclude: [team]\n")
    write(cwd / ".flex-cli/config/team/config.yaml")
    root.chmod(0o646)
    reader = RecordingReader()

    discovery = find(environ, cwd, read_root=reader)

    assert file_paths(discovery) == [repo / ".flex-cli/config/config.yaml"]
    assert root not in reader.files
    assert discovery.skipped == (SkippedSource(root, "writable by every user"),)


@as_user
def test_project_and_extra_directories_of_another_user_are_skipped(
    tmp_path: Path, home: Path, environ: dict[str, str], other_user: int
) -> None:
    repo = home / "repo"
    write(repo / ".flex-cli/config/config.yaml")
    write(repo / ".lcli/commands.yml")
    write(tmp_path / "extra/config.yaml")

    discovery = find(environ, repo, extra_dirs=[tmp_path / "extra"])

    assert discovery.files == ()
    reason = f"owned by another user (uid {other_user})"
    assert discovery.skipped == (
        SkippedSource(repo / ".lcli", reason),
        SkippedSource(repo / ".flex-cli/config", reason),
        SkippedSource(tmp_path / "extra", reason),
    )
    assert discovery.warnings == tuple(
        ConfigurationWarning(f"skipped: {reason}", file=skipped.path)
        for skipped in discovery.skipped
    )


@as_user
def test_system_and_user_directories_of_another_user_are_read(
    tmp_path: Path,
    home: Path,
    environ: dict[str, str],
    user: Path,
    cwd: Path,
    other_user: int,
) -> None:
    write(tmp_path / "etc/xdg/flex-cli/config.yaml")
    write(user / "config.yaml", "include: [../../team]\n")
    write(home / "team/config.yaml")

    discovery = find(environ, cwd)

    assert listing(discovery, tmp_path) == [
        ("system", "etc/xdg/flex-cli/config.yaml"),
        ("user", "home/team/config.yaml"),
        ("user", "home/.config/flex-cli/config.yaml"),
    ]
    assert discovery.skipped == ()


@as_user
def test_an_extra_directory_that_root_owns_is_read(
    environ: dict[str, str], cwd: Path, other_user: int
) -> None:
    root_owned = Path("/")
    if os.stat(root_owned).st_uid != 0:
        pytest.skip("/ doesn't belong to root")

    discovery = find(environ, cwd, extra_dirs=[root_owned])

    assert root_owned not in [skipped.path for skipped in discovery.skipped]


@as_user
def test_a_directory_that_cannot_be_read_is_skipped(
    environ: dict[str, str], user: Path, cwd: Path
) -> None:
    write(user / "commands/private/up.yaml")
    write(user / "commands/public.yaml")
    private = user / "commands/private"
    private.chmod(0)
    try:
        discovery = find(environ, cwd)
    finally:
        private.chmod(0o700)

    assert file_paths(discovery) == [user / "commands/public.yaml"]
    assert discovery.skipped == (
        SkippedSource(private, "can't be read: Permission denied"),
    )


@as_user
def test_a_configuration_directory_that_cannot_be_read_is_skipped_once(
    environ: dict[str, str], user: Path, cwd: Path
) -> None:
    write(user / "config.yaml")
    write(user / "commands/up.yaml")
    user.chmod(0o300)
    try:
        discovery = find(environ, cwd)
    finally:
        user.chmod(0o700)

    assert discovery.files == ()
    assert discovery.skipped == (
        SkippedSource(user, "can't be read: Permission denied"),
    )


@posix
def test_without_posix_permissions_nothing_is_skipped(
    environ: dict[str, str],
    user: Path,
    cwd: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = write(user / "config.yaml")
    root.chmod(0o666)

    with monkeypatch.context() as patch:
        patch.setattr(sys, "platform", "win32")
        discovery = find(environ, cwd)

    assert file_paths(discovery) == [root]
    assert discovery.skipped == ()
