"""Validate release tags and expose release metadata to GitHub Actions."""

import os
import sys
import tomllib
from pathlib import Path

from packaging.version import InvalidVersion, Version


def read_project_version() -> str:
    project_file = Path(__file__).resolve().parents[1] / "pyproject.toml"
    with project_file.open("rb") as stream:
        return tomllib.load(stream)["project"]["version"]


def validate_release_tag(tag: str, project_version: str) -> Version:
    if not tag.startswith("v"):
        raise ValueError("release tag must start with 'v'")

    raw_version = tag[1:]
    if not raw_version or raw_version != raw_version.strip():
        raise ValueError("release tag must contain a canonical PEP 440 version")

    try:
        version = Version(raw_version)
    except InvalidVersion as error:
        raise ValueError(f"invalid PEP 440 release tag: {tag!r}") from error

    if str(version) != raw_version:
        raise ValueError("release tag must contain a canonical PEP 440 version")
    if version != Version(project_version):
        raise ValueError(
            f"release tag version {version} does not match project version "
            f"{project_version}"
        )
    return version


def main() -> int:
    tag = os.environ.get("RELEASE_TAG", "")
    if not tag:
        print("RELEASE_TAG must be set", file=sys.stderr)
        return 2

    try:
        version = validate_release_tag(tag, read_project_version())
    except ValueError as error:
        print(f"Release tag validation failed: {error}", file=sys.stderr)
        return 1

    prerelease = version.is_prerelease
    print(f"Validated {tag} (prerelease={str(prerelease).lower()})")

    output_path = os.environ.get("GITHUB_OUTPUT")
    if output_path:
        with Path(output_path).open("a", encoding="utf-8") as output:
            output.write(f"version={version}\n")
            output.write(f"prerelease={str(prerelease).lower()}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
