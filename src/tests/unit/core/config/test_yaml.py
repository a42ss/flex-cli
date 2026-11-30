"""Tests of flex_cli.core.config.yaml: YAML files with the position of every value."""

import datetime
import textwrap
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml

from flex_cli.core.config.yaml import (
    ConfigurationWarning,
    KeyPath,
    Position,
    format_key_path,
    load_yaml,
)
from flex_cli.core.errors import ConfigurationError

pytestmark = pytest.mark.unit


def invalid_month_message() -> str:
    """Python's own message for month 13, whose wording changed in Python 3.14."""
    try:
        datetime.date(2024, 13, 31)
    except ValueError as error:
        return str(error)
    raise AssertionError("datetime.date accepted month 13")


INVALID_MONTH = invalid_month_message()


def write_yaml(directory: Path, text: str) -> Path:
    """Write the dedented `text` to `<directory>/config.yaml` and return its path."""
    path = directory / "config.yaml"
    path.write_bytes(textwrap.dedent(text).encode("utf-8"))
    return path


def key_paths(value: Any, path: KeyPath = ()) -> Iterator[KeyPath]:
    """The key path of `value` and of every key and list item in it."""
    yield path
    if isinstance(value, dict):
        for key, item in value.items():
            yield from key_paths(item, (*path, key))
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from key_paths(item, (*path, index))


def ordered(value: Any) -> Any:
    """`value` with every dict replaced by its list of items, to compare key order."""
    if isinstance(value, dict):
        return [(key, ordered(item)) for key, item in value.items()]
    if isinstance(value, list):
        return [ordered(item) for item in value]
    return value


def load_error(path: Path) -> ConfigurationError:
    with pytest.raises(ConfigurationError) as raised:
        load_yaml(path)
    return raised.value


# Values


SAFE_LOAD_CASES = [
    pytest.param(
        """\
        app:
          code: lcli
        commands:
          up:
            kind: exec
            run: [docker, compose, up]
          logs:
            params:
              - name: service
                required: true
        """,
        id="nested",
    ),
    pytest.param(
        """\
        booleans: [yes, No, on, OFF, true, False]
        nulls: [~, null, ""]
        numbers: [0x1F, 017, 0b101, 1_000, 1:30, "1:30", 1.5, 1e3, .inf, -.5]
        dates: [2024-01-31, 2024-01-31 10:30:00 +01:00]
        binary: !!binary aGVsbG8=
        """,
        id="yaml-1.1-scalars",
    ),
    pytest.param(
        """\
        on: switch
        8080: port
        null: nothing
        3.5: version
        2024-01-31: date
        """,
        id="keys-that-are-not-strings",
    ),
    pytest.param(
        """\
        defaults: &defaults
          shell: bash
          env: {A: "1"}
        one: *defaults
        two:
          <<: *defaults
          shell: zsh
        three:
          <<: [*defaults, {cwd: /tmp}]
        """,
        id="anchors-aliases-and-merge-keys",
    ),
    pytest.param(
        """\
        literal: |
          line one
          line two
        folded: >
          one
          two
        quoted: "tab\\there"
        flow: {a: [1, 2], b: {c: d}}
        empty: {}
        """,
        id="block-scalars-and-flow-style",
    ),
    pytest.param(
        """\
        set: !!set {a, b}
        omap: !!omap [{a: 1}, {b: 2}]
        """,
        id="other-tags",
    ),
    pytest.param(
        """\
        first: &first {x: 1}
        second: &second
          <<: *first
          x: 2
        third:
          <<: *second
        """,
        id="merge-of-a-merging-mapping",
    ),
    pytest.param("=: equals\n", id="equals-key"),
    pytest.param("up: 1\ndown: 2\nup: 3\n", id="repeated-key"),
]


@pytest.mark.parametrize("text", SAFE_LOAD_CASES)
def test_values_are_equal_to_what_safe_load_returns(tmp_path: Path, text: str) -> None:
    path = write_yaml(tmp_path, text)

    data = load_yaml(path).data

    expected = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert ordered(data) == ordered(expected)


def test_scalars_follow_yaml_1_1(tmp_path: Path) -> None:
    path = write_yaml(
        tmp_path,
        """\
        confirm: yes
        color: off
        mode: 0755
        since: 2024-01-31
        on: true
        """,
    )

    assert load_yaml(path).data == {
        "confirm": True,
        "color": False,
        "mode": 0o755,
        "since": datetime.date(2024, 1, 31),
        True: True,
    }


