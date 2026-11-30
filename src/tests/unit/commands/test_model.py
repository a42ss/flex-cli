"""Tests of flex_cli.commands.model: commands, parameters and invocations (ADR-0011).

The round trip of an invocation through JSON is in test_format2.py.
"""

import dataclasses
import json
from pathlib import Path
from typing import Any

import pytest

from flex_cli.commands.model import (
    BUILTIN_KINDS,
    ChoicesFrom,
    ChoiceSpec,
    CommandSpec,
    Invocation,
    Origin,
    ParamSpec,
)
from flex_cli.core.config import merge

pytestmark = pytest.mark.unit


def test_origin_is_the_origin_of_merged_values() -> None:
    assert Origin is merge.Origin


def test_the_built_in_kinds_are_those_of_rule_5() -> None:
    assert BUILTIN_KINDS == ("group", "exec", "shell", "python", "sequence", "alias")


def test_a_command_has_the_defaults_of_rule_4() -> None:
    command = CommandSpec(("compose", "up"), "exec")

    assert dataclasses.asdict(command) == {
        "path": ("compose", "up"),
        "kind": "exec",
        "description": "",
        "help": "",
        "hidden": False,
        "commands": {},
        "base": (),
        "info": None,
        "params": (),
        "run": (),
        "script": None,
        "shell": "sh",
        "target": None,
        "steps": (),
        "continue_on_error": False,
        "to": None,
        "cwd": None,
        "env": {},
        "variables": {},
        "output": "stream",
        "echo": True,
        "extra": {},
        "origins": (),
    }


@pytest.mark.parametrize(
    ("path", "name"),
    [
        pytest.param(("compose", "up"), "up", id="nested"),
        pytest.param(("up",), "up", id="top-level"),
        pytest.param((), "", id="root"),
    ],
)
def test_the_name_of_a_command_ends_its_path(path: tuple[str, ...], name: str) -> None:
    assert CommandSpec(path, "group").name == name


def test_a_group_holds_its_children_and_a_command_its_origins() -> None:
    origin = Origin(Path("/etc/flex-cli/config.yaml"), 3, "system")
    up = CommandSpec(("compose", "up"), "exec", run=("docker", "compose", "up"))

    group = CommandSpec(("compose",), "group", commands={"up": up}, origins=(origin,))

    assert group.commands["up"].run == ("docker", "compose", "up")
    assert group.origins == (origin,)


def test_a_parameter_has_the_defaults_of_rule_6() -> None:
    assert dataclasses.asdict(ParamSpec("service")) == {
        "name": "service",
        "type": "string",
        "positional": False,
        "short": None,
        "description": "",
        "prompt": "",
        "required": False,
        "default": None,
        "choices": (),
        "choices_from": None,
        "env": None,
        "remember": False,
        "multiple": False,
        "render": None,
    }


@pytest.mark.parametrize(
    ("param", "text"),
    [
        pytest.param(ParamSpec("service"), "service", id="name"),
        pytest.param(
            ParamSpec("service", description="The service"),
            "The service",
            id="description",
        ),
        pytest.param(
            ParamSpec("service", description="The service", prompt="Which one?"),
            "Which one?",
            id="prompt",
        ),
    ],
)
def test_the_prompt_defaults_to_the_description_then_the_name(
    param: ParamSpec, text: str
) -> None:
    assert param.prompt_text == text


def test_a_choice_has_no_label_by_default() -> None:
    assert ChoiceSpec("db") == ChoiceSpec(value="db", label=None)


def test_dynamic_choices_strip_whitespace_by_default() -> None:
    assert dataclasses.asdict(ChoicesFrom(command="git tag")) == {
        "command": "git tag",
        "strip": None,
        "provider": None,
        "options": {},
    }


@pytest.mark.parametrize(
    ("instance", "field"),
    [
        pytest.param(CommandSpec(("up",), "exec"), "kind", id="CommandSpec"),
        pytest.param(ParamSpec("service"), "required", id="ParamSpec"),
        pytest.param(ChoiceSpec("db"), "label", id="ChoiceSpec"),
        pytest.param(ChoicesFrom(provider="regions"), "strip", id="ChoicesFrom"),
        pytest.param(Invocation(("up",)), "allow_input", id="Invocation"),
    ],
)
def test_the_model_is_frozen(instance: object, field: str) -> None:
    with pytest.raises(dataclasses.FrozenInstanceError):
        setattr(instance, field, None)


