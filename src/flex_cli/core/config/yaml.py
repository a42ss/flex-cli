"""Load YAML configuration files with the position of every value.

`load_yaml` parses a file with PyYAML's pure-Python `SafeLoader`: the C loader
crashes on CPython 3.15 prereleases (see `flex_ansible`). It builds the same values
as `yaml.safe_load`, YAML 1.1 scalars included (`yes` is `True`, `2024-01-31` a
date), and records where each mapping key and list item is written, so that later
steps can name the file and line of a value in errors and provenance (ADR-0010
rules 4 and 5).
"""

import json
import re
from collections.abc import Hashable, Mapping
from dataclasses import KW_ONLY, dataclass
from pathlib import Path
from typing import Any, NamedTuple, TypeAlias

import yaml
from yaml.nodes import MappingNode, Node, ScalarNode, SequenceNode
from yaml.reader import ReaderError

from ..errors import ConfigurationError

KeyPath: TypeAlias = tuple[Hashable, ...]
"""The path from the top level of a document to a value.

Each element is a mapping key or a list index: `("commands", "up", "run", 0)` is the
first item of the list under `commands:`, `up:` and `run:`, and `()` is the top
level. Keys are the values that YAML gives them, so `on:` gives `True` and `8080:`
gives `8080`; the value that holds the next element tells a key from an index.
`format_key_path` writes a key path as messages show it, `commands.up.run[0]`.
"""

MAX_ALIASED_VALUES = 100_000
"""How many values the aliases and merge keys of one document may copy.

Without a limit, a small file that repeats its anchors over and over ("billion
laughs") would expand into billions of values.
"""

_MAP = "tag:yaml.org,2002:map"
_SEQ = "tag:yaml.org,2002:seq"
_NULL = "tag:yaml.org,2002:null"
_MERGE = "tag:yaml.org,2002:merge"  # The key `<<`.
_VALUE = "tag:yaml.org,2002:value"  # The key `=`, which yaml.safe_load reads as text.
# The line breaks that PyYAML counts in its line numbers.
_LINE_BREAK = re.compile("\r\n|[\n\r\x85\u2028\u2029]")
# A key that format_key_path writes as it is, after a dot.
_PLAIN_KEY = re.compile(r'[^\s.\[\]"\\]+')


class Position(NamedTuple):
    """Where a value is written in a file: its line and column, both from 1."""

    line: int
    column: int


@dataclass(frozen=True)
class ConfigurationWarning:
    """A problem in a configuration file that doesn't stop it from loading.

    `line` is None when the warning is about a whole file or directory. `str()`
    gives `<file>:<line>: <message>`, as for `ConfigurationError`, or
    `<file>: <message>` without a line.
    """

    message: str
    _: KW_ONLY
    file: Path
    line: int | None = None

    def __str__(self) -> str:
        location = self.file if self.line is None else f"{self.file}:{self.line}"
        return f"{location}: {self.message}"


@dataclass(frozen=True)
class YamlDocument:
    """A YAML file whose top level is a mapping.

    Attributes:
        file: The file, as given to `load_yaml`.
        data: The values, equal to what `yaml.safe_load` returns. Each alias
            (`*name`) and merge key (`<<`) gets its own copy of the mappings and
            lists that it repeats.
        positions: The position of every value in `data`, by key path (see
            `KeyPath`): for a value in a mapping, the position of its key; for a
            list item, the position of the item; for `()`, the position of the top
            level. A value that an alias or a merge key copies has the positions of
            the anchored value (`&name`).
        warnings: A warning for each repeated key, in line order.
    """

    file: Path
    data: Mapping[Hashable, Any]
    positions: Mapping[KeyPath, Position]
    warnings: tuple[ConfigurationWarning, ...] = ()


