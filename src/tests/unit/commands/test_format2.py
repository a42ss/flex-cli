"""Tests of flex_cli.commands.format2: configuration files in format 2 (ADR-0011).

The last tests check that an `Invocation` converts to JSON and back unchanged.
"""

import json
import sys
import textwrap
from pathlib import Path
from typing import Any, get_args

import pytest
import yaml
from jsonschema import Draft202012Validator

from flex_cli.commands.format2 import format2_schema, read_format2
from flex_cli.commands.model import (
    BUILTIN_KINDS,
    Invocation,
    OutputMode,
    ParamType,
)
from flex_cli.core.config.yaml import Position, YamlDocument, load_yaml
from flex_cli.core.errors import ConfigurationError, ConfigurationErrors

pytestmark = pytest.mark.unit

NAME_RULE = (
    "must start with a letter or a digit and contain only letters, digits, '_', "
    "'.' and '-'"
)
RESERVED = "must not start with '_', which flex-cli reserves for itself"
NOT_JSON = "must be a string, a number, a boolean, a list or a mapping"

Problem = tuple[int, str | None, str]


def write(directory: Path, text: str) -> Path:
    """Write the dedented `text` to `<directory>/config.yaml` and return its path."""
    path = directory / "config.yaml"
    path.write_text(textwrap.dedent(text), encoding="utf-8")
    return path


def read(directory: Path, text: str) -> dict[str, Any]:
    return read_format2(load_yaml(write(directory, text)))


def reported(path: Path) -> list[ConfigurationError]:
    """The errors that reading the format-2 file `path` reports."""
    with pytest.raises(ConfigurationErrors) as raised:
        read_format2(load_yaml(path))
    return list(raised.value.errors)


def message_of(error: ConfigurationError) -> str:
    """The message of `error`, without the file, line and key path before it."""
    location = f"{error.file}:{error.line}: "
    if error.key_path:
        location += f"{error.key_path}: "
    assert str(error).startswith(location)
    return str(error)[len(location) :]


def problems(directory: Path, text: str) -> list[Problem]:
    """The line, key path and message of each error of the dedented `text`."""
    path = write(directory, text)
    errors = reported(path)
    assert all(error.file == path for error in errors)
    return [(error.line, error.key_path, message_of(error)) for error in errors]


def document(data: dict[Any, Any]) -> YamlDocument:
    """A document of `data` whose only position is the top level's, on line 1."""
    return YamlDocument(Path("config.yaml"), data, {(): Position(1, 1)})


def command_problems(command: dict[str, Any]) -> list[tuple[str | None, str]]:
    """The key path and message of each error of a document with the command `c`."""
    try:
        read_format2(document({"version": 2, "commands": {"c": command}}))
    except ConfigurationErrors as raised:
        return [(error.key_path, message_of(error)) for error in raised.errors]
    return []


# Valid documents


def test_a_document_with_only_the_version_is_valid(tmp_path: Path) -> None:
    assert read(tmp_path, "version: 2\n") == {"version": 2}