def test_windows_line_endings_give_the_same_values(tmp_path: Path) -> None:
    text = "script: |\r\n  make\r\n  make test\r\nname: 'two\r\n  lines'\r\n"
    path = tmp_path / "config.yaml"
    path.write_bytes(text.encode("utf-8"))

    document = load_yaml(path)

    assert document.data == {"script": "make\nmake test\n", "name": "two lines"}
    assert document.positions[("name",)] == (4, 1)


def test_a_byte_order_mark_is_ignored(tmp_path: Path) -> None:
    path = tmp_path / "config.yaml"
    path.write_bytes("\ufeffup: 1\n".encode())

    document = load_yaml(path)

    assert document.data == {"up": 1}
    assert document.positions[("up",)] == (1, 1)


def test_the_document_names_its_file(tmp_path: Path) -> None:
    path = write_yaml(tmp_path, "up: 1\n")

    assert load_yaml(path).file == path


def test_aliases_copy_the_values_they_repeat(tmp_path: Path) -> None:
    path = write_yaml(
        tmp_path,
        """\
        defaults: &defaults {env: {A: "1"}}
        up: *defaults
        """,
    )

    data = load_yaml(path).data

    assert data["up"] == data["defaults"]
    assert data["up"] is not data["defaults"]
    assert data["up"]["env"] is not data["defaults"]["env"]


# Positions


def test_positions_of_nested_keys(tmp_path: Path) -> None:
    path = write_yaml(
        tmp_path,
        """\
        commands:
          up:
            kind: exec
            description: Start the services
          down: {kind: exec}
        """,
    )

    positions = load_yaml(path).positions

    assert positions == {
        (): (1, 1),
        ("commands",): (1, 1),
        ("commands", "up"): (2, 3),
        ("commands", "up", "kind"): (3, 5),
        ("commands", "up", "description"): (4, 5),
        ("commands", "down"): (5, 3),
        ("commands", "down", "kind"): (5, 10),
    }
    assert positions[("commands", "up", "kind")] == Position(line=3, column=5)


def test_positions_of_list_items_and_of_the_keys_in_them(tmp_path: Path) -> None:
    path = write_yaml(
        tmp_path,
        """\
        steps:
          - build
          - name: test
            run: [pytest, -q]
          -
            - nested
        flow: [a, {b: c}]
        """,
    )

    positions = load_yaml(path).positions

    assert positions == {
        (): (1, 1),
        ("steps",): (1, 1),
        ("steps", 0): (2, 5),
        ("steps", 1): (3, 5),
        ("steps", 1, "name"): (3, 5),
        ("steps", 1, "run"): (4, 5),
        ("steps", 1, "run", 0): (4, 11),
        ("steps", 1, "run", 1): (4, 19),
        ("steps", 2): (6, 5),
        ("steps", 2, 0): (6, 7),
        ("flow",): (7, 1),
        ("flow", 0): (7, 8),
        ("flow", 1): (7, 11),
        ("flow", 1, "b"): (7, 12),
    }


def test_the_top_level_is_where_its_first_key_is(tmp_path: Path) -> None:
    path = write_yaml(
        tmp_path,
        """\
        # Commands of the project
        ---
        version: 2
        """,
    )

    document = load_yaml(path)

    assert document.positions[()] == (3, 1)
    assert document.positions[("version",)] == (3, 1)


def test_keys_that_are_not_strings_keep_their_value_in_the_key_path(
    tmp_path: Path,
) -> None:
    path = write_yaml(tmp_path, "on: switch\n8080: [port]\n")

    positions = load_yaml(path).positions

    assert positions[(True,)] == (1, 1)
    assert positions[(8080, 0)] == (2, 8)


def test_copied_values_have_the_positions_of_the_anchored_value(
    tmp_path: Path,
) -> None:
    path = write_yaml(
        tmp_path,
        """\
        defaults: &defaults
          shell: bash
        up:
          <<: *defaults
          run: [make]
        down:
          env: *defaults
        """,
    )

    positions = load_yaml(path).positions

    assert positions[("up", "shell")] == (2, 3)
    assert positions[("up", "run")] == (5, 3)
    assert positions[("down", "env")] == (7, 3)
    assert positions[("down", "env", "shell")] == (2, 3)


def test_a_key_that_overrides_a_merged_key_has_its_own_positions(
    tmp_path: Path,
) -> None:
    path = write_yaml(
        tmp_path,
        """\
        base: &base
          env: {A: "1"}
        up:
          <<: *base
          env: {B: "2"}
        """,
    )

    document = load_yaml(path)

    assert document.data["up"] == {"env": {"B": "2"}}
    assert document.positions[("up", "env")] == (5, 3)
    assert document.positions[("up", "env", "B")] == (5, 9)
    assert ("up", "env", "A") not in document.positions
    assert document.warnings == ()


