import json
import os
from pathlib import Path

import pinject
import pytest
import yaml

from flex_framework.config import (
    Config,
    ConfigException,
    Deployment,
    ObjectManagerSpec,
    dict_merge,
)
from flex_framework.config.deployment import DiConfig
from flex_framework.config.deployment.directories import DirectoriesConfig
from flex_framework.config.discover import ConfigDirectories
from flex_framework.config.exception import (
    ConfigValidationError,
    InvalidConfigurationMergeParams,
)
from flex_framework.config.reader import ConfigReader
from flex_framework.config.reader.yaml import YamlConfigReader

pytestmark = pytest.mark.unit

SCHEMA = {
    "type": "object",
    "properties": {
        "name": {"type": "string"},
        "ports": {"type": "array", "items": {"type": "integer"}},
    },
}


def _write_schema(tmp_path: Path) -> Path:
    schema_file = tmp_path / "schema.json"
    schema_file.write_text(json.dumps(SCHEMA), encoding="utf-8")
    return schema_file


# Config.get


@pytest.mark.parametrize("path", ["a/b/c", ["a", "b", "c"]])
def test_get_follows_slash_separated_and_list_paths(path: str | list[str]) -> None:
    config = Config({"a": {"b": {"c": 1}}})

    assert config.get(path) == 1


@pytest.mark.parametrize("path", [None, []])
def test_get_without_a_path_returns_the_whole_configuration(
    path: list[str] | None,
) -> None:
    data = {"a": {"b": 1}}

    assert Config(data).get(path) is data


@pytest.mark.parametrize("default", ["fallback", 0, "", []])
def test_get_returns_any_non_none_default_for_a_missing_path(
    default: object,
) -> None:
    assert Config({"a": {}}).get("a/missing", default) == default


def test_get_returns_the_default_when_the_stored_value_is_none() -> None:
    config = Config({"a": None})

    assert config.get("a", "fallback") == "fallback"
    assert config.get("a") is None


@pytest.mark.parametrize(
    ("path", "reported_path"),
    [("missing", "missing"), ("a/missing", "a/missing"), ("", "")],
)
def test_get_raises_config_exception_for_a_missing_path_without_default(
    path: str, reported_path: str
) -> None:
    with pytest.raises(ConfigException) as raised:
        Config({"a": {}}).get(path)

    assert raised.value.error_code == 1000
    assert raised.value.get_message() == (
        f'Requested config path not found "{reported_path}". '
        f'The full path was: "{path}".'
    )


@pytest.mark.xfail(
    raises=TypeError,
    strict=True,
    reason="Finding: building the error message concatenates a list path to a str",
)
def test_get_raises_config_exception_for_a_missing_list_path() -> None:
    with pytest.raises(ConfigException) as raised:
        Config({"a": {}}).get(["a", "missing"])

    assert raised.value.error_code == 1000


@pytest.mark.xfail(
    raises=TypeError,
    strict=True,
    reason="Finding: get() treats a str value as a mapping (substring membership)",
)
def test_get_raises_config_exception_for_a_path_through_a_string() -> None:
    with pytest.raises(ConfigException) as raised:
        Config({"name": "flex"}).get("name/le")

    assert raised.value.error_code == 1000


def test_config_is_a_dict_whose_dict_methods_do_not_see_its_data() -> None:
    config = Config({"a": 1})

    assert issubclass(Config, dict)
    assert "a" in config
    assert len(config) == 1
    assert list(config) == ["a"]
    assert config["a"] == 1
    assert config.get_property("a") == 1
    assert config.get_property("missing") is None
    assert list(config.keys()) == []
    assert dict(config) == {}
    assert config == {}


# Config.overwrite and dict_merge


def test_overwrite_merges_mappings_and_replaces_other_values() -> None:
    added = {"key": "value"}
    base = Config(
        {"db": {"host": "a", "port": 1}, "tags": ["x"], "name": "base", "keep": 1}
    )
    other = Config({"db": {"port": 2}, "tags": ["y"], "name": "other", "added": added})

    result = base.overwrite(other)

    assert result is base
    assert base.get_all() == {
        "db": {"host": "a", "port": 2},
        "tags": ["y"],
        "name": "other",
        "keep": 1,
        "added": {"key": "value"},
    }
    assert base.get("added") is not added