EVERY_KEY = """\
    version: 2
    root: true
    include: [../shared, ~/team-commands]
    settings:
      app: {code: dev, figlet_font: bubble}
      interactive: {confirm: false}
      output: {color: auto}
      default_command: interactive
    variables:
      registry: ghcr.io/example
      replicas: 3
      tags: [blue, green]
      cloud: {region: eu-west-1}
    aliases:
      up: compose up --detach
      ship:
        to: deploy --env prod
        description: Deploy to production
    commands:
      compose:
        kind: group
        description: Docker Compose
        help: Run Docker Compose for this project.
        hidden: false
        variables: {file: compose.yaml}
        base: [docker, compose, --file, "{{ file }}"]
        info: docker compose ps --services
        commands:
          up:
            kind: exec
            description: Start the services
            run: [docker, compose, up, "{{ service }}"]
            cwd: "{{ project.root }}"
            env: {COMPOSE_PROFILES: dev}
            output: stream
            echo: true
            params:
              service:
                type: choice
                positional: true
                description: The service to start
                prompt: Which service?
                required: false
                default: web
                choices: [web, {value: db, label: Database}]
                env: SERVICE
                remember: true
              detach:
                type: boolean
                short: d
                render: [--detach]
              file:
                type: path
                multiple: true
                default: [compose.yaml, compose.override.yaml]
                render: [--file, "{{ value }}"]
              scale:
                type: integer
                default: 1
                choices: [1, 2, 3]
                render: "--scale={{ value }}"
              token:
                type: secret
              ratio: {type: number, default: 0.5}
              tag: {type: string, choices_from: {command: git tag --list, strip: "* "}}
              region: {choices_from: {provider: aws-regions, partition: aws}}
      lint:
        kind: shell
        script: |
          ruff check "$@"
        shell: bash
        params:
          fix: {type: boolean, render: --fix}
      tools:
        kind: python
        target: project_tools.cli:Tools
        output: json
      release:
        kind: sequence
        steps: [lint, compose up --detach]
        continue_on_error: true
      start:
        kind: alias
        to: compose up
        params:
          service: {positional: true}
      playbook:
        kind: ansible-playbook
        description: A kind that a plugin adds
        playbook: site.yml
        inventory: hosts
    """


def test_every_key_of_format_2(tmp_path: Path) -> None:
    path = write(tmp_path, EVERY_KEY)

    data = read_format2(load_yaml(path))

    assert data == yaml.safe_load(path.read_text(encoding="utf-8"))


def test_the_data_keeps_the_nulls_that_remove_keys_when_merging(
    tmp_path: Path,
) -> None:
    data = read(
        tmp_path,
        """\
        version: 2
        variables: ~
        commands:
          down: ~
          up:
            help:
            params: {service: {default: null}}
        """,
    )

    assert data == {
        "version": 2,
        "variables": None,
        "commands": {
            "down": None,
            "up": {"help": None, "params": {"service": {"default": None}}},
        },
    }


@pytest.mark.parametrize(
    "command",
    [
        pytest.param({"description": "Show the logs"}, id="description"),
        pytest.param({"params": {"service": {"default": "api"}}}, id="param-default"),
        pytest.param({"kind": "exec"}, id="kind-alone"),
        pytest.param({"run": ["make", "up"]}, id="run-without-kind"),
        pytest.param({"base": ["git"], "script": "x"}, id="keys-of-two-kinds"),
        pytest.param({"inventory": "prod"}, id="key-of-a-plugin-kind"),
        pytest.param(
            {"params": {"tag": {"choices_from": {"strip": "*"}}}},
            id="choices-from-strip",
        ),
    ],
)
def test_a_file_may_set_some_keys_of_a_command(command: dict[str, Any]) -> None:
    # The layers merge before the command tree checks the merged command.
    assert command_problems(command) == []


def test_a_command_with_commands_and_without_kind_is_a_group() -> None:
    group = {"commands": {"up": {"kind": "exec", "run": ["up"]}}, "base": ["git"]}

    assert command_problems(group) == []
    assert command_problems({**group, "run": ["make"]}) == [
        ("commands.c", "'run' doesn't apply to a group")
    ]


def test_a_kind_that_a_plugin_adds_is_checked_later_but_for_common_keys() -> None:
    command = {"kind": "ansible-playbook", "playbook": "site.yml", "run": {"x": 1}}

    assert command_problems(command) == []
    assert command_problems({**command, "description": 5}) == [
        ("commands.c.description", "must be a string, not the integer 5")
    ]


@pytest.mark.parametrize(
    "name", ["up", "Up", "9lives", "docker.compose", "web-1", "a_b", "x"]
)
def test_valid_names(name: str) -> None:
    data = {
        "version": 2,
        "aliases": {name: "up"},
        "commands": {name: {"kind": "exec", "params": {name: {}}}},
    }

    assert read_format2(document(data)) == data


# The command keys of ADR-0011 rule 4, with the kinds that they apply to