def test_a_repeated_key_has_the_positions_of_its_last_value(tmp_path: Path) -> None:
    path = write_yaml(
        tmp_path,
        """\
        up:
          kind: exec
          run: [a]
        up:
          kind: shell
        """,
    )

    document = load_yaml(path)

    assert document.positions == {
        (): (1, 1),
        ("up",): (4, 1),
        ("up", "kind"): (5, 3),
    }


def test_every_value_has_a_position(tmp_path: Path) -> None:
    path = write_yaml(
        tmp_path,
        """\
        defaults: &defaults
          env: {A: "1"}
          params: [{name: a}, {name: b}]
        commands:
          up:
            <<: *defaults
            run: [docker, compose, up]
          down: *defaults
          up:
            steps: [[a, b], {c: [d]}]
        """,
    )

    document = load_yaml(path)

    assert set(document.positions) == set(key_paths(document.data))


# Warnings


def test_a_repeated_key_warns_and_keeps_the_last_value(tmp_path: Path) -> None:
    path = write_yaml(
        tmp_path,
        """\
        commands:
          up:
            run: [docker, compose, up]
          up:
            run: [podman, compose, up]
        """,
    )

    document = load_yaml(path)

    assert document.data == {"commands": {"up": {"run": ["podman", "compose", "up"]}}}
    assert document.warnings == (
        ConfigurationWarning(
            "duplicate key 'up' replaces the value on line 2", file=path, line=4
        ),
    )
    assert str(document.warnings[0]) == (
        f"{path}:4: duplicate key 'up' replaces the value on line 2"
    )


def test_each_repetition_warns_in_line_order(tmp_path: Path) -> None:
    path = write_yaml(
        tmp_path,
        """\
        up:
          kind: exec
          kind: shell
        up: 2
        list:
          - {a: 1, a: 2}
        up: 3
        """,
    )

    document = load_yaml(path)

    assert document.data == {"up": 3, "list": [{"a": 2}]}
    assert [(warning.line, warning.message) for warning in document.warnings] == [
        (3, "duplicate key 'kind' replaces the value on line 2"),
        (4, "duplicate key 'up' replaces the value on line 1"),
        (6, "duplicate key 'a' replaces the value on line 6"),
        (7, "duplicate key 'up' replaces the value on line 4"),
    ]


def test_keys_that_yaml_reads_as_equal_values_are_repeated(tmp_path: Path) -> None:
    path = write_yaml(tmp_path, "on: 1\ntrue: 2\n")

    document = load_yaml(path)

    assert document.data == {True: 2}
    assert [warning.line for warning in document.warnings] == [2]


def test_a_repeated_key_in_an_aliased_mapping_warns_once(tmp_path: Path) -> None:
    path = write_yaml(
        tmp_path,
        """\
        defaults: &defaults {shell: sh, shell: bash}
        up: *defaults
        down: *defaults
        """,
    )

    document = load_yaml(path)

    assert document.data["down"] == {"shell": "bash"}
    assert [warning.line for warning in document.warnings] == [1]


def test_a_warning_without_a_line_names_the_file() -> None:
    warning = ConfigurationWarning("is deprecated", file=Path("/home/me/.lcli"))

    assert warning.line is None
    assert str(warning) == "/home/me/.lcli: is deprecated"


# Errors


def test_a_syntax_error_names_the_file_and_line(tmp_path: Path) -> None:
    path = write_yaml(
        tmp_path,
        """\
        commands:
          up:
            run: docker: compose
        """,
    )

    error = load_error(path)

    assert str(error).startswith(f"{path}:3:")
    assert str(error) == f"{path}:3: mapping values are not allowed here"
    assert (error.file, error.line, error.key_path) == (path, 3, None)
    assert error.exit_code == 2


