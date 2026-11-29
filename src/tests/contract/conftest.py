"""Fixtures for the contract tests.

See "Contract tests" in docs/development/testing.md.
"""

import os
from collections.abc import Iterator
from pathlib import Path

import pytest

from .adapters import adapter  # noqa: F401 -- Makes the fixture available to every contract test.
from .harness import Cli, PtySessions, Workspace


@pytest.fixture
def workspace(isolated_home: Path, tmp_path: Path) -> Workspace:
    """A temporary home, project directory (work/, the cwd) and fake-executables dir.

    Methods: user_config(path, text), project_config(path, text),
    project_file(path, text, mode=None), fake_executable(name, stdout="", stderr="",
    exit_code=0, *, directory=None), calls() and env(). See harness.Workspace.
    """
    return Workspace(tmp_path, os.environ)


@pytest.fixture
def cli(workspace: Workspace) -> Cli:
    """Return ``cli(program, *args, input=None, env=None, cwd=None, timeout=60)``.

    It runs a console script of the virtual environment with workspace.env() and returns
    ``CliResult(returncode, stdout, stderr)``. See harness.Cli.
    """
    return Cli(workspace)


@pytest.fixture
def pty_session(workspace: Workspace) -> Iterator[PtySessions]:
    """Return ``start(program, *args, env=None, cwd=None)``, a pseudo-terminal session.

    The session is a context manager with send(line), expect(pattern, timeout=10) and
    close(). Sessions still running at the end of the test are killed. Skipped where
    the platform has no pseudo-terminals. See harness.PtySession.
    """
    pytest.importorskip("pty", reason="pseudo-terminals aren't available")
    sessions = PtySessions(workspace)
    yield sessions
    sessions.kill_all()