ALL_KINDS = frozenset(BUILTIN_KINDS)
RUNNABLE = ALL_KINDS - {"group"}
RULE_4 = {
    "description": ALL_KINDS,
    "help": ALL_KINDS,
    "hidden": ALL_KINDS,
    "variables": ALL_KINDS,
    "commands": {"group"},
    "base": {"group"},
    "info": {"group"},
    "params": RUNNABLE,
    "run": {"exec"},
    "script": {"shell"},
    "shell": {"shell"},
    "target": {"python"},
    "steps": {"sequence"},
    "continue_on_error": {"sequence"},
    "to": {"alias"},
    "cwd": RUNNABLE,
    "env": RUNNABLE,
    "output": RUNNABLE,
    "echo": RUNNABLE,
}
VALUES = {
    "description": "Start the services",
    "help": "Longer help",
    "hidden": True,
    "variables": {"file": "compose.yaml"},
    "commands": {"child": {"kind": "exec", "run": ["true"]}},
    "base": ["git"],
    "info": "git branch --show-current",
    "params": {"service": {"positional": True}},
    "run": ["docker", "compose", "up"],
    "script": "make up",
    "shell": "bash",
    "target": "tools.cli:main",
    "steps": ["lint", "test"],
    "continue_on_error": True,
    "to": "compose up",
    "cwd": "{{ project.root }}",
    "env": {"PROFILE": "dev"},
    "output": "lines",
    "echo": False,
}
TITLES = {
    "group": "a group",
    "exec": "an exec command",
    "shell": "a shell command",
    "python": "a python command",
    "sequence": "a sequence",
    "alias": "an alias",
}


@pytest.mark.parametrize("key", list(RULE_4))
@pytest.mark.parametrize("kind", BUILTIN_KINDS)
def test_a_command_key_applies_to_the_kinds_of_rule_4(kind: str, key: str) -> None:
    result = command_problems({"kind": kind, key: VALUES[key]})

    if kind in RULE_4[key]:
        assert result == []
    else:
        assert result == [("commands.c", f"{key!r} doesn't apply to {TITLES[kind]}")]


def test_every_command_key_of_the_schema_is_in_rule_4() -> None:
    definitions = format2_schema()["$defs"]
    keys = {
        *definitions["commonKeys"]["properties"],
        *definitions["builtinKeys"]["properties"],
    }

    assert keys == {"kind", *RULE_4}


@pytest.mark.parametrize(
    "param",
    [pytest.param({"type": kind}, id=f"type-{kind}") for kind in get_args(ParamType)]
    + [
        pytest.param({"positional": True}, id="positional"),
        pytest.param({"short": "f"}, id="short"),
        pytest.param({"description": "The service"}, id="description"),
        pytest.param({"prompt": "Service?"}, id="prompt"),
        pytest.param({"required": True}, id="required"),
        pytest.param({"default": "{{ env.SERVICE }}"}, id="default-template"),
        pytest.param({"default": 3}, id="default-integer"),
        pytest.param({"default": 0.5}, id="default-number"),
        pytest.param({"default": False}, id="default-boolean"),
        pytest.param({"default": ["a", 1]}, id="default-list"),
        pytest.param({"choices": ["a", 1, 2.5, True]}, id="choices-values"),
        pytest.param(
            {"choices": [{"value": "db", "label": "Database"}, {"value": 1}]},
            id="choices-mappings",
        ),
        pytest.param(
            {"choices_from": {"command": "git tag", "strip": "* "}},
            id="choices-from-command",
        ),
        pytest.param(
            {"choices_from": {"provider": "regions", "partition": 1, "all": True}},
            id="choices-from-provider",
        ),
        pytest.param({"env": "SERVICE"}, id="env"),
        pytest.param({"remember": True}, id="remember"),
        pytest.param({"multiple": True}, id="multiple"),
        pytest.param({"render": "--service={{ value }}"}, id="render"),
        pytest.param({"render": ["--service", "{{ value }}"]}, id="render-list"),
    ],
)
def test_the_parameter_keys_of_rule_6(param: dict[str, Any]) -> None:
    command = {"kind": "exec", "run": ["up"], "params": {"service": param}}

    assert command_problems(command) == []


