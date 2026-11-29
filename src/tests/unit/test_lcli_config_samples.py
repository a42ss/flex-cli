from pathlib import Path

import pytest

import lcli
from lcli.config import ConfigValidationError, YamlConfigReader

pytestmark = pytest.mark.unit

CONFIG_DIR = Path(lcli.__file__).parent / "config"
SAMPLES_DIR = CONFIG_DIR / "samples" / "commands"
SCHEMA_FILE = CONFIG_DIR / "schema" / "commands.json"


def _invalid_today(error: str) -> pytest.MarkDecorator:
    return pytest.mark.xfail(
        raises=ConfigValidationError, strict=True, reason=f"Invalid sample: {error}"
    )


SAMPLES = [
    pytest.param("calculator.yml"),
    pytest.param("git.yml"),
    pytest.param("gitw.yml"),
    pytest.param(
        "ldocker.yml",
        marks=_invalid_today("'type' is a required property at commands/groups"),
    ),
    pytest.param(
        "opdocker.yml",
        marks=_invalid_today("'type' is a required property at commands/groups"),
    ),
    pytest.param("opdocker/up.yml"),
]


def test_every_sample_file_has_a_validation_case() -> None:
    sample_files = {
        path.relative_to(SAMPLES_DIR).as_posix()
        for path in SAMPLES_DIR.rglob("*")
        if path.is_file()
    }

    assert sample_files == {sample.values[0] for sample in SAMPLES}


@pytest.mark.parametrize("sample", SAMPLES)
def test_sample_commands_config_matches_the_schema(sample: str) -> None:
    reader = YamlConfigReader(
        str(SAMPLES_DIR / sample), required=True, schema_file=str(SCHEMA_FILE)
    )

    assert "commands" in reader.get_config()
