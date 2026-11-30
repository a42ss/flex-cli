"""Tests of flex_cli.core.config.merge: the layers merged into one, with provenance."""

import copy
import textwrap
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from flex_cli.core.config.merge import (
    MergedDocument,
    Origin,
    SourcedDocument,
    merge,
)
from flex_cli.core.config.yaml import KeyPath, Position, load_yaml

pytestmark = pytest.mark.unit


def load(directory: Path, layer: str, text: str) -> SourcedDocument:
    """Write the dedented `text` to `<directory>/<layer>/config.yaml` and load it."""
    path = directory / layer / "config.yaml"
    path.parent.mkdir()
    path.write_text(textwrap.dedent(text), encoding="utf-8")
    document = load_yaml(path)
    return SourcedDocument(document.file, document.data, document.positions, layer)


def origin(document: SourcedDocument, line: int | None) -> Origin:
    """The origin of a value that `document` sets on `line`."""
    return Origin(document.file, line, document.layer)


def key_paths(value: Any, path: KeyPath = ()) -> Iterator[KeyPath]:
    """The key path of every key and list item in `value`, each before those in it."""
    if isinstance(value, dict):
        for key, item in value.items():
            yield (*path, key)
            yield from key_paths(item, (*path, key))
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield (*path, index)
            yield from key_paths(item, (*path, index))


def three_layers(directory: Path) -> list[SourcedDocument]:
    """A system, a user and a project document that all set the description of `up`."""
    return [
        load(
            directory,
            "system",
            """\
            commands:
              up:
                kind: exec
                description: Start the services
                run: [docker, compose, up]
            """,
        ),
        load(
            directory,
            "user",
            """\
            settings:
              output: {color: never}
            commands:
              up:
                description: Start the services in the background
            """,
        ),
        load(
            directory,
            "project",
            """\
            commands:
              up: {description: Start the services of the project}
            """,
        ),
    ]


# Values


def test_mappings_merge_key_by_key(tmp_path: Path) -> None:
    system = load(
        tmp_path,
        "system",
        """\
        settings:
          app: {code: flex-cli, figlet_font: bubble}
        commands:
          up: {kind: exec, run: [docker, compose, up]}
        """,
    )
    user = load(
        tmp_path,
        "user",
        """\
        settings:
          app: {code: dev}
          interactive: {confirm: false}
        commands:
          down: {kind: exec, run: [docker, compose, down]}
        """,
    )

    merged = merge([system, user])

    assert merged.data == {
        "settings": {
            "app": {"code": "dev", "figlet_font": "bubble"},
            "interactive": {"confirm": False},
        },
        "commands": {
            "up": {"kind": "exec", "run": ["docker", "compose", "up"]},
            "down": {"kind": "exec", "run": ["docker", "compose", "down"]},
        },
    }


def test_a_later_scalar_replaces_an_earlier_one(tmp_path: Path) -> None:
    system = load(tmp_path, "system", "settings:\n  output: {color: auto}\n")
    user = load(tmp_path, "user", "settings:\n  output: {color: never}\n")

    merged = merge([system, user])

    assert merged.data == {"settings": {"output": {"color": "never"}}}


def test_a_later_list_replaces_an_earlier_one(tmp_path: Path) -> None:
    system = load(tmp_path, "system", "run: [docker, compose, up, --detach]\n")
    user = load(tmp_path, "user", "run: [podman, compose, up]\n")

    merged = merge([system, user])

    assert merged.data == {"run": ["podman", "compose", "up"]}


@pytest.mark.parametrize(
    ("earlier", "later", "expected"),
    [
        pytest.param(
            "git status",
            "{to: git status -s, description: Short status}",
            {"to": "git status -s", "description": "Short status"},
            id="mapping-replaces-scalar",
        ),
        pytest.param(
            "{to: git status, description: Status}",
            "git status -s",
            "git status -s",
            id="scalar-replaces-mapping",
        ),
        pytest.param(
            "[git, status]",
            "{to: git status}",
            {"to": "git status"},
            id="mapping-replaces-list",
        ),
        pytest.param(
            "{to: git status}",
            "[git, status]",
            ["git", "status"],
            id="list-replaces-mapping",
        ),
    ],
)
def test_a_value_of_another_type_replaces_the_earlier_value(
    tmp_path: Path, earlier: str, later: str, expected: Any
) -> None:
    system = load(tmp_path, "system", f"aliases:\n  st: {earlier}\n")
    user = load(tmp_path, "user", f"aliases:\n  st: {later}\n")

    merged = merge([system, user])

    assert merged.data == {"aliases": {"st": expected}}