def test_settings_and_variables_may_hold_any_key(tmp_path: Path) -> None:
    text = """\
        version: 2
        settings:
          future_section: {anything: [1, 2]}
          app: {unknown_key: true}
        variables:
          "{{ odd }}": {nested: [{deeply: x}]}
        """

    assert read(tmp_path, text)["settings"]["future_section"] == {"anything": [1, 2]}


# Errors


def test_an_error_names_the_file_line_and_key_path(tmp_path: Path) -> None:
    path = write(
        tmp_path,
        """\
        version: 2
        commands:
          up:
            kind: exec
            run: docker compose up
        """,
    )

    [error] = reported(path)

    assert str(error) == (
        f"{path}:5: commands.up.run: must be a list, not the string 'docker compose up'"
    )
    assert (error.file, error.line, error.key_path) == (path, 5, "commands.up.run")
    assert error.exit_code == 2


def test_every_error_is_reported_in_line_order(tmp_path: Path) -> None:
    path = write(
        tmp_path,
        """\
        version: 2
        commands:
          up:
            kind: exec
            output: list
            run: [docker, compose, up]
            params:
              service: {short: svc, type: str}
          down:
            kind: shell
            script: [make, down]
        aliases:
          "": up
        """,
    )

    with pytest.raises(ConfigurationErrors) as raised:
        read_format2(load_yaml(path))

    assert str(raised.value).splitlines() == [
        f"{path}:5: commands.up.output: must be 'stream', 'lines' or 'json', "
        "not the string 'list'",
        f"{path}:8: commands.up.params.service.short: must be one letter",
        f"{path}:8: commands.up.params.service.type: must be 'string', 'integer', "
        "'number', 'boolean', 'choice', 'path' or 'secret', not the string 'str'",
        f"{path}:11: commands.down.script: must be a string, not a list",
        f"{path}:13: aliases: '' {NAME_RULE}",
    ]
    assert raised.value.exit_code == 2


