"""Cache the merged configuration in JSON files (ADR-0010 rule 11, ADR-0009 C-04).

Finding the configuration files runs on every invocation; reading, validating and
merging them runs only when the cache misses. `cache_key` names the result of one
list of files: the key changes when a file is added, removed, reordered, moved to
another layer or changed (its size or modification time), and when flex-cli or a
plugin distribution is installed, removed or changes version. `ConfigCache`
stores the merged document and the warnings of its files under the key, in the
file `<key>.json` of its directory, `Paths.config_cache_dir` (ADR-0008).

- An entry is written to a temporary file in the directory and moved into place
  with `os.replace`, so a reader finds the whole entry or none. The directory is
  created by the first store.
- The cache keeps the `MAX_ENTRIES` newest entries, by modification time: each
  store removes the older ones.
- An entry that can't be read, isn't JSON or isn't the entry of the key asked for
  is a miss; the next store replaces it. Deleting the cache is always safe.
- A disabled cache (`--no-cache`, `-d`) misses and writes nothing.
- Why an entry is ignored or isn't stored is logged at the INFO level (`-v`).

Entries hold JSON only, and a hit gives back exactly what was stored. JSON
objects have strings as keys, so a mapping is written as a JSON object only when
its keys are strings other than `"$pairs"`; any other mapping is written as
`{"$pairs": [[key, value], ...]}`, so that `on:` comes back as True, `8080:` as
8080 and `"8080":` as "8080". A key, an element of a key path and any other
scalar is a JSON string, number (an integer or a float, as in Python), boolean or
null. A configuration with a value that JSON can't hold exactly, such as a date,
a binary value, a set, a tuple or an infinite number, isn't stored: the next run
reads the files again.

An entry is one JSON object:

    {"format": "flex-cli config cache 1",
     "key": <the key>,
     "data": <the merged data>,
     "sources": [[<file>, <layer>], ...],
     "provenance": [[<key path>, [[<index in sources>, <line>], ...]], ...],
     "warnings": [[<message>, <file>, <line>], ...]}
"""

import contextlib
import hashlib
import json
import logging
import math
import os
import re
import reprlib
import tempfile
from collections.abc import Hashable, Iterable, Mapping, Sequence
from dataclasses import KW_ONLY, dataclass
from pathlib import Path
from typing import Any, NoReturn, Protocol, TypeAlias, TypeGuard

from ..paths import ensure_dir
from .merge import MergedDocument, Origin
from .yaml import ConfigurationWarning, KeyPath

MAX_ENTRIES = 20
"""How many entries the cache keeps: the newest ones."""

# The format of the entries. The keys depend on it, so changing it makes every old
# entry miss.
_FORMAT = "flex-cli config cache 1"
# The key of the JSON object that holds a mapping as a list of key-value pairs.
_PAIRS = "$pairs"
_KEY = re.compile(r"[0-9a-f]{64}")
_ENTRY_NAME = re.compile(r"[0-9a-f]{64}\.json")

_Scalar: TypeAlias = str | int | float | bool | None

_log = logging.getLogger(__name__)


class SourceFile(Protocol):
    """A configuration file that discovery found, with what `cache_key` needs of it.

    Attributes:
        path: The file.
        layer: The name of its layer (ADR-0010 rule 2).
        size: Its size in bytes.
        mtime_ns: Its modification time in nanoseconds.
    """

    @property
    def path(self) -> Path: ...

    @property
    def layer(self) -> str: ...

    @property
    def size(self) -> int: ...

    @property
    def mtime_ns(self) -> int: ...


@dataclass(frozen=True)
class CacheEntry:
    """What `ConfigCache.load` finds: what `ConfigCache.store` stored.

    Attributes:
        merged: The merged document.
        warnings: The warnings of the files it was built from, in order.
    """

    merged: MergedDocument
    warnings: tuple[ConfigurationWarning, ...]