def load_yaml(path: Path) -> YamlDocument:
    """Read the YAML file `path`, whose top level must be a mapping.

    A key that a mapping repeats keeps its last value, as with `yaml.safe_load`, and
    gets a warning. A key that replaces a key of a merge key (`<<`) gets none.

    Raises `ConfigurationError`, naming the file and the line, when the file isn't
    UTF-8, isn't valid YAML, holds more than one document, or its top level isn't a
    mapping. Raises `OSError` when the file can't be read.
    """
    raw = path.read_bytes()
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as error:
        valid = raw[: error.start].decode("utf-8")
        raise ConfigurationError(
            f"invalid UTF-8 ({error.reason})",
            file=path,
            line=_line_at(valid, len(valid)),
        ) from error
    loader: yaml.SafeLoader | None = None
    try:
        loader = yaml.SafeLoader(text)
        root = _top_level(loader.get_single_node(), path)
        return _Builder(loader, path).document(root)
    except yaml.MarkedYAMLError as error:
        raise _syntax_error(error, path) from error
    except ReaderError as error:  # A character that YAML doesn't allow.
        message = str(error).partition("\n")[0]
        line = _line_at(text, error.position)
        raise ConfigurationError(message, file=path, line=line) from error
    except RecursionError as error:
        line = 1 if loader is None else loader.line + 1
        raise ConfigurationError(
            "the document is nested too deeply", file=path, line=line
        ) from error
    finally:
        if loader is not None:
            loader.dispose()


def format_key_path(path: KeyPath) -> str:
    """Write a key path as errors and provenance show it: `commands.up.run[0]`.

    String keys are joined with dots and list indices are written in brackets. A key
    that is empty, isn't printable, or contains whitespace, a dot, a bracket, `"` or
    a backslash is written in brackets as a JSON string: `commands["docker.compose"]`.
    A key that isn't a string is written in brackets as YAML writes it, such as
    `[true]`, `[null]` or `[2024-01-31]`; an integer key reads like a list index. The
    top level `()` is the empty string.
    """
    parts: list[str] = []
    for element in path:
        if isinstance(element, str):
            if element.isprintable() and _PLAIN_KEY.fullmatch(element):
                parts.append(f".{element}" if parts else element)
            else:
                quoted = json.dumps(element, ensure_ascii=not element.isprintable())
                parts.append(f"[{quoted}]")
        elif isinstance(element, bool) or element is None:
            parts.append(f"[{json.dumps(element)}]")
        else:
            parts.append(f"[{element}]")
    return "".join(parts)


