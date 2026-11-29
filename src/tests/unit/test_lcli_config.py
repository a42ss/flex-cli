from pathlib import Path
from typing import Any

import pytest

from lcli.config import (
    Command,
    CommandArgs,
    CommandArgsParams,
    CommandCollection,
    CommandParam,
    CommandParamChoice,
    CommandParamChoices,
    CommandParamChoicesCmd,
    CommandsConfig,
    CommandWrapper,
    CommandWrapperCollection,
    Config,
    ConfigException,
    ConfigReader,
    ConfigValidationError,
    YamlConfigReader,
    dict_list,
    dict_merge,
)
from lcli.exceptions import LcliException

pytestmark = pytest.mark.unit


def _collection() -> CommandCollection:
    """A command tree shaped like the built-in defaults plus a wrapper."""
    return CommandCollection(
        {
            "list_type": "list",
            "interactive": {
                "type": "function",
                "cli_code": "-i",
                "args": {"command": "lcli.app_mode.interactive.run"},
            },
            "groups": {
                "type": "group",
                "commands": {
                    "list_type": "list",
                    "helper": {
                        "type": "lcli",
                        "args": {"command": "lcli.tools.helper.Helper"},
                    },
                    "tools": {
                        "type": "group",
                        "description": "Tools",
                        "commands": {
                            "list_type": "list",
                            "calc": {
                                "type": "function",
                                "args": {
                                    "command": "lcli.tools.sample_tool.Calculator"
                                },
                            },
                        },
                    },
                    "net": {
                        "type": "group",
                        "commands": {
                            "list_type": "list",
                            "ping": {"type": "cli", "args": {"command": "ping"}},
                        },
                    },
                    "gitw": {
                        "type": "wrapper",
                        "args": {"wrapper": "base_wrapper", "command": "git"},
                        "commands": {
                            "list_type": "list",
                            "status": {
                                "type": "cli",
                                "args": {"command": "git status"},
                            },
                        },
                    },
                },
            },
        }
    )


# Config


@pytest.mark.parametrize("path", ["a/b", ["a", "b"]])
def test_config_get_follows_slash_separated_and_list_paths(
    path: str | list[str],
) -> None:
    assert Config({"a": {"b": 1}}).get(path) == 1


def test_config_get_defaults() -> None:
    config = Config({"a": {"b": None}})

    assert config.get() == {"a": {"b": None}}
    assert config.get("a/missing", "fallback") == "fallback"
    assert config.get("a/b", "fallback") == "fallback"
    assert config.get("a/b") is None


def test_config_get_raises_lcli_config_exception_for_a_missing_path() -> None:
    with pytest.raises(ConfigException) as raised:
        Config({"a": {}}).get("a/missing")

    assert isinstance(raised.value, LcliException)
    assert str(raised.value) == (
        'Requested config path not found "a/missing". The full path was: "a/missing".'
    )


@pytest.mark.xfail(
    raises=TypeError,
    strict=True,
    reason="Finding: building the error message concatenates a list path to a str",
)
def test_config_get_raises_config_exception_for_a_missing_list_path() -> None:
    with pytest.raises(ConfigException):
        Config({"a": {}}).get(["a", "missing"])


def test_config_overwrite_merges_mappings_and_replaces_lists_and_scalars() -> None:
    config = Config({"db": {"host": "a", "ports": [1]}, "mode": {"x": 1}, "keep": 1})

    result = config.overwrite(
        Config({"db": {"ports": [2]}, "mode": "flat", "added": {"k": "v"}})
    )

    assert result is config
    assert config.get_all() == {
        "db": {"host": "a", "ports": [2]},
        "mode": "flat",
        "keep": 1,
        "added": {"k": "v"},
    }


def test_dict_merge_deep_copies_and_lets_non_mappings_win() -> None:
    nested = {"c": [1]}
    first = {"a": {"b": nested}}

    result = dict_merge(first, {"a": {"d": 2}})

    assert result == {"a": {"b": {"c": [1]}, "d": 2}}
    assert result["a"]["b"] is not nested
    assert dict_merge(first, "replacement") == "replacement"


def test_dict_list_returns_the_union_in_first_seen_order() -> None:
    assert dict_list([1, 2], [2, 3]) == [1, 2, 3]


# CommandsConfig


def test_commands_config_getters_and_defaults() -> None:
    wrappers = {"base": {"handler": "h"}}
    config = CommandsConfig(
        {"commands": {"a": {}}, "commands_wrappers": wrappers, "available_groups": None}
    )

    assert config.get_commands() == {"a": {}}
    assert config.get_commands_wrappers() is wrappers
    assert config.get_available_groups() == {}
    assert config.get_available_commands() == {}
    assert CommandsConfig({"commands": {}}).get_commands_wrappers() == {}


def test_commands_config_requires_commands() -> None:
    with pytest.raises(ConfigException):
        CommandsConfig({}).get_commands()