# Invocations


def test_an_invocation_has_the_defaults_of_rule_11() -> None:
    assert dataclasses.asdict(Invocation(("up",))) == {
        "path": ("up",),
        "values": {},
        "extra_args": (),
        "cwd": None,
        "env": {},
        "allow_input": False,
        "output": "text",
    }


def test_to_json_writes_every_field_as_json_values() -> None:
    invocation = Invocation(
        ("compose", "up"),
        values={"files": ("a.yaml", "b.yaml"), "detach": True, "scale": 2},
        extra_args=("--build",),
        cwd=Path("/work/project"),
        env={"COMPOSE_PROFILES": "dev"},
        allow_input=True,
        output="json",
    )

    data = invocation.to_json()

    assert data == {
        "invocation_version": 1,
        "path": ["compose", "up"],
        "values": {"files": ["a.yaml", "b.yaml"], "detach": True, "scale": 2},
        "extra_args": ["--build"],
        "cwd": "/work/project",
        "env": {"COMPOSE_PROFILES": "dev"},
        "allow_input": True,
        "output": "json",
    }
    assert json.loads(json.dumps(data)) == data


def test_from_json_gives_the_keys_that_are_left_out_their_defaults() -> None:
    assert Invocation.from_json({"invocation_version": 1, "path": ["up"]}) == (
        Invocation(("up",))
    )


def invocation_with(**fields: Any) -> dict[str, Any]:
    return {"invocation_version": 1, "path": ["up"], **fields}


VALUE_MESSAGE = "must be a string, a number, a boolean or a list of them"


@pytest.mark.parametrize(
    ("data", "message"),
    [
        pytest.param(["up"], "an invocation must be a JSON object", id="list"),
        pytest.param(
            {"path": ["up"]},
            "unsupported invocation_version None, expected 1",
            id="no-version",
        ),
        pytest.param(
            invocation_with(invocation_version=2),
            "unsupported invocation_version 2, expected 1",
            id="version-2",
        ),
        pytest.param(
            invocation_with(invocation_version=True),
            "unsupported invocation_version True, expected 1",
            id="version-true",
        ),
        pytest.param(
            invocation_with(invocation_version=1.0),
            "unsupported invocation_version 1.0, expected 1",
            id="version-float",
        ),
        pytest.param(
            {"invocation_version": 1}, "an invocation needs a path", id="no-path"
        ),
        pytest.param(
            invocation_with(colour="auto"),
            "unknown key 'colour' in an invocation",
            id="unknown-key",
        ),
        pytest.param(
            invocation_with(path="up"), "path must be a list of strings", id="path"
        ),
        pytest.param(
            invocation_with(path=["up", 1]),
            "path must be a list of strings",
            id="path-item",
        ),
        pytest.param(
            invocation_with(extra_args=[1]),
            "extra_args must be a list of strings",
            id="extra-args",
        ),
        pytest.param(
            invocation_with(values=[]), "values must be a JSON object", id="values"
        ),
        pytest.param(
            invocation_with(values={1: "x"}),
            "the names in values must be strings, not 1",
            id="value-name",
        ),
        pytest.param(
            invocation_with(values={"a": None}),
            f"the value of 'a' {VALUE_MESSAGE}",
            id="null-value",
        ),
        pytest.param(
            invocation_with(values={"a": {"b": 1}}),
            f"the value of 'a' {VALUE_MESSAGE}",
            id="mapping-value",
        ),
        pytest.param(
            invocation_with(values={"a": [[1]]}),
            f"the value of 'a' {VALUE_MESSAGE}",
            id="nested-list-value",
        ),
        pytest.param(invocation_with(cwd=5), "cwd must be a string or null", id="cwd"),
        pytest.param(
            invocation_with(env={"A": 1}), "env must map names to strings", id="env"
        ),
        pytest.param(
            invocation_with(env=["A=1"]),
            "env must map names to strings",
            id="env-list",
        ),
        pytest.param(
            invocation_with(allow_input="yes"),
            "allow_input must be true or false",
            id="allow-input",
        ),
        pytest.param(
            invocation_with(output="yaml"),
            "output must be 'text' or 'json', not 'yaml'",
            id="output",
        ),
    ],
)
def test_from_json_rejects_what_to_json_does_not_write(
    data: object, message: str
) -> None:
    with pytest.raises(ValueError) as raised:
        Invocation.from_json(data)

    assert str(raised.value) == message