class _Builder:
    """Builds the values of a composed document and records their positions."""

    def __init__(self, loader: yaml.SafeLoader, file: Path) -> None:
        self._loader = loader
        self._file = file
        self._positions: dict[KeyPath, Position] = {}
        self._warnings: list[ConfigurationWarning] = []
        self._building: set[Node] = set()  # The mappings and lists being built.
        self._built: set[Node] = set()
        self._copies = 0

    def document(self, root: MappingNode) -> YamlDocument:
        self._check_keys(root)
        self._positions[()] = _position(root)
        data = self._value(root, ())
        warnings = sorted(self._warnings, key=lambda warning: warning.line or 0)
        return YamlDocument(self._file, data, self._positions, tuple(warnings))

    def _check_keys(self, root: Node) -> None:
        """Check the keys of every mapping as the file writes them.

        Runs before the merge keys are applied, so that a key that overrides a
        merged key isn't a repeated key. Checks a mapping once, however often
        aliases repeat it.
        """
        seen: set[Node] = set()
        pending = [root]
        while pending:
            node = pending.pop()
            if node in seen:
                continue
            seen.add(node)
            if isinstance(node, MappingNode):
                if node.tag == _MAP:
                    self._check_mapping_keys(node)
                pending.extend(value_node for _, value_node in node.value)
            elif isinstance(node, SequenceNode):
                pending.extend(node.value)

    def _check_mapping_keys(self, node: MappingNode) -> None:
        previous: dict[Hashable, Node] = {}
        for key_node, _ in node.value:
            if key_node.tag == _MERGE:
                continue
            key = self._key(key_node)
            if key in previous:
                self._warnings.append(
                    ConfigurationWarning(
                        f"duplicate key {key!r} replaces the value on line "
                        f"{_position(previous[key]).line}",
                        file=self._file,
                        line=_position(key_node).line,
                    )
                )
            previous[key] = key_node

    def _value(self, node: Node, path: KeyPath | None) -> Any:
        """Build the value of `node`, recording the positions in it at `path`.

        Records nothing when `path` is None, for a value that a repeated key
        replaces.
        """
        if node in self._building:
            raise self._error("the value contains an alias to itself", node)
        if node in self._built:
            self._copies += 1
            if self._copies > MAX_ALIASED_VALUES:
                raise self._error(
                    f"aliases copy more than {MAX_ALIASED_VALUES} values", node
                )
        self._built.add(node)
        if isinstance(node, MappingNode) and node.tag == _MAP:
            return self._mapping(node, path)
        if isinstance(node, SequenceNode) and node.tag == _SEQ:
            return self._sequence(node, path)
        return self._construct(node)

    def _mapping(self, node: MappingNode, path: KeyPath | None) -> dict[Hashable, Any]:
        self._building.add(node)
        self._loader.flatten_mapping(node)  # Applies the merge keys as safe_load does.
        keys = [self._key(key_node) for key_node, _ in node.value]
        last = {key: index for index, key in enumerate(keys)}
        data: dict[Hashable, Any] = {}
        for index, (key, (key_node, value_node)) in enumerate(
            zip(keys, node.value, strict=True)
        ):
            if last[key] == index:
                child = self._record(path, key, key_node)
                data[key] = self._value(value_node, child)
            elif value_node in self._built:
                data[key] = None  # Keeps the key in its place; the last value wins.
            else:
                # A value that a repeated key replaces: built for its errors only.
                data[key] = self._value(value_node, None)
        self._building.remove(node)
        return data

    def _sequence(self, node: SequenceNode, path: KeyPath | None) -> list[Any]:
        self._building.add(node)
        items = [
            self._value(item_node, self._record(path, index, item_node))
            for index, item_node in enumerate(node.value)
        ]
        self._building.remove(node)
        return items

    def _record(
        self, path: KeyPath | None, element: Hashable, node: Node
    ) -> KeyPath | None:
        """Record the position of `node` at `path` + `element`; return that path."""
        if path is None:
            return None
        child = (*path, element)
        self._positions[child] = _position(node)
        return child

    def _key(self, node: Node) -> Hashable:
        # flatten_mapping makes the key "=" a string; _check_keys runs before it.
        key = node.value if node.tag == _VALUE else self._construct(node)
        if not isinstance(key, Hashable):
            raise self._error(
                "a key must be a scalar, not a sequence or a mapping", node
            )
        return key

    def _construct(self, node: Node) -> Any:
        """Build a scalar, or a value with another tag, as yaml.safe_load does."""
        try:
            return self._loader.construct_object(node, deep=True)
        except (ValueError, LookupError, AttributeError) as error:
            # A scalar that its type can't read, such as the timestamp 2024-13-45.
            kind = node.tag.rpartition(":")[2]
            text = f" {node.value!r}" if isinstance(node, ScalarNode) else ""
            raise self._error(f"invalid {kind}{text}: {error}", node) from error

    def _error(self, message: str, node: Node) -> ConfigurationError:
        return ConfigurationError(message, file=self._file, line=_position(node).line)


def _top_level(root: Node | None, file: Path) -> MappingNode:
    """Return the top-level node if it is a mapping, or raise `ConfigurationError`."""
    if isinstance(root, MappingNode) and root.tag == _MAP:
        return root
    if root is None or (
        isinstance(root, ScalarNode) and root.tag == _NULL and not root.value
    ):
        raise ConfigurationError(
            "the top level must be a mapping, but the document is empty",
            file=file,
            line=1,
        )
    if isinstance(root, SequenceNode):
        found = "a sequence"
    elif isinstance(root, ScalarNode):
        found = "a scalar"
    else:
        found = f"a value tagged {root.tag}"
    raise ConfigurationError(
        f"the top level must be a mapping, not {found}",
        file=file,
        line=_position(root).line,
    )


def _syntax_error(error: yaml.MarkedYAMLError, file: Path) -> ConfigurationError:
    """Convert a PyYAML error: its context and its problem, on one line.

    The line is the line of the problem. The context names its own line when it
    starts on another one.
    """
    mark = error.problem_mark or error.context_mark
    line = 1 if mark is None else mark.line + 1
    context = error.context
    if context and error.context_mark and error.context_mark.line + 1 != line:
        context = f"{context} on line {error.context_mark.line + 1}"
    message = ", ".join(part for part in (context, error.problem) if part)
    return ConfigurationError(message or "invalid YAML", file=file, line=line)


def _position(node: Node) -> Position:
    mark = node.start_mark
    return Position(mark.line + 1, mark.column + 1)


def _line_at(text: str, index: int) -> int:
    """The line, from 1, of the character at `index` in `text`, as PyYAML counts."""
    return len(_LINE_BREAK.findall(text, 0, index)) + 1
