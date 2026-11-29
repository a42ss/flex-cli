from pathlib import Path

import pytest
from packaging.version import Version
from tools.release import main, validate_release_tag


def test_validate_release_tag_matches_project_version() -> None:
    assert validate_release_tag("v1.2.3", "1.2.3") == Version("1.2.3")


def test_validate_release_tag_rejects_mismatched_version() -> None:
    with pytest.raises(ValueError, match="does not match project version"):
        validate_release_tag("v1.2.4", "1.2.3")


@pytest.mark.parametrize("tag", ["1.2.3", "vv1.2.3", "vlatest", "v 1.2.3", "v1.2.3 "])
def test_validate_release_tag_rejects_malformed_tags(tag: str) -> None:
    with pytest.raises(ValueError):
        validate_release_tag(tag, "1.2.3")


@pytest.mark.parametrize(
    ("tag", "expected_prerelease"),
    [
        ("v1.2.3", False),
        ("v1.2.3rc1", True),
        ("v1.2.3.dev1", True),
    ],
)
def test_release_version_prerelease_detection(
    tag: str, expected_prerelease: bool
) -> None:
    assert validate_release_tag(tag, tag[1:]).is_prerelease is expected_prerelease


def test_main_rejects_invalid_tag_before_writing_workflow_outputs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    output = tmp_path / "github-output"
    output.write_text("", encoding="utf-8")
    monkeypatch.setenv("RELEASE_TAG", "v0.0.0")
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))

    assert main() == 1
    assert output.read_text(encoding="utf-8") == ""


def test_main_writes_workflow_outputs_for_a_valid_tag(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    output = tmp_path / "github-output"
    output.write_text("", encoding="utf-8")
    monkeypatch.setenv("RELEASE_TAG", "v0.3.7")
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))

    assert main() == 0
    assert output.read_text(encoding="utf-8") == "version=0.3.7\nprerelease=false\n"
