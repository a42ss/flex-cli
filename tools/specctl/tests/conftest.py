import shutil
from pathlib import Path

import pytest

from .helpers import REPO_ROOT, SpecRepo


@pytest.fixture
def spec_repo(tmp_path: Path) -> SpecRepo:
    (tmp_path / "docs/plans").mkdir(parents=True)
    (tmp_path / "docs/architecture/decisions").mkdir(parents=True)
    (tmp_path / "docs/specs.config.yaml").write_text(
        "approvers:\n  - alice\n", encoding="utf-8"
    )
    agents = tmp_path / ".github/agents"
    agents.mkdir(parents=True)
    (agents / "implementer.agent.md").write_text(
        "---\ndescription: test\n---\n", encoding="utf-8"
    )
    shutil.copytree(REPO_ROOT / "docs/templates", tmp_path / "docs/templates")
    return SpecRepo(tmp_path)
