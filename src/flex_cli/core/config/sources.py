"""Find the configuration files of ADR-0010, in the order in which they merge.

`discover` lists the files of four layers of ADR-0010 rule 2, lowest priority
first, so that a later file wins when they merge:

- `system`: the directories of `Paths.system_config`;
- `user`: the legacy `~/.config/.lcli`, then `Paths.user_config`;
- `project`: `Paths.project_dirs`, from the outermost, with the legacy
  `<cwd>/.lcli` right before the cwd's own directory;
- `extra`: the directories in `FLEX_CLI_CONFIG_PATH`, separated by `os.pathsep`
  (`:` on POSIX), then `extra_dirs`.

The built-in layer and the directories of package plugins aren't locations of
`Paths`: the loader and the plugin registry add them. The environment and the
command line give settings only.

A configuration directory adds, in this order (rules 1, 3 and 7):

1. the directories that its root file lists in `include:`, in list order;
2. the subdirectories of its `plugins/` directory, by name;
3. the `*.yaml` and `*.yml` files below its `commands/` directory, at any depth,
   by relative path, compared name by name (`a/b.yaml` comes before `a-b.yaml`);
4. its root file: `config.yaml`, or `commands.yml` in the two legacy directories.

Included and plugin directories are configuration directories of the layer of the
directory that includes them, so they add their own includes and plugins first. A
directory that is included twice is added twice. An include is relative to the
including directory, and an entry of `FLEX_CLI_CONFIG_PATH` or `extra_dirs` to the
cwd; a `~` at the start is the home directory.

Discovery stats directories and files, lists directories with `os.scandir`, and
reads no file but the root files, through the caller's `read_root`. Below
`commands/` and `plugins/`, names that start with a dot are ignored, and symbolic
links to directories are followed in `plugins/` only: `**` globs don't follow them.
Discovery creates nothing.
"""

import os
import stat
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, NamedTuple, TypeAlias

from ..errors import ConfigurationError
from ..paths import Paths
from .yaml import ConfigurationWarning, KeyPath, load_yaml

RootReader: TypeAlias = Callable[[Path], Mapping[Any, Any]]
"""Reads a root file and returns its values.

`discover` uses `include`, a list of directories, and `root`. The loader passes a
function that parses and validates the file. Its `ConfigurationError` goes through
`discover`; an `OSError` skips the file.
"""

_CONFIG_PATH = "FLEX_CLI_CONFIG_PATH"
_ROOT_FILE = "config.yaml"
_LEGACY_ROOT_FILE = "commands.yml"
_COMMAND_SUFFIXES = (".yaml", ".yml")
# The layers whose configuration directories the current user or root must own.
_OWNED_LAYERS = frozenset({"project", "extra"})


@dataclass(frozen=True)
class ConfigFile:
    """A configuration file to merge.

    Attributes:
        path: The file.
        layer: The name of its layer (ADR-0010 rule 2): `system`, `user`,
            `project` or `extra`.
        directory: The configuration directory that the file belongs to: the
            directory of the root file or of the `commands/` directory.
        size: Its size in bytes, from `os.stat`.
        mtime_ns: Its modification time in nanoseconds, from `os.stat`.
    """

    path: Path
    layer: str
    directory: Path
    size: int
    mtime_ns: int


@dataclass(frozen=True)
class SkippedSource:
    """A file or directory that discovery skipped, and why."""

    path: Path
    reason: str


@dataclass(frozen=True)
class Discovery:
    """What `discover` found.

    Attributes:
        files: The configuration files in merge order: a later file wins.
        skipped: The skipped files and directories, in the order found.
        warnings: The warnings, in the order found, each once: skipped sources,
            missing included or extra directories, and legacy directories.
    """

    files: tuple[ConfigFile, ...]
    skipped: tuple[SkippedSource, ...]
    warnings: tuple[ConfigurationWarning, ...]