@pytest.mark.parametrize(
    ("available", "group", "expected"),
    [
        (None, "tools", True),
        ("all", "tools", True),
        (["all"], "tools", True),
        (["tools"], "tools", True),
        (["net"], "tools", False),
        (None, "", False),
    ],
)
def test_commands_config_group_availability(
    available: object, group: str, expected: bool
) -> None:
    config = CommandsConfig({"available_groups": available})

    assert config.is_command_group_available(group) is expected


@pytest.mark.parametrize(
    ("available", "command", "expected"),
    [
        (None, "status", True),
        ("all", "status", True),
        (["all"], "status", True),
        (["status"], "status", True),
        (["log"], "status", False),
        (None, "", True),
    ],
)
def test_commands_config_command_availability(
    available: object, command: str, expected: bool
) -> None:
    config = CommandsConfig({"available_commands": available})

    assert config.is_command_available(command) is expected


# CommandCollection


def test_collection_drops_list_type_and_keys_commands_by_cli_code() -> None:
    collection = _collection()

    assert list(collection) == ["-i", "groups"]
    assert collection.get_command("-i").name == "-i"
    groups = collection.get_command("groups").commands
    assert isinstance(groups, CommandCollection)
    assert list(groups) == ["helper", "tools", "net", "gitw"]
    assert list(collection.get_all()) == ["-i", "groups"]


def test_collection_construction_rewrites_the_input_mapping() -> None:
    commands: dict[str, Any] = {
        "list_type": "list",
        "a": {"type": "cli", "commands": {}},
    }

    CommandCollection(commands)

    assert "list_type" not in commands
    assert commands["a"]["name"] == "a"
    assert isinstance(commands["a"]["args"], CommandArgs)
    assert isinstance(commands["a"]["commands"], CommandCollection)


def test_collection_add_command() -> None:
    collection = CommandCollection({})
    command = Command("extra", {"type": "cli"})

    assert collection.add_command(command) is collection
    assert collection.get_command("extra") is command


@pytest.mark.parametrize(
    ("path", "first_executable", "expected"),
    [
        (["-i"], False, "-i"),
        (["groups", "net", "ping"], False, "ping"),
        (["calc"], False, "calc"),
        (["gitw", "status"], False, "status"),
        (["gitw", "status"], True, "gitw"),
    ],
)
def test_get_command_by_path_resolves_explicit_and_group_relative_paths(
    path: list[str], first_executable: bool, expected: str
) -> None:
    command = _collection().get_command_by_path(
        path, return_first_executable=first_executable
    )

    assert command.name == expected


def test_get_command_by_path_returns_none_for_an_empty_path() -> None:
    assert _collection().get_command_by_path([]) is None
    assert _collection().get_command_by_path() is None


@pytest.mark.parametrize("path", [["missing"], ["ping"]])
def test_get_command_by_path_raises_when_the_first_searched_group_misses(
    path: list[str],
) -> None:
    # Finding: "ping" lives in the second sibling group ("net"), but the search
    # stops with an exception in the first one ("tools").
    with pytest.raises(ConfigException, match="Could not identify the command by path"):
        _collection().get_command_by_path(path)


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ([], ["-i", "groups"]),
        (["groups", "tools"], ["calc"]),
        (["tools"], ["calc"]),
        (["gitw"], ["status"]),
    ],
)
def test_get_command_collection_by_path(path: list[str], expected: list[str]) -> None:
    assert list(_collection().get_command_collection_by_path(path)) == expected


@pytest.mark.parametrize("return_deepest", [False, True])
def test_get_command_collection_by_path_raises_for_a_broken_path_below_a_group(
    return_deepest: bool,
) -> None:
    # Finding: return_deepest is not passed down when the search enters a group.
    with pytest.raises(ConfigException, match="Broken command path"):
        _collection().get_command_collection_by_path(
            ["missing"], return_deepest=return_deepest
        )


def test_get_command_collection_by_path_can_return_the_deepest_collection() -> None:
    collection = CommandCollection({"a": {"type": "cli"}})

    deepest = collection.get_command_collection_by_path(
        ["missing"], return_deepest=True
    )

    assert deepest is collection


@pytest.mark.parametrize(
    ("path", "available_groups", "expected"),
    [
        ([], None, ["helper", "tools", "net", "gitw"]),
        ([], ["groups"], ["helper", "tools", "net", "gitw"]),
        ([], ["tools"], []),
        (["gitw"], None, ["status"]),
        (["tools"], None, ["calc"]),
        (["missing"], None, []),
    ],
)
def test_get_commands_names_in_path(
    path: list[str], available_groups: list[str] | None, expected: list[str]
) -> None:
    names = _collection().get_commands_names_in_path(
        path, available_groups=available_groups
    )

    assert names == {name: name for name in expected}


def test_get_first_level_commands_skips_only_the_ignored_commands() -> None:
    collection = _collection()

    names = collection.get_first_level_commands(collection, ["tools"])

    assert list(names) == ["-i", "helper", "net", "gitw"]
    assert collection.get_first_level_commands(Config({}), []) == {}


# Command, arguments and parameters


def test_command_requires_a_type() -> None:
    with pytest.raises(ConfigException, match="Command type not provided for demo"):
        Command("demo", {})


