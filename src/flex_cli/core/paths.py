"""Every location that flex-cli reads or writes (ADR-0008 and ADR-0010 rule 2).

This module is the only place that computes them. ``resolve_paths`` reads the
environment and looks for project configuration directories, but creates nothing.
Code that writes calls ``ensure_dir`` for the directory it needs.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import NamedTuple

_APP = "flex-cli"


@dataclass(frozen=True)
class Paths:
    """The locations for one environment and working directory.

    Only the project directories are known to exist.

    Attributes:
        home: The user's home directory.
        cwd: The working directory.
        user_config: User configuration, ``$XDG_CONFIG_HOME/flex-cli``.
        user_cache: User cache, ``$XDG_CACHE_HOME/flex-cli``.
        user_state: User state, ``$XDG_STATE_HOME/flex-cli``.
        log_dir: Log files, ``<user_state>/log``.
        config_cache_dir: The configuration cache, ``<user_cache>/config``.
        trust_file: The trusted directories, ``<user_state>/trust.json``.
        history_dir: The interactive-mode histories, ``<user_state>/history``.
        system_config: System configuration, lowest priority first: ``flex-cli`` in
            each ``$XDG_CONFIG_DIRS`` entry, last entry first, then ``/etc/flex-cli``.
        project_dirs: Each ``<dir>/.flex-cli/config`` directory, from the outermost
            ancestor of the cwd down to the cwd. ``$HOME`` and its ancestors are
            never included.
        project_root: The nearest ``<dir>`` of ``project_dirs``, or None.
        project_cache: ``<project_root>/.flex-cli/cache``, or None.
        legacy_user_config: ``~/.config/.lcli``.
        legacy_project_config: ``<cwd>/.lcli``.
        legacy_log_dir: ``~/.flex-cli/log``.

    On Windows, the user and system directories are the platformdirs defaults.
    """

    home: Path
    cwd: Path
    user_config: Path
    user_cache: Path
    user_state: Path
    log_dir: Path
    config_cache_dir: Path
    trust_file: Path
    history_dir: Path
    system_config: tuple[Path, ...]
    project_dirs: tuple[Path, ...]
    project_root: Path | None
    project_cache: Path | None
    legacy_user_config: Path
    legacy_project_config: Path
    legacy_log_dir: Path


class _BaseDirectories(NamedTuple):
    config: Path
    cache: Path
    state: Path
    system_config: tuple[Path, ...]


def resolve_paths(
    environ: Mapping[str, str], cwd: Path, *, platform: str = sys.platform
) -> Paths:
    """Compute every location for an environment and an absolute working directory.

    On Linux, macOS and the other POSIX systems, the user and system directories
    follow the XDG Base Directory specification: an ``XDG_*`` variable that is unset,
    empty or relative gets its default. On Windows (``platform == "win32"``), they
    are the platformdirs defaults. The home directory is ``$HOME`` if it is an
    absolute path, otherwise the one that ``Path.home()`` returns.

    Resolving creates nothing: it only looks for the project directories. A relative
    ``cwd`` is a programming error that raises ``ValueError``.
    """
    if not cwd.is_absolute():
        raise ValueError(f"cwd must be an absolute path, not {str(cwd)!r}")
    home = _absolute(environ.get("HOME", "")) or Path.home()
    if platform == "win32":
        base = _platformdirs_directories()
    else:
        base = _xdg_directories(environ, home)
    project_roots = _project_roots(cwd, home)
    project_root = project_roots[-1] if project_roots else None
    return Paths(
        home=home,
        cwd=cwd,
        user_config=base.config,
        user_cache=base.cache,
        user_state=base.state,
        log_dir=base.state / "log",
        config_cache_dir=base.cache / "config",
        trust_file=base.state / "trust.json",
        history_dir=base.state / "history",
        system_config=base.system_config,
        project_dirs=tuple(root / ".flex-cli" / "config" for root in project_roots),
        project_root=project_root,
        project_cache=(
            None if project_root is None else project_root / ".flex-cli" / "cache"
        ),
        legacy_user_config=home / ".config" / ".lcli",
        legacy_project_config=cwd / ".lcli",
        legacy_log_dir=home / ".flex-cli" / "log",
    )


def ensure_dir(path: Path) -> Path:
    """Create the directory ``path`` and its missing parents, and return ``path``.

    A new ``path`` gets mode 0o700, as the XDG Base Directory specification asks.
    Missing parents get the default mode, and an existing directory keeps its
    permissions.
    """
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    return path


def _absolute(value: str) -> Path | None:
    """Return the path in an environment value, or None if it is empty or relative."""
    path = Path(value)
    return path if path.is_absolute() else None


def _xdg_directories(environ: Mapping[str, str], home: Path) -> _BaseDirectories:
    def user_directory(name: str, default: Path) -> Path:
        return (_absolute(environ.get(name, "")) or default) / _APP

    config_dirs = [
        path
        for value in environ.get("XDG_CONFIG_DIRS", "").split(":")
        if (path := _absolute(value)) is not None
    ] or [Path("/etc/xdg")]
    return _BaseDirectories(
        config=user_directory("XDG_CONFIG_HOME", home / ".config"),
        cache=user_directory("XDG_CACHE_HOME", home / ".cache"),
        state=user_directory("XDG_STATE_HOME", home / ".local" / "state"),
        system_config=(
            *(directory / _APP for directory in reversed(config_dirs)),
            Path("/etc/flex-cli"),
        ),
    )


def _platformdirs_directories() -> _BaseDirectories:
    import platformdirs  # Only Windows needs it.

    return _BaseDirectories(
        config=Path(platformdirs.user_config_dir(_APP, appauthor=False)),
        cache=Path(platformdirs.user_cache_dir(_APP, appauthor=False)),
        state=Path(platformdirs.user_state_dir(_APP, appauthor=False)),
        system_config=(Path(platformdirs.site_config_dir(_APP, appauthor=False)),),
    )


def _project_roots(cwd: Path, home: Path) -> list[Path]:
    """Return the directories with a ``.flex-cli/config`` directory, outermost first.

    The walk goes from the cwd up to the file system root and skips ``home`` and its
    ancestors, also when symbolic links make them look different.
    """
    real_home = Path(os.path.realpath(home))
    skipped = {home, *home.parents, real_home, *real_home.parents}
    return [
        directory
        for directory in reversed((cwd, *cwd.parents))
        if directory not in skipped
        and Path(os.path.realpath(directory)) not in skipped
        # Path.is_dir() raises PermissionError for an unreadable directory before
        # Python 3.14; os.path.isdir() returns False on every version.
        and os.path.isdir(directory / ".flex-cli" / "config")
    ]