def test_null_removes_a_command(tmp_path: Path) -> None:
    user = load(
        tmp_path,
        "user",
        """\
        commands:
          up:
            kind: exec
            run: [docker, compose, up]
          down:
            kind: exec
            run: [docker, compose, down]
            params:
              volumes: {type: boolean, render: --volumes}
        """,
    )
    project = load(tmp_path, "project", "commands:\n  down: null\n")

    merged = merge([user, project])

    assert merged.data == {
        "commands": {"up": {"kind": "exec", "run": ["docker", "compose", "up"]}}
    }
    down = ("commands", "down")
    assert [path for path in merged.provenance if path[:2] == down] == []


def test_null_leaves_out_a_key_that_no_earlier_document_sets(tmp_path: Path) -> None:
    system = load(
        tmp_path,
        "system",
        """\
        root: ~
        commands:
          up:
            kind: exec
            help:
            run: [make, up]
        """,
    )

    merged = merge([system])

    assert merged.data == {"commands": {"up": {"kind": "exec", "run": ["make", "up"]}}}


def test_a_key_set_again_after_a_null_starts_afresh(tmp_path: Path) -> None:
    system = load(
        tmp_path,
        "system",
        """\
        commands:
          down:
            kind: exec
            run: [make, down]
        """,
    )
    user = load(tmp_path, "user", "commands:\n  down: null\n")
    project = load(
        tmp_path,
        "project",
        """\
        commands:
          down:
            kind: shell
            script: make down
        """,
    )

    merged = merge([system, user, project])

    assert merged.data == {
        "commands": {"down": {"kind": "shell", "script": "make down"}}
    }
    assert merged.provenance[("commands", "down")] == (origin(project, 2),)
    assert merged.provenance[("commands", "down", "kind")] == (origin(project, 3),)


def test_list_items_are_copied_as_they_are_written(tmp_path: Path) -> None:
    system = load(
        tmp_path,
        "system",
        """\
        commands:
          deploy:
            run: [deploy, ~]
            params:
              target:
                choices:
                  - {value: prod, label: ~}
        """,
    )

    merged = merge([system])

    assert merged.data == {
        "commands": {
            "deploy": {
                "run": ["deploy", None],
                "params": {"target": {"choices": [{"value": "prod", "label": None}]}},
            }
        }
    }


def test_a_higher_layer_changes_one_parameter_default(tmp_path: Path) -> None:
    user = load(
        tmp_path,
        "user",
        """\
        version: 2
        commands:
          logs:
            kind: exec
            description: Show the logs of a service
            run: [docker, compose, logs]
            params:
              service:
                positional: true
                default: web
              follow:
                type: boolean
                short: f
        """,
    )
    project = load(
        tmp_path,
        "project",
        """\
        version: 2
        commands:
          logs:
            params:
              service:
                default: api
        """,
    )

    merged = merge([user, project])

    assert merged.data == {
        "version": 2,
        "commands": {
            "logs": {
                "kind": "exec",
                "description": "Show the logs of a service",
                "run": ["docker", "compose", "logs"],
                "params": {
                    "service": {"positional": True, "default": "api"},
                    "follow": {"type": "boolean", "short": "f"},
                },
            }
        },
    }
    service = ("commands", "logs", "params", "service")
    assert merged.provenance[(*service, "default")] == (
        origin(user, 10),
        origin(project, 6),
    )
    assert merged.provenance[(*service, "positional")] == (origin(user, 9),)


def test_a_key_keeps_its_place_and_new_keys_come_after_the_others(
    tmp_path: Path,
) -> None:
    system = load(tmp_path, "system", "variables: {a: 1, b: 2, c: 3}\n")
    user = load(tmp_path, "user", "variables: {d: 4, b: 20, a: null}\n")
    project = load(tmp_path, "project", "variables: {a: 10}\n")

    merged = merge([system, user, project])

    assert list(merged.data["variables"].items()) == [
        ("b", 20),
        ("c", 3),
        ("d", 4),
        ("a", 10),
    ]


def test_no_documents_merge_into_an_empty_document() -> None:
    assert merge([]) == MergedDocument({}, {})


def test_merging_changes_no_document(tmp_path: Path) -> None:
    system = load(
        tmp_path,
        "system",
        """\
        commands:
          up:
            env: {A: "1"}
            run: [docker, compose, up]
          down: {kind: exec}
        """,
    )
    user = load(
        tmp_path,
        "user",
        """\
        commands:
          up:
            env: {B: "2"}
            run: [podman, compose, up]
          down: null
        """,
    )
    before = copy.deepcopy([system.data, user.data])

    merge([system, user])

    assert [system.data, user.data] == before


