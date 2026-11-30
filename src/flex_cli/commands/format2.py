"""Read configuration files in format 2 (ADR-0011 rules 2 to 6).

`read_format2` validates a document with `Draft202012Validator` against
`schema/format-2.json` and returns its data, ready to merge with the other layers.
Every error of the document is reported at once: `ConfigurationErrors` holds a
`ConfigurationError` for each, with the file, the line and the key path.

A file may define a command partly, because the layers merge before the command tree
is built (ADR-0010 rule 4): a project can change one parameter default of a user's
command without repeating its kind. So:

- No key is required but `version`.
- A key set to null removes the key when merging; it isn't validated.
- The keys of a built-in kind are checked when the command gives its kind, and a
  command with `commands` but without `kind` is a group. Another command without
  `kind` may set the keys of any kind, and other keys, because another file may give
  its kind: the command tree checks the merged command (`kind` defaults to `group`
  when `commands` is present and is required otherwise).
- A command of a kind that a plugin adds is checked here for the keys of every kind,
  such as `description` and `params`, and with the plugin's schema when the command
  tree is built.
- The top level, commands and parameters never have keys that start with `_`, and
  names never start with it: the format-1 reader marks its internal keys that way.

Before validating, the reader checks what YAML can hold but JSON can't: keys that
aren't strings, such as `on:` (true) and `8080:`, and values such as dates, binary
data and sets.
"""

import datetime
import difflib
import functools
import json
from collections.abc import Iterable, Mapping
from importlib import resources
from typing import Any, cast

from ..core.config.yaml import KeyPath, Position, YamlDocument, format_key_path
from ..core.errors import ConfigurationError, ConfigurationErrors

_QUOTE_HINT = (
    "Put it in quotes to make it a string: without quotes, YAML reads yes, no, on, "
    "off, null, numbers and dates as other types."
)
_TYPE_NAMES = {
    "object": "a mapping",
    "array": "a list",
    "string": "a string",
    "integer": "an integer",
    "number": "a number",
    "boolean": "a boolean",
    "null": "null",
}
_JSON_VALUE = "a string, a number, a boolean, a list or a mapping"


def read_format2(document: YamlDocument) -> dict[str, Any]:
    """Validate the format-2 `document` and return its data, nulls included.

    Raises `ConfigurationErrors` with every error of the document, in line order.
    """
    errors = _Reader(document).errors()
    if errors:
        raise ConfigurationErrors(errors)
    return cast(dict[str, Any], dict(document.data))


@functools.cache
def format2_schema() -> Mapping[str, Any]:
    """The JSON Schema of format 2, `schema/format-2.json`, read once."""
    file = resources.files(__package__).joinpath("schema").joinpath("format-2.json")
    schema: dict[str, Any] = json.loads(file.read_text(encoding="utf-8"))
    return schema


@functools.cache
def _validator() -> Any:
    # Imported when first needed: a run that loads the cached configuration
    # validates nothing.
    from jsonschema import Draft202012Validator

    return Draft202012Validator(format2_schema())


@functools.cache
def _command_keys() -> frozenset[str]:
    """The keys of commands that ADR-0011 rule 4 defines, from the schema."""
    definitions = format2_schema()["$defs"]
    return frozenset(definitions["commonKeys"]["properties"]) | frozenset(
        definitions["builtinKeys"]["properties"]
    )