def discover(
    paths: Paths,
    *,
    environ: Mapping[str, str],
    extra_dirs: Sequence[Path],
    read_root: RootReader,
) -> Discovery:
    """List the configuration files of the system, user, project and extra layers.

    `environ` gives `FLEX_CLI_CONFIG_PATH`, and `extra_dirs` are the directories of
    the `--config-dir` options, in the given order. `read_root` reads each root
    file at most once.

    - Each of the two legacy directories gets one deprecation warning (ADR-0009
      C-01) when it holds a root file, `commands/` or `plugins/`.
    - Going up from the cwd, the project walk stops at the directory whose root
      file sets `root: true`, and reads no root file above it. `root` means
      nothing in other directories.
    - A missing included directory, and a missing directory of
      `FLEX_CLI_CONFIG_PATH` or `extra_dirs`, give a warning. Other missing
      directories are ignored.
    - On POSIX, files and directories that every user can write to are skipped
      with a warning (rule 10). So are the configuration directories of the project
      and extra layers, included ones too, that a user other than the current user
      or root owns. A file or directory that can't be read is skipped the same way.

    Raises `ConfigurationError`, naming the root file, the line and the `include`
    key, when an include closes a cycle or `include` isn't a list of paths, and
    lets the `ConfigurationError` of `read_root` through. A cycle through a
    `plugins/` subdirectory has no line to name: the subdirectory is skipped.
    """
    return _Discoverer(paths, read_root).run(environ, extra_dirs)


class _Directory(NamedTuple):
    """A configuration directory that exists and isn't skipped."""

    path: Path
    layer: str
    identity: tuple[int, int]  # st_dev and st_ino: the directory however it's named
    names: frozenset[str]  # The names in the directory.
    root: ConfigFile | None
    values: Mapping[Any, Any]  # The values of the root file; empty without one.


class _Missing(NamedTuple):
    """A directory that doesn't exist: `does not exist` or `is not a directory`."""

    reason: str


# A configuration directory, a missing one, or None for a skipped one.
_Found: TypeAlias = _Directory | _Missing | None


