import tomllib
from pathlib import Path

import flex_cli
import lcli


def test_package_versions_match() -> None:
    project_root = Path(__file__).resolve().parents[3]
    pyproject = tomllib.loads((project_root / "pyproject.toml").read_text())
    poetry_version = pyproject["tool"]["poetry"]["version"]

    versions = {flex_cli.__version__, lcli.__version__, poetry_version}
    if len(versions) != 1:
        raise AssertionError(f"Package versions differ: {versions}")