@pytest.mark.parametrize(
    ("command_type", "executable", "group"),
    [
        ("function", True, False),
        ("lcli", True, False),
        ("wrapper", True, False),
        ("cli", False, False),
        ("bash-script", False, False),
        ("group", False, True),
    ],
)
def test_command_type_predicates(
    command_type: str, executable: bool, group: bool
) -> None:
    command = Command("demo", {"type": command_type})

    assert command.is_executable() is executable
    assert command.is_group() is group


def test_command_properties_and_defaults() -> None:
    command = Command("demo", {"type": "cli", "description": "Demo"})

    assert command.name == "demo"
    assert command.type == "cli"
    assert command.description == "Demo"
    assert isinstance(command.args, CommandArgs)
    assert command.args.get_all() == {}
    assert isinstance(command.commands, CommandCollection)
    assert len(command.commands) == 0
    # Finding: has_commands() counts configuration keys, not sub-commands.
    assert command.has_commands() is True


def test_command_args_wrap_params_and_config() -> None:
    args = CommandArgs(
        {
            "command": "git checkout",
            "exec_type": "shell",
            "config": {"output": "list"},
            "params": {"branch": {"type": "input"}},
        }
    )

    assert args.command == "git checkout"
    assert args.exec_type == "shell"
    assert isinstance(args.config, Config)
    assert args.config.get("output") == "list"
    assert isinstance(args.params, CommandArgsParams)
    assert isinstance(args.params.get_param("branch"), CommandParam)


def test_command_args_defaults() -> None:
    args = CommandArgs({})

    assert args.command is None
    assert args.exec_type is None
    assert args.params is None
    assert isinstance(args.config, Config)
    assert args.config.get_all() == {}


def test_command_param_wraps_choices_and_choices_cmd() -> None:
    param = CommandParam(
        {
            "type": "autocomplete",
            "name": "",
            "message": "Choose branch: ",
            "output_format": "$name $value",
            "choices_cmd": {"cmd": "git branch -a", "filter": {"strip": "* "}},
            "choices": [
                {"name": "main", "value": "refs/heads/main"},
                {"name": "develop", "value": "refs/heads/develop"},
            ],
        }
    )

    assert param.type == "autocomplete"
    assert param.name == ""
    assert param.message == "Choose branch: "
    assert param.output_format == "$name $value"
    assert isinstance(param.choices, CommandParamChoices)
    assert list(param.choices) == ["main", "develop"]
    choice = param.choices.get_choice("develop")
    assert isinstance(choice, CommandParamChoice)
    assert choice.name == "develop"
    assert choice.value == "refs/heads/develop"
    assert isinstance(param.choices_cmd, CommandParamChoicesCmd)
    assert param.choices_cmd.command == "git branch -a"
    assert param.choices_cmd.filter == {"strip": "* "}
    assert param.choices_cmd.is_empty() is False


def test_command_param_without_choices() -> None:
    param = CommandParam({"type": "input"})

    assert param.choices is None
    assert param.choices_cmd is None
    assert CommandParamChoicesCmd({}).is_empty() is True


# Wrappers


def test_command_wrapper_collection_exposes_wrapper_settings() -> None:
    wrappers = CommandWrapperCollection(
        {
            "base_wrapper": {
                "handler": "lcli.command.wrappers.BashCommandWrapper",
                "builder": "lcli.command.wrappers.BashCommandWrapper._Builder",
                "args_config": "lcli.command.wrappers.ArgsConfig",
            }
        }
    )

    wrapper = wrappers.get("base_wrapper")
    assert isinstance(wrapper, CommandWrapper)
    assert wrapper.handler == "lcli.command.wrappers.BashCommandWrapper"
    assert wrapper.builder == "lcli.command.wrappers.BashCommandWrapper._Builder"
    assert wrapper.args_config == "lcli.command.wrappers.ArgsConfig"


# Readers


def test_config_reader_requires_a_read_config_implementation() -> None:
    with pytest.raises(ConfigException, match="Read config method not implemented"):
        ConfigReader("commands.yml")


def test_yaml_reader_handles_missing_files(tmp_path: Path) -> None:
    missing = tmp_path / "missing.yml"

    assert YamlConfigReader(str(missing)).get_config().get_all() == {}
    with pytest.raises(ConfigException, match=f"Invalid configuration file: {missing}"):
        YamlConfigReader(str(missing), required=True)


def test_yaml_reader_reports_schema_errors_as_a_base_exception(
    tmp_path: Path,
) -> None:
    config_file = tmp_path / "commands.yml"
    config_file.write_text("commands:\n  demo:\n    args: {}\n", encoding="utf-8")
    schema = Path(__file__).parents[2] / "lcli" / "config" / "schema" / "commands.json"

    with pytest.raises(ConfigValidationError) as raised:
        YamlConfigReader(str(config_file), schema_file=str(schema))

    # Finding: ConfigValidationError derives from BaseException, not Exception.
    assert not isinstance(raised.value, Exception)
    assert raised.value.file_path == str(config_file)
    assert raised.value.message == "'type' is a required property"
    assert raised.value.error_path == ["commands", "demo"]