INVALID = [
    pytest.param(
        "commands: {}\n",
        [(1, None, "missing required key 'version'")],
        id="missing-version",
    ),
    pytest.param(
        "version: 1\n",
        [(1, "version", "must be 2, not the integer 1")],
        id="version-1",
    ),
    pytest.param(
        "version: '2'\n",
        [(1, "version", "must be 2, not the string '2'")],
        id="version-text",
    ),
    pytest.param(
        "version: 2\nroot: yes\nrot: true\n",
        [(3, None, "unknown key 'rot'")],
        id="unknown-top-level-key",
    ),
    pytest.param(
        "version: 2\ninclude: ../shared\nsettings: [a]\n",
        [
            (2, "include", "must be a list, not the string '../shared'"),
            (3, "settings", "must be a mapping, not a list"),
        ],
        id="include-and-settings",
    ),
    pytest.param(
        "version: 2\ncommands:\n  up!: {kind: exec}\n  _up: {kind: exec}\n",
        [(3, "commands", f"'up!' {NAME_RULE}"), (4, "commands", f"'_up' {NAME_RULE}")],
        id="command-names",
    ),
    pytest.param(
        "version: 2\ncommands: [up, down]\n",
        [(2, "commands", "must be a mapping, not a list")],
        id="commands-as-a-list",
    ),
    pytest.param(
        "version: 2\ncommands:\n  up: docker compose up\n",
        [(3, "commands.up", "must be a mapping, not the string 'docker compose up'")],
        id="command-as-a-string",
    ),
    pytest.param(
        "version: 2\ncommands:\n  up:\n    kind: exec\n    script: make\n",
        [(5, "commands.up", "'script' doesn't apply to an exec command")],
        id="key-of-another-kind",
    ),
    pytest.param(
        "version: 2\ncommands:\n  up:\n    kind: exec\n    _mount: true\n",
        [(5, "commands.up", "unknown key '_mount'")],
        id="reserved-key-of-a-built-in-kind",
    ),
    pytest.param(
        "version: 2\ncommands:\n  up:\n    kind: docker\n    _mount: true\n",
        [(5, "commands.up", f"'_mount' {RESERVED}")],
        id="reserved-key-of-a-plugin-kind",
    ),
    pytest.param(
        "version: 2\ncommands:\n  up:\n    _name: up\n",
        [(4, "commands.up", f"'_name' {RESERVED}")],
        id="reserved-key-without-kind",
    ),
    pytest.param(
        "version: 2\ncommands:\n  up: {kind: '', hidden: 'no'}\n  down: {kind: 5}\n",
        [
            (3, "commands.up.kind", "must not be empty"),
            (3, "commands.up.hidden", "must be a boolean, not the string 'no'"),
            (4, "commands.down.kind", "must be a string, not the integer 5"),
        ],
        id="kind-and-boolean",
    ),
    pytest.param(
        "version: 2\ncommands:\n  up: {kind: exec, run: [], cwd: ''}\n",
        [
            (3, "commands.up.run", "must not be empty"),
            (3, "commands.up.cwd", "must not be empty"),
        ],
        id="empty-run-and-cwd",
    ),
    pytest.param(
        "version: 2\ncommands:\n  up:\n    kind: exec\n    run: [deploy, ~]\n",
        [(5, "commands.up.run[1]", "must be a string, not null")],
        id="null-in-a-list",
    ),
    pytest.param(
        "version: 2\ncommands:\n  up:\n    env: {A=B: x, PORT: '1', DEBUG: x}\n",
        [
            (
                4,
                "commands.up.env",
                "'A=B' must be the name of an environment variable, without '='",
            )
        ],
        id="environment-variable-name",
    ),
    pytest.param(
        "version: 2\ncommands:\n  py: {kind: python, target: tools.cli}\n",
        [(3, "commands.py.target", "must be package.module:attribute")],
        id="target",
    ),
    pytest.param(
        "version: 2\ncommands:\n  s: {kind: sequence, steps: [lint, '']}\n",
        [(3, "commands.s.steps[1]", "must not be empty")],
        id="empty-step",
    ),
    pytest.param(
        "version: 2\ncommands:\n  up:\n    params:\n      --force: {}\n",
        [(5, "commands.up.params", f"'--force' {NAME_RULE}")],
        id="parameter-name",
    ),
    pytest.param(
        "version: 2\ncommands:\n  up:\n    params:\n      p: {required: maybe}\n",
        [
            (
                5,
                "commands.up.params.p.required",
                "must be a boolean, not the string 'maybe'",
            )
        ],
        id="parameter-boolean",
    ),
    pytest.param(
        "version: 2\ncommands:\n  up:\n    params:\n      p: {default: {a: 1}}\n",
        [
            (
                5,
                "commands.up.params.p.default",
                "must be a string, a number, a boolean or a list, not a mapping",
            )
        ],
        id="parameter-default",
    ),
    pytest.param(
        "version: 2\ncommands:\n  lint:\n    kind: shell\n    params:\n"
        "      fix: {render: [--fix]}\n",
        [
            (
                6,
                "commands.lint.params.fix.render",
                "must be one template: only exec commands take a list of templates",
            )
        ],
        id="list-render-outside-exec",
    ),
    pytest.param(
        "version: 2\ncommands:\n  up:\n    params:\n"
        "      a: {choices_from: {provider: regions, command: aws regions}}\n"
        "      b: {choices_from: {command: git tag, filter: x}}\n"
        "      c: {choices_from: {provider: regions, _cache: true}}\n",
        [
            (
                5,
                "commands.up.params.a.choices_from.command",
                "can't be used together with provider",
            ),
            (6, "commands.up.params.b.choices_from", "unknown key 'filter'"),
            (7, "commands.up.params.c.choices_from", f"'_cache' {RESERVED}"),
        ],
        id="choices-from",
    ),
    pytest.param(
        "version: 2\ncommands:\n  up:\n    params:\n      a:\n        choices:\n"
        "          - {label: Web}\n          - {value: [1]}\n          - [db]\n",
        [
            (7, "commands.up.params.a.choices[0]", "missing required key 'value'"),
            (
                8,
                "commands.up.params.a.choices[1].value",
                "must be a string, a number or a boolean, not a list",
            ),
            (
                9,
                "commands.up.params.a.choices[2]",
                "must be a string, a number, a boolean or a mapping, not a list",
            ),
        ],
        id="choices",
    ),
    pytest.param(
        "version: 2\naliases:\n  a: ''\n  b: {to: up, kind: alias}\n  c: [up]\n",
        [
            (3, "aliases.a", "must not be empty"),
            (4, "aliases.b", "unknown key 'kind'"),
            (5, "aliases.c", "must be a string or a mapping, not a list"),
        ],
        id="aliases",
    ),
]