def cache_key(files: Iterable[SourceFile], versions: Mapping[str, str]) -> str:
    """Return the key of the configuration that these versions build from `files`.

    `files` are the files found, in merge order. `versions` maps the name of each
    distribution whose code builds the configuration, flex-cli and every installed
    plugin distribution, to its version, for example `{"flex-cli": "0.4.0",
    "flex-cli-docker": "1.2.0"}`.

    The key is the hexadecimal SHA-256 digest of a canonical JSON document of the
    versions, sorted by name, and the path, layer, size and modification time of
    every file, in order.
    """
    document = {
        "format": _FORMAT,
        "versions": sorted(versions.items()),
        "files": [
            [os.fspath(file.path), file.layer, file.size, file.mtime_ns]
            for file in files
        ],
    }
    text = json.dumps(document, separators=(",", ":"), sort_keys=True)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class ConfigCache:
    """The merged configurations stored in a directory, by their `cache_key`.

    Attributes:
        directory: The directory of the entries, `Paths.config_cache_dir`. The
            first store creates it.
        enabled: False for `--no-cache` and `-d`: the cache misses and writes
            nothing.
    """

    directory: Path
    _: KW_ONLY
    enabled: bool = True

    def load(self, key: str) -> CacheEntry | None:
        """Return what was stored under `key`, or None on a miss.

        A disabled cache misses, and so does an entry that is missing, can't be read
        or isn't a valid entry of `key`. Raises `ValueError` when `key` isn't a key
        that `cache_key` returns.
        """
        path = self._entry_path(key)
        if not self.enabled:
            return None
        try:
            content = path.read_bytes()
        except FileNotFoundError:
            return None
        except OSError as error:
            _log.info("Ignoring the unreadable cache entry %s: %s", path, error)
            return None
        try:
            return _decode(content, key)
        except (ValueError, RecursionError) as error:
            _log.info("Ignoring the invalid cache entry %s: %s", path, error)
            return None

    def store(
        self,
        key: str,
        merged: MergedDocument,
        warnings: Sequence[ConfigurationWarning],
    ) -> None:
        """Store `merged` and `warnings` under `key` and remove the oldest entries.

        Writes nothing when the cache is disabled or when an entry can't hold
        `merged` and `warnings` exactly (see the module documentation). Failing to
        write the entry or to remove old ones isn't an error: the next run misses or
        removes them. Raises `ValueError` when `key` isn't a key that `cache_key`
        returns.
        """
        path = self._entry_path(key)
        if not self.enabled:
            return
        try:
            text = _encode(key, merged, warnings)
        except (ValueError, RecursionError) as error:
            _log.info("Not caching the configuration: %s", error)
            return
        try:
            ensure_dir(self.directory)
            _write_atomically(path, text)
            self._prune(path.name)
        except OSError as error:
            _log.info("Can't update the cache entry %s: %s", path, error)

    def _entry_path(self, key: str) -> Path:
        if not _KEY.fullmatch(key):
            raise ValueError(f"not a configuration cache key: {key!r}")
        return self.directory / f"{key}.json"

    def _prune(self, written: str) -> None:
        """Remove the entries after the `MAX_ENTRIES` newest ones.

        The newest entries have the latest modification times, and the entry just
        `written` is the newest of all, whatever the clock says. Files that aren't
        entries stay.
        """
        entries: list[tuple[int, str]] = []
        with os.scandir(self.directory) as found:
            for entry in found:
                if entry.name == written or not _ENTRY_NAME.fullmatch(entry.name):
                    continue
                with contextlib.suppress(FileNotFoundError):  # Removed meanwhile.
                    if entry.is_file(follow_symlinks=False):
                        status = entry.stat(follow_symlinks=False)
                        entries.append((status.st_mtime_ns, entry.name))
        entries.sort(reverse=True)
        for _, name in entries[MAX_ENTRIES - 1 :]:
            (self.directory / name).unlink(missing_ok=True)


def _write_atomically(path: Path, text: str) -> None:
    """Write `text` to a temporary file next to `path`, then move it to `path`."""
    descriptor, name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=path.parent
    )
    temporary = Path(name)
    try:
        with open(descriptor, "w", encoding="utf-8") as file:
            file.write(text)
        os.replace(temporary, path)
    except BaseException:
        with contextlib.suppress(OSError):
            temporary.unlink(missing_ok=True)
        raise


class _Unstorable(ValueError):
    """An entry can't hold a value exactly."""


class _InvalidEntry(ValueError):
    """A file isn't a valid entry."""


# Writing


def _encode(
    key: str, merged: MergedDocument, warnings: Sequence[ConfigurationWarning]
) -> str:
    """Return the entry of `merged` and `warnings`, or raise `_Unstorable`."""
    if type(merged.data) is not dict:
        raise _Unstorable(f"the data is a {type(merged.data).__name__}, not a dict")
    sources: dict[tuple[str, str], int] = {}
    provenance = [
        [_encode_key_path(path), _encode_origins(origins, sources)]
        for path, origins in merged.provenance.items()
    ]
    entry = {
        "format": _FORMAT,
        "key": key,
        "data": _encode_value(merged.data),
        "sources": [[file, layer] for file, layer in sources],
        "provenance": provenance,
        "warnings": [_encode_warning(warning) for warning in warnings],
    }
    return json.dumps(entry, allow_nan=False, separators=(",", ":"))


def _encode_value(value: Any) -> Any:
    if type(value) is dict:
        if all(type(key) is str for key in value) and _PAIRS not in value:
            return {key: _encode_value(item) for key, item in value.items()}
        return {
            _PAIRS: [
                [_encode_scalar(key), _encode_value(item)]
                for key, item in value.items()
            ]
        }
    if type(value) is list:
        return [_encode_value(item) for item in value]
    return _encode_scalar(value)


def _encode_scalar(value: object) -> _Scalar:
    """Return `value` if JSON holds it exactly, else raise `_Unstorable`."""
    if _is_scalar(value):
        return value
    kind = type(value).__name__
    raise _Unstorable(f"JSON can't hold the {kind} {reprlib.repr(value)} exactly")


def _encode_key_path(path: KeyPath) -> list[Any]:
    if type(path) is not tuple:
        raise _Unstorable(f"the key path {reprlib.repr(path)} isn't a tuple")
    return [_encode_scalar(element) for element in path]