class _Discoverer:
    """The state of one `discover` call."""

    def __init__(self, paths: Paths, read_root: RootReader) -> None:
        self._paths = paths
        self._read_root = read_root
        # Without POSIX permissions, rule 10 checks nothing.
        self._uid = None if sys.platform == "win32" else os.geteuid()
        self._root_values: dict[Path, Mapping[Any, Any] | None] = {}
        self._files: list[ConfigFile] = []
        self._skipped: list[SkippedSource] = []
        self._warnings: list[ConfigurationWarning] = []

    def run(self, environ: Mapping[str, str], extra_dirs: Sequence[Path]) -> Discovery:
        paths = self._paths
        for directory in paths.system_config:
            self._add(self._directory(directory, "system"))
        self._add(
            self._directory(
                paths.legacy_user_config, "user", replacement=paths.user_config
            )
        )
        self._add(self._directory(paths.user_config, "user"))
        for found in self._project_directories():
            self._add(found)
        for directory in self._extra_directories(environ, extra_dirs):
            found = self._directory(directory, "extra")
            if isinstance(found, _Missing):
                self._warn(f"configuration directory {found.reason}", directory)
            self._add(found)
        # A directory added twice repeats its skips and warnings: keep the first.
        return Discovery(
            tuple(self._files),
            tuple(dict.fromkeys(self._skipped)),
            tuple(dict.fromkeys(self._warnings)),
        )

    def _add(self, found: _Found) -> None:
        if isinstance(found, _Directory):
            self._expand(found, ())

    def _project_directories(self) -> list[_Found]:
        """The project directories in merge order, up to the one with `root: true`.

        Reads the root files from the cwd up, so that none above that one is read.
        """
        paths = self._paths
        own = paths.cwd / ".flex-cli" / "config"
        outer = list(paths.project_dirs)
        cwd_level = [
            self._directory(paths.legacy_project_config, "project", replacement=own)
        ]
        if outer and outer[-1] == own:
            cwd_level.append(self._directory(outer.pop(), "project"))
        levels = [cwd_level]
        while outer and not _sets_root(levels[-1]):
            levels.append([self._directory(outer.pop(), "project")])
        return [found for level in reversed(levels) for found in level]

    def _extra_directories(
        self, environ: Mapping[str, str], extra_dirs: Sequence[Path]
    ) -> list[Path]:
        entries = [
            entry for entry in environ.get(_CONFIG_PATH, "").split(os.pathsep) if entry
        ]
        entries += [os.fspath(directory) for directory in extra_dirs]
        return [self._resolve(entry, self._paths.cwd) for entry in entries]

    # Configuration directories

    def _directory(
        self, path: Path, layer: str, *, replacement: Path | None = None
    ) -> _Found:
        """Check and list the configuration directory `path`, and read its root file.

        `replacement` makes `path` a legacy directory and names its successor.
        """
        try:
            status = os.stat(path)
        except (FileNotFoundError, NotADirectoryError):
            return _Missing("does not exist")
        except OSError as error:
            self._skip(path, _unreadable(error))
            return None
        if not stat.S_ISDIR(status.st_mode):
            return _Missing("is not a directory")
        reason = self._unsafe(status, owner_checked=layer in _OWNED_LAYERS)
        if reason is not None:
            self._skip(path, reason)
            return None
        try:
            with os.scandir(path) as iterator:
                names = frozenset(entry.name for entry in iterator)
        except OSError as error:
            self._skip(path, _unreadable(error))
            return None
        root_name = _ROOT_FILE if replacement is None else _LEGACY_ROOT_FILE
        if replacement is not None and names & {root_name, "commands", "plugins"}:
            self._warn(
                f"deprecated configuration directory, use {replacement} instead", path
            )
        root: ConfigFile | None = None
        values: Mapping[Any, Any] = {}
        if root_name in names:
            root, values = self._root_file(path / root_name, path, layer)
        identity = (status.st_dev, status.st_ino)
        return _Directory(path, layer, identity, names, root, values)

    def _root_file(
        self, path: Path, directory: Path, layer: str
    ) -> tuple[ConfigFile | None, Mapping[Any, Any]]:
        found = self._file(path, directory, layer)
        if found is None:
            return None, {}
        if path not in self._root_values:
            try:
                self._root_values[path] = self._read_root(path)
            except OSError as error:
                self._root_values[path] = None
                self._skip(path, _unreadable(error))
        values = self._root_values[path]
        if values is None:
            return None, {}
        return found, values

    def _expand(self, directory: _Directory, stack: tuple[_Directory, ...]) -> None:
        """Add the files of `directory`, after the directories that it includes.

        `stack` holds the directories that include `directory`, outermost first.
        """
        stack = (*stack, directory)
        if directory.root is not None:
            self._add_includes(directory, directory.root.path, stack)
        if "plugins" in directory.names:
            for entry in self._entries(directory.path / "plugins"):
                if entry.is_dir(follow_symlinks=False) or entry.is_symlink():
                    self._add_plugin(Path(entry.path), directory, stack)
        if "commands" in directory.names:
            self._add_command_files(directory.path / "commands", directory)
        if directory.root is not None:
            self._files.append(directory.root)

    def _add_includes(
        self, directory: _Directory, root_file: Path, stack: tuple[_Directory, ...]
    ) -> None:
        value = directory.values.get("include")
        if value is None:
            return
        if not isinstance(value, list):
            raise _include_error(
                "must be a list of directory paths", root_file, ("include",)
            )
        for index, entry in enumerate(value):
            if not isinstance(entry, str):
                raise _include_error(
                    "must be a list of directory paths", root_file, ("include", index)
                )
            target = self._resolve(entry, directory.path)
            found = self._directory(target, directory.layer)
            if isinstance(found, _Missing):
                self._warn(f"included directory {target} {found.reason}", root_file)
            elif found is not None:
                cycle = _cycle(found, stack)
                if cycle is not None:
                    raise _include_error(
                        f"the includes form a cycle: {cycle}",
                        root_file,
                        ("include", index),
                    )
                self._expand(found, stack)

    def _add_plugin(
        self, path: Path, including: _Directory, stack: tuple[_Directory, ...]
    ) -> None:
        found = self._directory(path, including.layer)
        if not isinstance(found, _Directory):  # Skipped, or a link to no directory.
            return
        cycle = _cycle(found, stack)
        if cycle is None:
            self._expand(found, stack)
        else:
            self._skip(path, f"the includes form a cycle: {cycle}")

    # Files

    def _add_command_files(self, folder: Path, directory: _Directory) -> None:
        for entry in self._entries(folder):
            path = Path(entry.path)
            if entry.is_dir(follow_symlinks=False):
                self._add_command_files(path, directory)
            elif entry.name.endswith(_COMMAND_SUFFIXES):
                found = self._file(path, directory.path, directory.layer)
                if found is not None:
                    self._files.append(found)

    def _entries(self, folder: Path) -> list[os.DirEntry[str]]:
        """The entries of `folder` whose names don't start with a dot, by name.

        Empty when `folder` doesn't exist, isn't a directory, or is skipped.
        """
        try:
            status = os.stat(folder)
        except (FileNotFoundError, NotADirectoryError):
            return []
        except OSError as error:
            self._skip(folder, _unreadable(error))
            return []
        if not stat.S_ISDIR(status.st_mode):
            return []
        reason = self._unsafe(status, owner_checked=False)
        if reason is not None:
            self._skip(folder, reason)
            return []
        try:
            with os.scandir(folder) as iterator:
                entries = [
                    entry for entry in iterator if not entry.name.startswith(".")
                ]
        except OSError as error:
            self._skip(folder, _unreadable(error))
            return []
        return sorted(entries, key=lambda entry: entry.name)

    def _file(self, path: Path, directory: Path, layer: str) -> ConfigFile | None:
        """The regular file `path`; None when it doesn't exist or is skipped."""
        try:
            status = os.stat(path)
        except (FileNotFoundError, NotADirectoryError):
            return None
        except OSError as error:
            self._skip(path, _unreadable(error))
            return None
        if not stat.S_ISREG(status.st_mode):
            return None
        reason = self._unsafe(status, owner_checked=False)
        if reason is not None:
            self._skip(path, reason)
            return None
        return ConfigFile(path, layer, directory, status.st_size, status.st_mtime_ns)

    # Checks and reports

    def _unsafe(self, status: os.stat_result, *, owner_checked: bool) -> str | None:
        """Why rule 10 skips the file or directory with `status`, or None."""
        if self._uid is None:
            return None
        if status.st_mode & stat.S_IWOTH:
            return "writable by every user"
        if owner_checked and status.st_uid not in (self._uid, 0):
            return f"owned by another user (uid {status.st_uid})"
        return None

    def _resolve(self, entry: str, base: Path) -> Path:
        """The directory that `entry` names, relative to `base`, with `~` expanded."""
        path = Path(entry)
        if path.parts and path.parts[0] == "~":
            path = self._paths.home.joinpath(*path.parts[1:])
        return Path(os.path.normpath(base / path))

    def _skip(self, path: Path, reason: str) -> None:
        self._skipped.append(SkippedSource(path, reason))
        self._warn(f"skipped: {reason}", path)

    def _warn(self, message: str, file: Path) -> None:
        self._warnings.append(ConfigurationWarning(message, file=file))