def test_overwrite_unions_lists_nested_in_mappings() -> None:
    base = Config({"db": {"hosts": ["a", "b"]}})

    base.overwrite(Config({"db": {"hosts": ["b", "c"]}}))

    assert base.get("db/hosts") == ["a", "b", "c"]


def test_dict_merge_merges_nested_mappings_without_changing_its_inputs() -> None:
    first = {"a": {"b": 1}, "list": [1, 2], "scalar": "first"}
    second = {"a": {"c": 2}, "list": [2, 3], "scalar": "second"}

    result = dict_merge(first, second)

    assert result == {"a": {"b": 1, "c": 2}, "list": [1, 2, 3], "scalar": "second"}
    assert first == {"a": {"b": 1}, "list": [1, 2], "scalar": "first"}
    assert second == {"a": {"c": 2}, "list": [2, 3], "scalar": "second"}


def test_dict_merge_returns_a_shallow_copy_when_one_side_is_empty() -> None:
    nested = {"b": 1}

    assert dict_merge({}, {"a": nested})["a"] is nested
    assert dict_merge({"a": nested}, {})["a"] is nested


@pytest.mark.parametrize(
    ("first", "second"),
    [
        ({"list": ["a"]}, {"list": ["b", {"c": 1}]}),
        ({"list": ["a", ["b"]]}, {"list": ["c"]}),
    ],
)
def test_dict_merge_rejects_lists_that_contain_containers(
    first: dict, second: dict
) -> None:
    with pytest.raises(InvalidConfigurationMergeParams) as raised:
        dict_merge(first, second)

    assert raised.value.error_code == 1001
    assert raised.value.get_message() == "Invalid configuration values to be merged"


@pytest.mark.parametrize(
    ("value", "error"), [("text", AttributeError), (5, TypeError), (None, TypeError)]
)
def test_dict_merge_cannot_replace_a_mapping_with_a_scalar(
    value: object, error: type[Exception]
) -> None:
    # Finding: there is no documented behavior; the merge crashes on the scalar.
    with pytest.raises(error):
        dict_merge({"a": {"b": 1}}, {"a": value})


def test_dict_merge_ignores_an_empty_string_replacing_a_mapping() -> None:
    assert dict_merge({"a": {"b": 1}}, {"a": ""}) == {"a": {"b": 1}}


# Deployment, DiConfig and DirectoriesConfig


def test_deployment_exposes_directories_input_and_di_settings() -> None:
    directories = {"system_config": "/etc/x", "user_config": "~", "cwd_config": "."}
    deployment = Deployment(
        {
            "dirs": directories,
            "input": {"flex_add_help": True},
            "di": {
                "modules": [os],
                "classes": [Config],
                "binding_specs": [ObjectManagerSpec, "not callable"],
            },
        }
    )

    assert isinstance(deployment.dirs, DirectoriesConfig)
    assert deployment.dirs.system_config == "/etc/x"
    assert deployment.dirs.user_config == "~"
    assert deployment.dirs.cwd_config == "."
    assert deployment.input == {"flex_add_help": True}
    assert deployment.di_modules == [os]
    assert deployment.di_classes == [Config]
    assert isinstance(deployment.di, DiConfig)
    assert deployment.di.modules == [os]
    assert deployment.di.classes == [Config]
    binding_specs = deployment.di_binding_specs
    assert len(binding_specs) == 1
    assert isinstance(binding_specs[0], ObjectManagerSpec)
    assert binding_specs[0].provide_deployment() is deployment


def test_deployment_defaults_for_an_empty_configuration() -> None:
    deployment = Deployment({})

    assert deployment.dirs.get_all() == {}
    assert deployment.input == {}
    assert deployment.di_modules == []
    assert deployment.di_classes == []
    assert deployment.di_binding_specs == []
    assert deployment.di.get_all() == []
    assert deployment.di.modules == []
    assert deployment.di.classes == []


@pytest.mark.parametrize("name", ["system_config", "user_config", "cwd_config"])
def test_directories_raise_config_exception_for_a_missing_directory(
    name: str,
) -> None:
    with pytest.raises(ConfigException) as raised:
        getattr(DirectoriesConfig({}), name)

    assert raised.value.error_code == 1000


# ConfigDirectories


