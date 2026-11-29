import subprocess
from pathlib import Path
from unittest.mock import Mock

import pytest

from lcli.tools.git import Git


def _git(tmp_path: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603, S607 -- Executes fixed Git argv in a temporary repository.
        ["git", *arguments],  # noqa: S607
        cwd=tmp_path,
        check=True,
        capture_output=True,
        text=True,
    )


def test_commit_message_is_passed_as_a_literal_argument(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "config", "user.name", "Test")
    _git(tmp_path, "config", "user.email", "test@example.invalid")
    (tmp_path / "tracked").write_text("content", encoding="utf-8")
    _git(tmp_path, "add", "tracked")
    monkeypatch.chdir(tmp_path)
    config = Mock()
    config.get.return_value = {}
    app = Mock()
    app.get_config_object.return_value = config
    git = Git(app)
    message = 'literal"; touch injected #'

    git.commit(message)

    assert not (tmp_path / "injected").exists()
    assert _git(tmp_path, "log", "-1", "--format=%s").stdout.strip() == message