def _sets_root(level: Sequence[_Found]) -> bool:
    return any(
        isinstance(found, _Directory) and found.values.get("root") is True
        for found in level
    )


def _cycle(found: _Directory, stack: Sequence[_Directory]) -> str | None:
    """The cycle that adding `found` to `stack` closes, as `a -> b -> a`, or None."""
    identities = [directory.identity for directory in stack]
    if found.identity not in identities:
        return None
    start = identities.index(found.identity)
    return " -> ".join(str(directory.path) for directory in (*stack[start:], found))


def _include_error(message: str, file: Path, key_path: KeyPath) -> ConfigurationError:
    """A `ConfigurationError` about the `include` key of the root file `file`."""
    return ConfigurationError(
        message, file=file, line=_line_of(file, key_path), key_path="include"
    )


def _line_of(file: Path, key_path: KeyPath) -> int:
    """The line of `key_path`, or of the nearest key above it, in the YAML `file`.

    Parses `file` again, for an error only, because `read_root` gives no
    positions. Gives 1 when the file can't be parsed or has no such key.
    """
    try:
        positions = load_yaml(file).positions
    except (ConfigurationError, OSError):
        return 1
    for end in range(len(key_path), 0, -1):
        position = positions.get(key_path[:end])
        if position is not None:
            return position.line
    return 1


def _unreadable(error: OSError) -> str:
    return f"can't be read: {error.strerror or error}"