def _encode_origins(
    origins: tuple[Origin, ...], sources: dict[tuple[str, str], int]
) -> list[list[Any]]:
    """Encode `origins`, adding their files and layers to `sources`."""
    if type(origins) is not tuple:
        raise _Unstorable(f"the origins {reprlib.repr(origins)} aren't a tuple")
    encoded = []
    for origin in origins:
        if (
            type(origin) is not Origin
            or not isinstance(origin.file, Path)
            or not _is_line(origin.line)
            or type(origin.layer) is not str
        ):
            raise _Unstorable(f"can't store the origin {reprlib.repr(origin)}")
        source = (str(origin.file), origin.layer)
        encoded.append([sources.setdefault(source, len(sources)), origin.line])
    return encoded


def _encode_warning(warning: ConfigurationWarning) -> list[Any]:
    if (
        type(warning) is not ConfigurationWarning
        or type(warning.message) is not str
        or not isinstance(warning.file, Path)
        or not _is_line(warning.line)
    ):
        raise _Unstorable(f"can't store the warning {reprlib.repr(warning)}")
    return [warning.message, str(warning.file), warning.line]


# Reading


def _decode(content: bytes, key: str) -> CacheEntry:
    """Return the entry in `content` if it is the entry of `key`.

    Raises `ValueError` (`_InvalidEntry` or a JSON error) otherwise, or
    `RecursionError` when the JSON is nested too deeply.
    """
    entry = json.loads(
        content, object_hook=_decode_mapping, parse_constant=_reject_constant
    )
    if (
        type(entry) is not dict
        or entry.get("format") != _FORMAT
        or entry.get("key") != key
    ):
        raise _InvalidEntry(f"not an entry of {key}")
    data = entry.get("data")
    if type(data) is not dict:
        raise _InvalidEntry("the data isn't a mapping")
    sources = [_decode_source(source) for source in _array(entry.get("sources"))]
    provenance: dict[KeyPath, tuple[Origin, ...]] = {}
    for item in _array(entry.get("provenance")):
        path, origins = _array(item, 2)
        key_path = tuple(_decode_scalar(element) for element in _array(path))
        if key_path in provenance:
            raise _InvalidEntry(f"repeated key path {reprlib.repr(key_path)}")
        provenance[key_path] = tuple(
            _decode_origin(origin, sources) for origin in _array(origins)
        )
    warnings = tuple(_decode_warning(item) for item in _array(entry.get("warnings")))
    return CacheEntry(MergedDocument(data, provenance), warnings)


def _decode_mapping(value: dict[str, Any]) -> dict[Any, Any]:
    """Turn `{"$pairs": [[key, value], ...]}` into a mapping; keep other objects."""
    if _PAIRS not in value:
        return value
    pairs = value[_PAIRS]
    if len(value) != 1 or type(pairs) is not list:
        raise _InvalidEntry(f"invalid {_PAIRS} object")
    mapping: dict[Hashable, Any] = {}
    for pair in pairs:
        encoded_key, item = _array(pair, 2)
        key = _decode_scalar(encoded_key)
        if key in mapping:
            raise _InvalidEntry(f"repeated key {reprlib.repr(key)}")
        mapping[key] = item
    return mapping


def _reject_constant(name: str) -> NoReturn:
    raise _InvalidEntry(f"{name} isn't a JSON value")


def _decode_scalar(value: object) -> _Scalar:
    if _is_scalar(value):
        return value
    raise _InvalidEntry(f"invalid key {reprlib.repr(value)}")


def _decode_source(value: Any) -> tuple[Path, str]:
    file, layer = _array(value, 2)
    if type(file) is not str or type(layer) is not str:
        raise _InvalidEntry(f"invalid source {reprlib.repr(value)}")
    return Path(file), layer


def _decode_origin(value: Any, sources: Sequence[tuple[Path, str]]) -> Origin:
    index, line = _array(value, 2)
    if type(index) is not int or not 0 <= index < len(sources) or not _is_line(line):
        raise _InvalidEntry(f"invalid origin {reprlib.repr(value)}")
    file, layer = sources[index]
    return Origin(file, line, layer)


def _decode_warning(value: Any) -> ConfigurationWarning:
    message, file, line = _array(value, 3)
    if type(message) is not str or type(file) is not str or not _is_line(line):
        raise _InvalidEntry(f"invalid warning {reprlib.repr(value)}")
    return ConfigurationWarning(message, file=Path(file), line=line)


def _array(value: Any, length: int | None = None) -> list[Any]:
    """Return `value` if it is a JSON array, of `length` items unless that is None."""
    if type(value) is not list or (length is not None and len(value) != length):
        raise _InvalidEntry(f"expected an array, not {reprlib.repr(value)}")
    return value


# Both


def _is_scalar(value: object) -> TypeGuard[_Scalar]:
    """Whether JSON holds `value` exactly: None, a str, int, bool or finite float."""
    if value is None or type(value) in (str, int, bool):
        return True
    return type(value) is float and math.isfinite(value)


def _is_line(value: object) -> bool:
    """Whether `value` is a line of an origin or a warning: an int or None."""
    return value is None or type(value) is int