@pytest.mark.parametrize(
    ("text", "line", "message"),
    [
        pytest.param(
            "up: 1\ndown: 'open\nlogs: 3\n",
            4,
            "while scanning a quoted scalar on line 2, found unexpected end of stream",
            id="context-on-another-line",
        ),
        pytest.param(
            "up: 1\ndown\nlogs: 3\n",
            3,
            "while scanning a simple key on line 2, could not find expected ':'",
            id="missing-colon",
        ),
        pytest.param(
            "up:\n\tkind: exec\n",
            2,
            "while scanning for the next token, found character '\\t' that cannot "
            "start any token",
            id="tab",
        ),
        pytest.param(
            "up: 1\n---\ndown: 2\n",
            2,
            "expected a single document in the stream on line 1, "
            "but found another document",
            id="two-documents",
        ),
        pytest.param(
            "up: 1\ndown: *defaults\n",
            2,
            "found undefined alias 'defaults'",
            id="undefined-alias",
        ),
        pytest.param(
            "up: 1\ndown: !vault secret\n",
            2,
            "could not determine a constructor for the tag '!vault'",
            id="unknown-tag",
        ),
        pytest.param(
            "up: 1\n? [a, b]\n: 2\n",
            2,
            "a key must be a scalar, not a sequence or a mapping",
            id="unhashable-key",
        ),
        pytest.param(
            "up: 1\nsince: 2024-13-31\n",
            2,
            f"invalid timestamp '2024-13-31': {INVALID_MONTH}",
            id="invalid-scalar",
        ),
        pytest.param(
            "up: 1\ndown: &down\n  again: *down\n",
            2,
            "the value contains an alias to itself",
            id="recursive-mapping",
        ),
        pytest.param(
            "up: &up [1, *up]\n",
            1,
            "the value contains an alias to itself",
            id="recursive-list",
        ),
        pytest.param(
            "up: " + "[" * 5000 + "]" * 5000 + "\n",
            1,
            "the document is nested too deeply",
            id="too-deep",
        ),
    ],
)
def test_invalid_yaml_names_the_file_and_line(
    tmp_path: Path, text: str, line: int, message: str
) -> None:
    path = tmp_path / "config.yaml"
    path.write_text(text, encoding="utf-8")

    error = load_error(path)

    assert str(error) == f"{path}:{line}: {message}"
    assert (error.file, error.line) == (path, line)


def test_python_tags_run_no_code(tmp_path: Path) -> None:
    created = tmp_path / "created"
    path = write_yaml(tmp_path, f"up: !!python/object/apply:os.mkdir ['{created}']\n")

    error = load_error(path)

    assert error.line == 1
    assert "could not determine a constructor" in str(error)
    assert not created.exists()


@pytest.mark.parametrize(
    ("text", "line", "message"),
    [
        pytest.param(
            "- up\n- down\n",
            1,
            "the top level must be a mapping, not a sequence",
            id="sequence",
        ),
        pytest.param(
            "# Commands\nup\n",
            2,
            "the top level must be a mapping, not a scalar",
            id="scalar",
        ),
        pytest.param(
            "null\n", 1, "the top level must be a mapping, not a scalar", id="null"
        ),
        pytest.param(
            "!!set {up, down}\n",
            1,
            "the top level must be a mapping, not a value tagged tag:yaml.org,2002:set",
            id="set",
        ),
        pytest.param(
            "",
            1,
            "the top level must be a mapping, but the document is empty",
            id="empty-file",
        ),
        pytest.param(
            "# up: 1\n# down: 2\n",
            1,
            "the top level must be a mapping, but the document is empty",
            id="only-comments",
        ),
        pytest.param(
            "---\n# up: 1\n",
            1,
            "the top level must be a mapping, but the document is empty",
            id="empty-document",
        ),
    ],
)
def test_a_top_level_that_is_not_a_mapping_is_an_error(
    tmp_path: Path, text: str, line: int, message: str
) -> None:
    path = tmp_path / "config.yaml"
    path.write_text(text, encoding="utf-8")

    error = load_error(path)

    assert str(error) == f"{path}:{line}: {message}"


def test_a_file_that_is_not_utf_8_names_the_line(tmp_path: Path) -> None:
    path = tmp_path / "config.yaml"
    path.write_bytes(b"up: 1\ndown: caf\xe9\n")

    error = load_error(path)

    assert str(error) == f"{path}:2: invalid UTF-8 (invalid continuation byte)"


def test_a_character_that_yaml_forbids_names_the_line(tmp_path: Path) -> None:
    path = tmp_path / "config.yaml"
    path.write_bytes(b"up: 1\r\ndown: \x00\r\n")

    error = load_error(path)

    assert str(error) == (
        f"{path}:2: unacceptable character #x0000: special characters are not allowed"
    )


def test_aliases_may_copy_up_to_the_limit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("flex_cli.core.config.yaml.MAX_ALIASED_VALUES", 3)
    # The alias copies the list and its two items.
    path = write_yaml(tmp_path, "up: &up [1, 2]\ndown: *up\n")

    assert load_yaml(path).data == {"up": [1, 2], "down": [1, 2]}