@pytest.mark.parametrize(("text", "expected"), INVALID)
def test_invalid_documents(tmp_path: Path, text: str, expected: list[Problem]) -> None:
    assert problems(tmp_path, text) == expected


def test_keys_starting_with_an_underscore_are_reserved(tmp_path: Path) -> None:
    # The format-1 reader marks its internal keys that way (PLAN-0006).
    text = """\
        version: 2
        _defaults: {}
        commands:
          tools:
            _mount: true
            commands: {}
          up:
            _name: start
          deploy:
            kind: ansible-playbook
            _cli_code: ship
          logs:
            kind: exec
            params:
              service: {_choices: []}
        """

    assert problems(tmp_path, text) == [
        (2, None, "unknown key '_defaults'"),
        (5, "commands.tools", "unknown key '_mount'"),
        (8, "commands.up", f"'_name' {RESERVED}"),
        (11, "commands.deploy", f"'_cli_code' {RESERVED}"),
        (15, "commands.logs.params.service", "unknown key '_choices'"),
    ]


def test_an_unknown_key_suggests_the_closest_known_key(tmp_path: Path) -> None:
    path = write(
        tmp_path,
        """\
        version: 2
        comands: {}
        commands:
          up:
            kind: exec
            rnu: [make, up]
            params:
              service: {requird: true}
              other: {xyz: true}
        """,
    )

    hints = [(error.line, error.hint) for error in reported(path)]

    assert hints == [
        (2, "Did you mean 'commands'?"),
        (6, "Did you mean 'run'?"),
        (8, "Did you mean 'required'?"),
        (9, None),
    ]


def test_a_value_that_yaml_reads_as_another_type_hints_at_quotes(
    tmp_path: Path,
) -> None:
    path = write(
        tmp_path,
        """\
        version: 2
        commands:
          up:
            kind: exec
            run: [chmod, 0755, file]
            env: {DEBUG: yes}
        """,
    )

    errors = reported(path)

    assert [(error.key_path, message_of(error)) for error in errors] == [
        ("commands.up.run[1]", "must be a string, not the integer 493"),
        ("commands.up.env.DEBUG", "must be a string, not the boolean true"),
    ]
    for error in errors:
        assert error.hint is not None
        assert error.hint.startswith("Put it in quotes to make it a string")


def test_keys_that_are_not_strings_are_errors(tmp_path: Path) -> None:
    text = """\
        version: 2
        on: push
        variables:
          8080: port
          ~: nothing
          2024-01-31: date
        commands:
          up:
            kind: exec
            run: [up]
            params: {1.5: {}}
        """

    assert problems(tmp_path, text) == [
        (2, None, "a key must be a string, not the boolean true"),
        (4, "variables", "a key must be a string, not the integer 8080"),
        (5, "variables", "a key must be a string, not null"),
        (6, "variables", "a key must be a string, not the date 2024-01-31"),
        (11, "commands.up.params", "a key must be a string, not the number 1.5"),
    ]