def test_the_merged_data_shares_no_mapping_or_list_with_a_document(
    tmp_path: Path,
) -> None:
    system = load(
        tmp_path,
        "system",
        """\
        commands:
          up:
            env: {A: "1"}
            run: [docker, compose, up]
            params:
              service: {choices: [{value: web}]}
        """,
    )
    before = copy.deepcopy(system.data)

    up = merge([system]).data["commands"]["up"]
    up["env"]["A"] = "2"
    up["run"].append("--detach")
    up["params"]["service"]["choices"][0]["value"] = "db"

    assert system.data == before


# Provenance


def test_the_origins_of_a_value_that_three_layers_set_are_in_layer_order(
    tmp_path: Path,
) -> None:
    system, user, project = three_layers(tmp_path)

    merged = merge([system, user, project])

    assert merged.data["commands"]["up"]["description"] == (
        "Start the services of the project"
    )
    assert merged.provenance[("commands", "up", "description")] == (
        Origin(system.file, 4, "system"),
        Origin(user.file, 5, "user"),
        Origin(project.file, 2, "project"),
    )


def test_a_mapping_has_the_origins_of_every_document_that_merges_into_it(
    tmp_path: Path,
) -> None:
    system, user, project = three_layers(tmp_path)

    merged = merge([system, user, project])

    assert merged.provenance[("commands",)] == (
        origin(system, 1),
        origin(user, 3),
        origin(project, 1),
    )
    assert merged.provenance[("commands", "up")] == (
        origin(system, 2),
        origin(user, 4),
        origin(project, 2),
    )


def test_a_value_that_one_layer_sets_has_one_origin(tmp_path: Path) -> None:
    system, user, project = three_layers(tmp_path)

    merged = merge([system, user, project])

    assert merged.provenance[("commands", "up", "kind")] == (origin(system, 3),)
    assert merged.provenance[("settings", "output", "color")] == (origin(user, 2),)


def test_a_list_that_replaces_another_has_both_origins_and_its_items_one(
    tmp_path: Path,
) -> None:
    system = load(
        tmp_path,
        "system",
        """\
        commands:
          up:
            run: [docker, compose, up, --detach]
        """,
    )
    user = load(
        tmp_path,
        "user",
        """\
        commands:
          up:
            run:
              - podman
              - compose
        """,
    )

    merged = merge([system, user])

    run = ("commands", "up", "run")
    assert merged.provenance[run] == (origin(system, 3), origin(user, 3))
    assert merged.provenance[(*run, 0)] == (origin(user, 4),)
    assert merged.provenance[(*run, 1)] == (origin(user, 5),)
    assert (*run, 2) not in merged.provenance


def test_the_key_paths_inside_a_replaced_value_disappear_with_it(
    tmp_path: Path,
) -> None:
    system = load(
        tmp_path,
        "system",
        """\
        aliases:
          st:
            to: git status
            description: Status
        """,
    )
    user = load(tmp_path, "user", "aliases:\n  st: git status -s\n")
    project = load(
        tmp_path,
        "project",
        """\
        aliases:
          st:
            to: git status -sb
        """,
    )

    merged = merge([system, user, project])

    assert merged.data == {"aliases": {"st": {"to": "git status -sb"}}}
    assert merged.provenance[("aliases", "st")] == (
        origin(system, 2),
        origin(user, 2),
        origin(project, 2),
    )
    assert merged.provenance[("aliases", "st", "to")] == (origin(project, 3),)
    assert ("aliases", "st", "description") not in merged.provenance


def test_the_provenance_has_every_key_path_of_the_data_in_order(
    tmp_path: Path,
) -> None:
    system = load(
        tmp_path,
        "system",
        """\
        settings: {app: {code: flex-cli}}
        commands:
          up:
            kind: exec
            run: [docker, compose, up]
            env: {A: "1"}
          down: {kind: exec, run: [make, down]}
        aliases:
          st: {to: git status}
        """,
    )
    user = load(
        tmp_path,
        "user",
        """\
        commands:
          up:
            run: [podman, compose, up]
            env: null
            params:
              service: {choices: [{value: web}, [db, cache]]}
          down: make down
          logs: {kind: exec, run: [make, logs]}
        aliases:
          st: git status
        settings: null
        """,
    )

    merged = merge([system, user])

    assert list(merged.provenance) == list(key_paths(merged.data))
    assert all(merged.provenance.values())


def test_a_value_without_a_position_has_an_origin_without_a_line() -> None:
    file = Path("commands.yml")
    document = SourcedDocument(
        file,
        {"commands": {"up": {"run": ["make"]}}},
        {("commands",): Position(1, 1)},
        "user",
    )

    merged = merge([document])

    assert merged.provenance == {
        ("commands",): (Origin(file, 1, "user"),),
        ("commands", "up"): (Origin(file, None, "user"),),
        ("commands", "up", "run"): (Origin(file, None, "user"),),
        ("commands", "up", "run", 0): (Origin(file, None, "user"),),
    }