def test_aliases_that_copy_more_values_than_the_limit_are_an_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("flex_cli.core.config.yaml.MAX_ALIASED_VALUES", 3)
    path = write_yaml(tmp_path, "up: &up [1, 2]\ndown: [*up, *up]\n")

    error = load_error(path)

    assert str(error) == f"{path}:1: aliases copy more than 3 values"


def test_merged_values_that_a_key_replaces_are_not_copied(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("flex_cli.core.config.yaml.MAX_ALIASED_VALUES", 3)
    path = write_yaml(
        tmp_path,
        """\
        base: &base {env: [1, 2, 3], shell: sh}
        up: {<<: *base, env: []}
        """,
    )

    assert load_yaml(path).data["up"] == {"env": [], "shell": "sh"}


def test_an_invalid_value_that_a_repeated_key_replaces_is_an_error(
    tmp_path: Path,
) -> None:
    path = write_yaml(tmp_path, "since: 2024-13-31\nsince: 2024-01-31\n")

    error = load_error(path)

    assert str(error) == f"{path}:1: invalid timestamp '2024-13-31': {INVALID_MONTH}"


def test_a_billion_laughs_document_is_an_error(tmp_path: Path) -> None:
    lines = ["a0: &a0 [" + ", ".join(["lol"] * 10) + "]"]
    lines += [
        f"a{level}: &a{level} [" + ", ".join([f"*a{level - 1}"] * 10) + "]"
        for level in range(1, 9)
    ]
    path = write_yaml(tmp_path, "\n".join(lines) + "\n")

    error = load_error(path)

    assert str(error).endswith(": aliases copy more than 100000 values")


def test_a_file_that_cannot_be_read_raises_os_error(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        load_yaml(tmp_path / "missing.yaml")


# Key paths as text


@pytest.mark.parametrize(
    ("path", "text"),
    [
        pytest.param((), "", id="top-level"),
        pytest.param(("version",), "version", id="one-key"),
        pytest.param(("commands", "up", "run", 0), "commands.up.run[0]", id="nested"),
        pytest.param(("steps", 2, 0), "steps[2][0]", id="list-in-a-list"),
        pytest.param((0, "name"), "[0].name", id="starts-with-an-index"),
        pytest.param(
            ("commands", "web-1_x", "café"), "commands.web-1_x.café", id="plain-keys"
        ),
        pytest.param(
            ("commands", "docker.compose", "run"),
            'commands["docker.compose"].run',
            id="key-with-a-dot",
        ),
        pytest.param(("a.b", "c"), '["a.b"].c', id="starts-with-a-quoted-key"),
        pytest.param(("variables", "my var"), 'variables["my var"]', id="space"),
        pytest.param(("variables", ""), 'variables[""]', id="empty-key"),
        pytest.param(("x", "a[0]"), 'x["a[0]"]', id="brackets"),
        pytest.param(("x", 'say "hi"'), 'x["say \\"hi\\""]', id="quotes"),
        pytest.param(("x", "back\\slash"), 'x["back\\\\slash"]', id="backslash"),
        pytest.param(("x", "two\nlines"), 'x["two\\nlines"]', id="newline"),
        pytest.param(("x", "a\u2028b"), 'x["a\\u2028b"]', id="not-printable"),
        pytest.param(("on", True), "on[true]", id="boolean-key"),
        pytest.param((False,), "[false]", id="false-key"),
        pytest.param(("x", None), "x[null]", id="null-key"),
        pytest.param(("ports", 8080), "ports[8080]", id="integer-key"),
        pytest.param(("x", 1.5), "x[1.5]", id="float-key"),
        pytest.param(("x", datetime.date(2024, 1, 31)), "x[2024-01-31]", id="date"),
    ],
)
def test_format_key_path(path: KeyPath, text: str) -> None:
    assert format_key_path(path) == text


def test_a_key_path_from_a_document_formats_as_it_is_written(tmp_path: Path) -> None:
    path = write_yaml(
        tmp_path,
        """\
        commands:
          docker.compose:
            run: [docker, compose]
        """,
    )

    paths = [format_key_path(key_path) for key_path in load_yaml(path).positions]

    assert paths == [
        "",
        "commands",
        'commands["docker.compose"]',
        'commands["docker.compose"].run',
        'commands["docker.compose"].run[0]',
        'commands["docker.compose"].run[1]',
    ]