def test_values_that_json_cannot_hold_are_reported_once(tmp_path: Path) -> None:
    text = """\
        version: 2
        variables:
          since: 2024-01-31
          at: 2024-01-31 10:30:00
          blob: !!binary aGVsbG8=
          names: !!set {a, b}
        commands:
          up:
            kind: exec
            run: [deploy, 2024-01-31]
            params:
              when: {choices: [{value: 2024-01-31}]}
        """

    assert problems(tmp_path, text) == [
        (3, "variables.since", f"{NOT_JSON}, not the date 2024-01-31"),
        (4, "variables.at", f"{NOT_JSON}, not the timestamp 2024-01-31 10:30:00"),
        (5, "variables.blob", f"{NOT_JSON}, not binary data"),
        (6, "variables.names", f"{NOT_JSON}, not a set"),
        (10, "commands.up.run[1]", f"{NOT_JSON}, not the date 2024-01-31"),
        (
            12,
            "commands.up.params.when.choices[0].value",
            f"{NOT_JSON}, not the date 2024-01-31",
        ),
    ]


def test_a_key_path_quotes_names_with_dots(tmp_path: Path) -> None:
    text = """\
        version: 2
        commands:
          docker.compose:
            kind: exec
            run: docker compose
        """

    assert problems(tmp_path, text) == [
        (
            5,
            'commands["docker.compose"].run',
            "must be a list, not the string 'docker compose'",
        ),
    ]


def test_an_error_without_a_position_is_on_the_line_of_the_nearest_value() -> None:
    data = {"version": 2, "commands": {"up": {"kind": "exec", "run": "make"}}}
    positions = {(): Position(1, 1), ("commands",): Position(4, 1)}

    with pytest.raises(ConfigurationErrors) as raised:
        read_format2(YamlDocument(Path("config.yaml"), data, positions))

    [error] = raised.value.errors
    assert (error.line, error.key_path) == (4, "commands.up.run")


def test_a_document_nested_too_deeply_is_an_error() -> None:
    command: dict[str, Any] = {"kind": "exec", "run": ["true"]}
    for level in range(sys.getrecursionlimit()):
        command = {"commands": {f"c{level}": command}}

    with pytest.raises(ConfigurationErrors) as raised:
        read_format2(document({"version": 2, "commands": {"top": command}}))

    assert [str(error) for error in raised.value.errors] == [
        "config.yaml:1: the document is nested too deeply"
    ]
    assert read_format2(document({"version": 2})) == {"version": 2}


# The schema


def test_the_schema_is_a_valid_json_schema_2020_12() -> None:
    schema = format2_schema()

    Draft202012Validator.check_schema(schema)
    assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"


def test_the_schema_has_the_kinds_types_and_output_modes_of_the_model() -> None:
    definitions = format2_schema()["$defs"]

    assert definitions["command"]["if"]["properties"]["kind"]["enum"] == list(
        BUILTIN_KINDS
    )
    param = definitions["param"]["properties"]
    assert param["type"]["enum"] == list(get_args(ParamType))
    output = definitions["commonKeys"]["properties"]["output"]
    assert output["enum"] == list(get_args(OutputMode))


def test_the_schema_is_read_once() -> None:
    assert format2_schema() is format2_schema()


# Invocations


INVOCATIONS = [
    pytest.param(Invocation(("up",)), id="defaults"),
    pytest.param(
        Invocation(
            ("compose", "up"),
            values={
                "service": "web",
                "replicas": 3,
                "ratio": 0.5,
                "detach": True,
                "files": ("compose.yaml", "compose.override.yaml"),
                "none": (),
            },
            extra_args=("--build", "--", "-x"),
            cwd=Path("/work/project"),
            env={"COMPOSE_PROFILES": "dev"},
            allow_input=True,
            output="json",
        ),
        id="every-field",
    ),
]


@pytest.mark.parametrize("invocation", INVOCATIONS)
def test_an_invocation_survives_to_json_and_from_json(invocation: Invocation) -> None:
    text = json.dumps(invocation.to_json())

    assert Invocation.from_json(json.loads(text)) == invocation
    assert Invocation.from_json(invocation.to_json()) == invocation
    assert json.loads(text)["invocation_version"] == 1