class _Reader:
    """Validates one document and collects its errors."""

    def __init__(self, document: YamlDocument) -> None:
        self._document = document
        # The errors with the position and key path that sort them, by line, key
        # path and message, so that an error reported twice is kept once.
        self._errors: dict[
            tuple[int, str, str], tuple[Position, str, ConfigurationError]
        ] = {}
        # The key paths of the values that the check before validating reported.
        self._reported: list[KeyPath] = []

    def errors(self) -> list[ConfigurationError]:
        """Validate the document; return its errors in line order."""
        try:
            data = self._checked(self._document.data, ())
            for error in _validator().iter_errors(data):
                self._schema_error(error)
        except RecursionError:
            self._add((), "the document is nested too deeply")
        entries = sorted(self._errors.values(), key=lambda entry: entry[:2])
        return [error for _, _, error in entries]

    def _checked(self, value: Any, path: KeyPath) -> Any:
        """Report what JSON can't hold in `value`; return a copy to validate.

        The copy leaves out the keys set to null and the keys that aren't strings.
        A value that JSON can't hold becomes `_UNSUPPORTED`, and null in a list.
        """
        if isinstance(value, Mapping):
            mapping: dict[str, Any] = {}
            for key, item in value.items():
                child = (*path, key)
                if not isinstance(key, str):
                    self._reported.append(child)
                    self._add(
                        path,
                        f"a key must be a string, not {_describe(key)}",
                        at=child,
                        hint=_QUOTE_HINT,
                    )
                elif item is not None:
                    checked = self._checked(item, child)
                    if checked is not _UNSUPPORTED:
                        mapping[key] = checked
            return mapping
        if isinstance(value, list):
            items = [
                self._checked(item, (*path, index)) for index, item in enumerate(value)
            ]
            return [None if item is _UNSUPPORTED else item for item in items]
        if value is None or isinstance(value, str | int | float):
            return value
        self._reported.append(path)
        hint = _QUOTE_HINT if isinstance(value, datetime.date) else None
        self._add(path, f"must be {_JSON_VALUE}, not {_describe(value)}", hint=hint)
        return _UNSUPPORTED

    def _schema_error(self, error: Any) -> None:
        """Report a jsonschema `ValidationError`, unless a reported value caused it."""
        path: KeyPath = tuple(error.absolute_path)
        schema = error.schema if isinstance(error.schema, Mapping) else {}
        instance = error.instance
        if "propertyNames" in error.absolute_schema_path:
            # An invalid key: the instance is the key, the path its mapping's.
            detail = schema.get("errorMessage", error.message)
            self._add(path, f"{instance!r} {detail}", at=(*path, instance))
        elif error.validator == "additionalProperties":
            allowed = list(schema.get("properties", {}))
            for key in instance:
                if key not in allowed:
                    message, hint = _unknown_key(key, allowed, schema)
                    self._add(path, message, at=(*path, key), hint=hint)
        elif error.validator == "required":
            for key in error.validator_value:
                if key not in instance and not self._caused_by_reported((*path, key)):
                    self._add(path, f"missing required key {key!r}")
        elif not self._caused_by_reported(path):
            message, hint = _value_message(error, schema)
            self._add(path, message, hint=hint)

    def _caused_by_reported(self, path: KeyPath) -> bool:
        return any(path[: len(reported)] == reported for reported in self._reported)

    def _add(
        self,
        path: KeyPath,
        message: str,
        *,
        at: KeyPath | None = None,
        hint: str | None = None,
    ) -> None:
        """Report `message` about the value at `path`, on the line of `at` or `path`."""
        position = self._position(path if at is None else at)
        key_path = format_key_path(path)
        error = ConfigurationError(
            message,
            file=self._document.file,
            line=position.line,
            key_path=key_path or None,
            hint=hint,
        )
        entry = (position, key_path, error)
        self._errors.setdefault((position.line, key_path, message), entry)

    def _position(self, path: KeyPath) -> Position:
        """The position of the value at `path`, or of the nearest value around it."""
        positions = self._document.positions
        while path and path not in positions:
            path = path[:-1]
        return positions.get(path, Position(1, 1))


class _Unsupported:
    """A value that JSON can't hold, in the copy that is validated."""


_UNSUPPORTED = _Unsupported()


def _unknown_key(
    key: str, allowed: list[str], schema: Mapping[str, Any]
) -> tuple[str, str | None]:
    """The message and hint for `key`, which `schema` doesn't allow."""
    if "kind" in allowed and key in _command_keys():
        return f"{key!r} doesn't apply to {schema['title']}", None
    matches = difflib.get_close_matches(key, allowed, n=1)
    return f"unknown key {key!r}", f"Did you mean {matches[0]!r}?" if matches else None


def _value_message(error: Any, schema: Mapping[str, Any]) -> tuple[str, str | None]:
    """The message and hint for an invalid value, from a jsonschema error."""
    keyword = error.validator
    instance = error.instance
    expected = error.validator_value
    if keyword == "type":
        types = [expected] if isinstance(expected, str) else list(expected)
        message = f"must be {_either(_TYPE_NAMES[name] for name in types)}"
        scalar = isinstance(instance, bool | int | float)
        hint = _QUOTE_HINT if "string" in types and scalar else None
        return f"{message}, not {_describe(instance)}", hint
    if keyword == "enum":
        options = _either(_literal(option) for option in expected)
        return f"must be {options}, not {_describe(instance)}", None
    if keyword == "const":
        return f"must be {_literal(expected)}, not {_describe(instance)}", None
    if keyword in ("minLength", "minItems") and expected == 1:
        return "must not be empty", None
    return schema.get("errorMessage", error.message), None


def _either(options: Iterable[str]) -> str:
    """`a`, `a or b`, `a, b or c`."""
    words = list(options)
    return words[0] if len(words) == 1 else f"{', '.join(words[:-1])} or {words[-1]}"


def _literal(value: Any) -> str:
    return repr(value) if isinstance(value, str) else json.dumps(value)


def _describe(value: object) -> str:
    """Name `value` in a message: `the integer 8080`, `a list`, `null`."""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return f"the boolean {json.dumps(value)}"
    if isinstance(value, int):
        return f"the integer {value}"
    if isinstance(value, float):
        return f"the number {value}"
    if isinstance(value, str):
        text = value if len(value) <= 40 else f"{value[:37]}..."
        return f"the string {text!r}"
    if isinstance(value, datetime.datetime):
        return f"the timestamp {value.isoformat(sep=' ')}"
    if isinstance(value, datetime.date):
        return f"the date {value.isoformat()}"
    names: dict[type, str] = {
        list: "a list",
        dict: "a mapping",
        bytes: "binary data",
        set: "a set",
    }
    return names.get(type(value), f"a value of type {type(value).__name__}")