def test_get_available_directories_returns_existing_real_paths_in_order(
    tmp_path: Path,
) -> None:
    system = tmp_path / "system"
    user_target = tmp_path / "user-target"
    system.mkdir()
    user_target.mkdir()
    (tmp_path / "user").symlink_to(user_target)
    deployment = Deployment(
        {
            "dirs": {
                "system_config": str(system),
                "user_config": str(tmp_path / "user"),
                "cwd_config": str(tmp_path / "missing"),
            }
        }
    )

    directories = ConfigDirectories(deployment).get_available_directories()

    assert directories == [os.path.realpath(system), os.path.realpath(user_target)]


def test_get_available_directories_requires_every_directory_setting() -> None:
    deployment = Deployment({"dirs": {"system_config": "/", "user_config": "/"}})

    with pytest.raises(ConfigException) as raised:
        ConfigDirectories(deployment).get_available_directories()

    assert raised.value.error_code == 1000


def test_object_manager_spec_injects_the_deployment_into_config_directories(
    tmp_path: Path,
) -> None:
    deployment = Deployment(
        {
            "dirs": {
                "system_config": str(tmp_path),
                "user_config": str(tmp_path / "missing"),
                "cwd_config": str(tmp_path / "missing"),
            }
        }
    )
    object_graph = pinject.new_object_graph(
        modules=None, binding_specs=[ObjectManagerSpec(deployment)]
    )

    directories = object_graph.provide(ConfigDirectories)

    assert directories.get_available_directories() == [os.path.realpath(tmp_path)]


# Readers


def test_config_reader_requires_a_read_config_implementation() -> None:
    with pytest.raises(ConfigException) as raised:
        ConfigReader("config.yml")

    assert raised.value.error_code == 1000
    assert raised.value.get_message() == (
        "Read config method not implemented for current files type."
    )


def test_yaml_reader_reads_a_valid_file(tmp_path: Path) -> None:
    config_file = tmp_path / "config.yml"
    config_file.write_text("name: demo\nports: [80, 443]\n", encoding="utf-8")

    reader = YamlConfigReader(
        str(config_file), required=True, schema_file=str(_write_schema(tmp_path))
    )

    config = reader.get_config()
    assert isinstance(config, Config)
    assert config.get_all() == {"name": "demo", "ports": [80, 443]}


def test_yaml_reader_returns_an_empty_config_for_a_missing_optional_file(
    tmp_path: Path,
) -> None:
    reader = YamlConfigReader(str(tmp_path / "missing.yml"))

    assert reader.get_config().get_all() == {}


def test_yaml_reader_returns_an_empty_config_for_an_empty_file(
    tmp_path: Path,
) -> None:
    config_file = tmp_path / "empty.yml"
    config_file.write_text("", encoding="utf-8")

    assert YamlConfigReader(str(config_file)).get_config().get_all() == {}


def test_yaml_reader_raises_config_exception_for_a_missing_required_file(
    tmp_path: Path,
) -> None:
    missing = tmp_path / "missing.yml"

    with pytest.raises(ConfigException) as raised:
        YamlConfigReader(str(missing), required=True)

    assert raised.value.error_code == 1000
    assert raised.value.get_message() == f"Invalid configuration file: {missing}"


def test_yaml_reader_reports_schema_errors_with_the_file_and_error_path(
    tmp_path: Path,
) -> None:
    config_file = tmp_path / "config.yml"
    config_file.write_text("name: demo\nports: [80, http]\n", encoding="utf-8")

    with pytest.raises(ConfigValidationError) as raised:
        YamlConfigReader(str(config_file), schema_file=str(_write_schema(tmp_path)))

    assert raised.value.error_code == 1002
    assert raised.value.file_path == str(config_file)
    assert raised.value.error_path == ["ports", 1]
    assert raised.value.message == "'http' is not of type 'integer'"
    assert raised.value.get_message() == "'http' is not of type 'integer'"


def test_yaml_reader_skips_validation_when_the_schema_file_is_missing(
    tmp_path: Path,
) -> None:
    config_file = tmp_path / "config.yml"
    config_file.write_text("ports: [http]\n", encoding="utf-8")

    reader = YamlConfigReader(
        str(config_file), schema_file=str(tmp_path / "missing.json")
    )

    assert reader.get_config().get_all() == {"ports": ["http"]}


def test_yaml_reader_does_not_wrap_yaml_syntax_errors(tmp_path: Path) -> None:
    # Finding: syntax errors escape as yaml.YAMLError instead of a ConfigException.
    config_file = tmp_path / "config.yml"
    config_file.write_text("name: [unclosed\n", encoding="utf-8")

    with pytest.raises(yaml.YAMLError):
        YamlConfigReader(str(config_file))
