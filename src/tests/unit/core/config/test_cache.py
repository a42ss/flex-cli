"""Tests of flex_cli.core.config.cache: the merged configuration, cached as JSON."""

import dataclasses
import datetime
import json
import logging
import os
import re
import stat
import textwrap
import time
from collections import OrderedDict
from collections.abc import Callable
from pathlib import Path
from types import MappingProxyType
from typing import Any, cast

import pytest

from flex_cli.core.config.cache import (
    MAX_ENTRIES,
    CacheEntry,
    ConfigCache,
    cache_key,
)
from flex_cli.core.config.merge import (
    MergedDocument,
    Origin,
    SourcedDocument,
    merge,
)
from flex_cli.core.config.yaml import ConfigurationWarning, load_yaml

pytestmark = pytest.mark.unit

POSIX = os.name == "posix"
SECOND = 1_000_000_000  # In nanoseconds.
VERSIONS = {"flex-cli": "0.4.0", "flex-cli-docker": "1.2.0"}
KEY = "0123456789abcdef" * 4
FILE = Path("config.yaml")
ORIGIN = Origin(FILE, 1, "user")


@dataclasses.dataclass(frozen=True)
class FoundFile:
    """A stand-in for the ConfigFile that discovery finds."""

    path: Path
    layer: str
    size: int
    mtime_ns: int


def found(path: Path, layer: str) -> FoundFile:
    """`path` in `layer`, with its size and modification time, as discovery finds it."""
    status = path.stat()
    return FoundFile(path, layer, status.st_size, status.st_mtime_ns)


def rediscover(files: list[FoundFile]) -> list[FoundFile]:
    return [found(file.path, file.layer) for file in files]


def write(path: Path, text: str) -> Path:
    """Write the dedented `text` to `path` and return `path`."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(text), encoding="utf-8")
    return path


def build(files: list[FoundFile]) -> CacheEntry:
    """Read and merge `files`, as the loader does when the cache misses."""
    documents = [load_yaml(file.path) for file in files]
    merged = merge(
        [
            SourcedDocument(
                document.file, document.data, document.positions, file.layer
            )
            for document, file in zip(documents, files, strict=True)
        ]
    )
    warnings = tuple(warning for document in documents for warning in document.warnings)
    return CacheEntry(merged, warnings)


def store(cache: ConfigCache, files: list[FoundFile]) -> tuple[str, CacheEntry]:
    """Build the configuration of `files` and store it; return the key and entry."""
    key = cache_key(files, VERSIONS)
    entry = build(files)
    cache.store(key, entry.merged, entry.warnings)
    return key, entry


def typed(value: Any) -> Any:
    """`value` with the type of everything in it, so that `True` and `1` differ."""
    if dataclasses.is_dataclass(value):
        fields = dataclasses.fields(value)
        return (
            type(value).__name__,
            [typed(getattr(value, field.name)) for field in fields],
        )
    if isinstance(value, dict):
        return ("dict", [(typed(key), typed(item)) for key, item in value.items()])
    if isinstance(value, list | tuple):
        return (type(value).__name__, [typed(item) for item in value])
    return (type(value).__name__, value)


def entry_names(cache: ConfigCache) -> set[str]:
    return {path.name for path in cache.directory.glob("*.json")}


def set_mtime(path: Path, mtime_ns: int) -> None:
    os.utime(path, ns=(mtime_ns, mtime_ns))


@pytest.fixture
def cache(tmp_path: Path) -> ConfigCache:
    return ConfigCache(tmp_path / "cache" / "flex-cli" / "config")


@pytest.fixture
def files(tmp_path: Path) -> list[FoundFile]:
    """The files of a user and a project directory, in merge order.

    The project file repeats a key, so reading it gives a warning.
    """
    user = tmp_path / "user"
    project = tmp_path / "project"
    write(
        user / "commands" / "docker.yaml",
        """\
        commands:
          up:
            kind: exec
            description: Start the services
            run: [docker, compose, up]
        """,
    )
    write(user / "config.yaml", "settings:\n  output: {color: never}\n")
    write(
        project / "config.yaml",
        """\
        commands:
          up:
            description: Start the services of the project
            description: Start the project
        """,
    )
    return [
        found(user / "commands" / "docker.yaml", "user"),
        found(user / "config.yaml", "user"),
        found(project / "config.yaml", "project"),
    ]


# Hits


def test_a_stored_configuration_is_a_hit(
    cache: ConfigCache, files: list[FoundFile]
) -> None:
    key = cache_key(files, VERSIONS)
    stored = build(files)

    cache.store(key, stored.merged, stored.warnings)

    assert cache.load(key) == stored
    assert len(stored.warnings) == 1


def test_a_hit_has_the_types_of_the_stored_keys_and_values(
    tmp_path: Path, cache: ConfigCache
) -> None:
    path = write(
        tmp_path / "config.yaml",
        """\
        on: switch
        8080: port
        "8080": text
        null: nothing
        3.5: version
        variables:
          $pairs: [[1, one], [2, two]]
        values: [1, 1.0, -0.0, 1.5e+100, true, "true", ~, "", 123456789012345678901]
        commands:
          up:
            env: {yes: 1, 0: zero, "": empty}
            run: [docker, {no: false, nested: {1: [{2: two}]}}]
        """,
    )
    files = [found(path, "user")]
    key = cache_key(files, VERSIONS)
    stored = build(files)

    cache.store(key, stored.merged, stored.warnings)

    assert typed(cache.load(key)) == typed(stored)


def test_a_hit_has_the_origins_and_warnings_without_a_line(
    cache: ConfigCache,
) -> None:
    system = Path("/etc/flex-cli/config.yaml")
    user = Path("relative/commands.yml")
    stored = CacheEntry(
        MergedDocument(
            {"commands": {"up": {"run": ["make"]}}, "empty": {}, "none": []},
            {
                ("commands",): (
                    Origin(system, 1, "system"),
                    Origin(user, None, "user"),
                ),
                ("commands", "up"): (Origin(user, None, "user"),),
                ("commands", "up", "run"): (Origin(user, None, "user"),),
                ("commands", "up", "run", 0): (Origin(user, None, "user"),),
                ("empty",): (Origin(system, 7, "system"),),
                ("none",): (Origin(system, 8, "extra"),),
            },
        ),
        (
            ConfigurationWarning("is deprecated", file=user),
            ConfigurationWarning("duplicate key", file=system, line=3),
        ),
    )

    cache.store(KEY, stored.merged, stored.warnings)

    assert typed(cache.load(KEY)) == typed(stored)


def test_an_entry_is_plain_json_with_its_key(
    cache: ConfigCache, files: list[FoundFile]
) -> None:
    key, _ = store(cache, files)

    entry = json.loads((cache.directory / f"{key}.json").read_bytes())

    assert entry["key"] == key


# What isn't stored


@pytest.mark.parametrize(
    "text",
    [
        pytest.param("released: 2024-01-31\n", id="date"),
        pytest.param("released: 2024-01-31 10:30:00 +01:00\n", id="datetime"),
        pytest.param("2024-01-31: released\n", id="date-key"),
        pytest.param("logo: !!binary aGVsbG8=\n", id="binary"),
        pytest.param("services: !!set {web, db}\n", id="set"),
        pytest.param("steps: !!omap [{build: make}, {test: pytest}]\n", id="omap"),
        pytest.param("commands: {up: {timeout: .inf}}\n", id="infinity"),
        pytest.param("limit: .nan\n", id="not-a-number"),
        pytest.param(".inf: limit\n", id="infinite-key"),
    ],
)
def test_a_configuration_that_json_cant_hold_exactly_isnt_stored(
    tmp_path: Path, cache: ConfigCache, text: str
) -> None:
    files = [found(write(tmp_path / "config.yaml", text), "user")]
    key = cache_key(files, VERSIONS)
    stored = build(files)

    cache.store(key, stored.merged, stored.warnings)

    assert cache.load(key) is None
    assert not cache.directory.exists()


class Name(str):
    """A subclass of str, which would come back from JSON as a str."""


@pytest.mark.parametrize(
    ("merged", "warnings"),
    [
        pytest.param(
            MergedDocument(MappingProxyType({"up": "make"}), {}),
            (),
            id="data-not-a-dict",
        ),
        pytest.param(
            MergedDocument({"up": OrderedDict(run="make")}, {}),
            (),
            id="ordered-dict",
        ),
        pytest.param(MergedDocument({"run": ("make", "up")}, {}), (), id="tuple"),
        pytest.param(MergedDocument({Name("up"): "make"}, {}), (), id="key-subclass"),
        pytest.param(MergedDocument({"up": Name("make")}, {}), (), id="str-subclass"),
        pytest.param(
            MergedDocument({"up": 1}, {cast(Any, "up"): (ORIGIN,)}),
            (),
            id="key-path-not-a-tuple",
        ),
        pytest.param(
            MergedDocument({"up": 1}, {("up",): cast(Any, [ORIGIN])}),
            (),
            id="origins-not-a-tuple",
        ),
        pytest.param(
            MergedDocument({"up": 1}, {("up",): (cast(Any, (FILE, 1, "user")),)}),
            (),
            id="not-an-origin",
        ),
        pytest.param(
            MergedDocument(
                {"up": 1}, {("up",): (Origin(cast(Any, "config.yaml"), 1, "user"),)}
            ),
            (),
            id="origin-file-not-a-path",
        ),
        pytest.param(
            MergedDocument({"up": 1}, {("up",): (Origin(FILE, cast(Any, True), "u"),)}),
            (),
            id="origin-line-not-an-int",
        ),
        pytest.param(
            MergedDocument({"up": 1}, {("up",): (Origin(FILE, 1, cast(Any, None)),)}),
            (),
            id="origin-layer-not-a-str",
        ),
        pytest.param(
            MergedDocument({"up": 1}, {}),
            (cast(Any, "deprecated"),),
            id="not-a-warning",
        ),
        pytest.param(
            MergedDocument({"up": 1}, {}),
            (ConfigurationWarning(cast(Any, 1), file=FILE),),
            id="warning-message-not-a-str",
        ),
        pytest.param(
            MergedDocument({"up": 1}, {}),
            (ConfigurationWarning("deprecated", file=cast(Any, "config.yaml")),),
            id="warning-file-not-a-path",
        ),
        pytest.param(
            MergedDocument({"up": 1}, {}),
            (ConfigurationWarning("deprecated", file=FILE, line=cast(Any, 1.0)),),
            id="warning-line-not-an-int",
        ),
    ],
)
def test_objects_that_wouldnt_come_back_equal_arent_stored(
    cache: ConfigCache,
    merged: MergedDocument,
    warnings: tuple[ConfigurationWarning, ...],
) -> None:
    cache.store(KEY, merged, warnings)

    assert cache.load(KEY) is None
    assert not cache.directory.exists()


# Keys and misses


def test_the_same_files_and_versions_give_the_same_key(files: list[FoundFile]) -> None:
    key = cache_key(files, VERSIONS)

    assert re.fullmatch(r"[0-9a-f]{64}", key)
    assert cache_key(rediscover(files), dict(reversed(VERSIONS.items()))) == key


def touch(files: list[FoundFile]) -> list[FoundFile]:
    """Change the modification time of a file but not its content."""
    path = files[1].path
    status = path.stat()
    os.utime(path, ns=(status.st_atime_ns, status.st_mtime_ns + SECOND))
    return rediscover(files)


def resize(files: list[FoundFile]) -> list[FoundFile]:
    """Change the size of a file but not its modification time."""
    path = files[1].path
    status = path.stat()
    with path.open("a", encoding="utf-8") as file:
        file.write("# A comment\n")
    os.utime(path, ns=(status.st_atime_ns, status.st_mtime_ns))
    return rediscover(files)


def add(files: list[FoundFile]) -> list[FoundFile]:
    path = files[0].path.with_name("make.yaml")
    write(path, "commands:\n  build: {kind: exec, run: [make]}\n")
    return [files[0], found(path, "user"), *files[1:]]


def remove(files: list[FoundFile]) -> list[FoundFile]:
    files[1].path.unlink()
    return [files[0], files[2]]


def reorder(files: list[FoundFile]) -> list[FoundFile]:
    return [files[1], files[0], files[2]]


def move_to_another_layer(files: list[FoundFile]) -> list[FoundFile]:
    return [*files[:2], dataclasses.replace(files[2], layer="extra")]


@pytest.mark.parametrize(
    "change",
    [
        pytest.param(touch, id="touched"),
        pytest.param(resize, id="resized"),
        pytest.param(add, id="added"),
        pytest.param(remove, id="removed"),
        pytest.param(reorder, id="reordered"),
        pytest.param(move_to_another_layer, id="other-layer"),
    ],
)
def test_a_change_to_the_files_misses(
    cache: ConfigCache,
    files: list[FoundFile],
    change: Callable[[list[FoundFile]], list[FoundFile]],
) -> None:
    key, _ = store(cache, files)

    changed_key = cache_key(change(files), VERSIONS)

    assert changed_key != key
    assert cache.load(changed_key) is None


@pytest.mark.parametrize(
    "versions",
    [
        pytest.param({**VERSIONS, "flex-cli": "0.4.1"}, id="flex-cli-upgraded"),
        pytest.param({**VERSIONS, "flex-cli-docker": "1.3.0"}, id="plugin-upgraded"),
        pytest.param({**VERSIONS, "flex-cli-k8s": "0.1.0"}, id="plugin-installed"),
        pytest.param({"flex-cli": "0.4.0"}, id="plugin-removed"),
    ],
)
def test_a_version_change_misses(
    cache: ConfigCache, files: list[FoundFile], versions: dict[str, str]
) -> None:
    key, _ = store(cache, files)

    changed_key = cache_key(files, versions)

    assert changed_key != key
    assert cache.load(changed_key) is None


@pytest.mark.parametrize(
    ("first", "second"),
    [
        pytest.param(
            [FoundFile(FILE, "user", 12, 3)],
            [FoundFile(FILE, "user", 1, 23)],
            id="size-and-time",
        ),
        pytest.param(
            [FoundFile(Path("ab"), "c", 1, 2)],
            [FoundFile(Path("a"), "bc", 1, 2)],
            id="path-and-layer",
        ),
    ],
)
def test_files_that_run_together_alike_give_different_keys(
    first: list[FoundFile], second: list[FoundFile]
) -> None:
    assert cache_key(first, VERSIONS) != cache_key(second, VERSIONS)


def test_versions_that_run_together_alike_give_different_keys() -> None:
    assert cache_key([], {"ab": "c"}) != cache_key([], {"a": "bc"})


# Invalid entries


@pytest.mark.parametrize(
    "content",
    [
        pytest.param(b"", id="empty"),
        pytest.param(b'{"format": "flex-cli config cache 1", "key": "', id="truncated"),
        pytest.param(b"\x80 not text", id="not-utf-8"),
        pytest.param(b"[]", id="not-an-object"),
        pytest.param(b"[" * 100_000 + b"]" * 100_000, id="nested-too-deeply"),
    ],
)
def test_an_entry_that_isnt_json_is_a_miss(
    cache: ConfigCache, files: list[FoundFile], content: bytes
) -> None:
    key, _ = store(cache, files)
    (cache.directory / f"{key}.json").write_bytes(content)

    assert cache.load(key) is None


def append_origin(origin: list[Any]) -> Callable[[dict[str, Any]], None]:
    """A change that adds `origin` to the origins of the first key path."""
    return lambda entry: entry["provenance"][0][1].append(origin)


@pytest.mark.parametrize(
    "corrupt",
    [
        pytest.param(lambda entry: entry.update(format="other"), id="other-format"),
        pytest.param(lambda entry: entry.pop("key"), id="without-key"),
        pytest.param(lambda entry: entry.update(data=[]), id="data-not-an-object"),
        pytest.param(
            lambda entry: entry.update(data={"$pairs": {}}), id="pairs-not-an-array"
        ),
        pytest.param(
            lambda entry: entry.update(data={"$pairs": [], "up": 1}),
            id="pairs-and-keys",
        ),
        pytest.param(
            lambda entry: entry.update(data={"$pairs": [[8080]]}), id="pair-of-one"
        ),
        pytest.param(
            lambda entry: entry.update(data={"$pairs": [[[8080], "port"]]}),
            id="key-not-a-scalar",
        ),
        pytest.param(
            lambda entry: entry.update(data={"$pairs": [[1, "a"], [1, "b"]]}),
            id="repeated-key",
        ),
        pytest.param(
            lambda entry: entry.update(data={"limit": float("nan")}), id="nan"
        ),
        pytest.param(
            lambda entry: entry.update(sources=[["config.yaml"]]),
            id="source-without-layer",
        ),
        pytest.param(
            lambda entry: entry.update(sources=[["config.yaml", 1]]),
            id="layer-not-a-string",
        ),
        pytest.param(append_origin([99, 1]), id="unknown-source"),
        pytest.param(append_origin([True, 1]), id="source-not-an-index"),
        pytest.param(append_origin([0, "1"]), id="line-not-an-int"),
        pytest.param(
            lambda entry: entry["provenance"][0].__setitem__(0, "commands"),
            id="key-path-not-an-array",
        ),
        pytest.param(
            lambda entry: entry["provenance"][0][0].append({"up": 1}),
            id="key-path-element-not-a-scalar",
        ),
        pytest.param(
            lambda entry: entry["provenance"].append(entry["provenance"][0]),
            id="repeated-key-path",
        ),
        pytest.param(
            lambda entry: entry.update(provenance={}), id="provenance-not-an-array"
        ),
        pytest.param(
            lambda entry: entry.update(warnings=[["deprecated", "config.yaml"]]),
            id="warning-without-line",
        ),
        pytest.param(
            lambda entry: entry.update(warnings=[[1, "config.yaml", 1]]),
            id="warning-message-not-a-string",
        ),
        pytest.param(
            lambda entry: entry.update(warnings=[["deprecated", "config.yaml", 1.5]]),
            id="warning-line-not-an-int",
        ),
    ],
)
def test_an_invalid_entry_is_a_miss(
    cache: ConfigCache,
    files: list[FoundFile],
    corrupt: Callable[[dict[str, Any]], object],
) -> None:
    key, _ = store(cache, files)
    path = cache.directory / f"{key}.json"
    entry = json.loads(path.read_bytes())
    corrupt(entry)
    path.write_text(json.dumps(entry), encoding="utf-8")

    assert cache.load(key) is None


def test_the_entry_of_another_key_is_a_miss(
    cache: ConfigCache, files: list[FoundFile]
) -> None:
    key, _ = store(cache, files)
    other_key = cache_key(files, {"flex-cli": "0.3.7"})
    os.replace(cache.directory / f"{key}.json", cache.directory / f"{other_key}.json")

    assert cache.load(other_key) is None


def test_an_entry_with_a_key_too_large_for_a_float_is_a_miss(
    cache: ConfigCache,
) -> None:
    cache.store(KEY, MergedDocument({1.5: "version"}, {}), ())
    path = cache.directory / f"{KEY}.json"
    text = path.read_text(encoding="utf-8")
    path.write_text(text.replace("[1.5,", "[1e400,"), encoding="utf-8")

    assert cache.load(KEY) is None


def test_an_entry_that_cant_be_read_is_a_miss(cache: ConfigCache) -> None:
    (cache.directory / f"{KEY}.json").mkdir(parents=True)

    assert cache.load(KEY) is None


@pytest.mark.skipif(
    not POSIX or os.geteuid() == 0, reason="root can read files without permission"
)
def test_an_entry_without_read_permission_is_a_miss(
    cache: ConfigCache, files: list[FoundFile]
) -> None:
    key, _ = store(cache, files)
    (cache.directory / f"{key}.json").chmod(0)

    assert cache.load(key) is None


def test_an_ignored_entry_is_logged(
    cache: ConfigCache, files: list[FoundFile], caplog: pytest.LogCaptureFixture
) -> None:
    key, _ = store(cache, files)
    path = cache.directory / f"{key}.json"
    path.write_text("{", encoding="utf-8")
    caplog.set_level(logging.INFO, logger="flex_cli.core.config.cache")

    cache.load(key)

    [record] = caplog.records
    assert record.levelno == logging.INFO
    assert record.getMessage().startswith(f"Ignoring the invalid cache entry {path}: ")


def test_a_configuration_that_isnt_stored_is_logged(
    cache: ConfigCache, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="flex_cli.core.config.cache")

    cache.store(KEY, MergedDocument({"released": datetime.date(2024, 1, 31)}, {}), ())

    assert [(record.levelno, record.getMessage()) for record in caplog.records] == [
        (
            logging.INFO,
            "Not caching the configuration: JSON can't hold the date"
            " datetime.date(2024, 1, 31) exactly",
        )
    ]


def test_a_store_replaces_an_invalid_entry(
    cache: ConfigCache, files: list[FoundFile]
) -> None:
    key, stored = store(cache, files)
    (cache.directory / f"{key}.json").write_text("{", encoding="utf-8")

    cache.store(key, stored.merged, stored.warnings)

    assert cache.load(key) == stored


# Pruning


def test_the_cache_keeps_the_20_newest_entries(cache: ConfigCache) -> None:
    merged = MergedDocument({"up": "make up"}, {})
    keys = [cache_key([], {"flex-cli": f"0.{minor}"}) for minor in range(25)]
    start = 1_700_000_000 * SECOND

    for minute, key in enumerate(keys):
        cache.store(key, merged, ())
        set_mtime(cache.directory / f"{key}.json", start + minute * 60 * SECOND)

    assert MAX_ENTRIES == 20
    assert entry_names(cache) == {f"{key}.json" for key in keys[5:]}


def test_a_new_entry_is_kept_when_the_others_look_newer(cache: ConfigCache) -> None:
    merged = MergedDocument({"up": "make up"}, {})
    keys = [cache_key([], {"flex-cli": f"0.{minor}"}) for minor in range(21)]
    tomorrow = time.time_ns() + 24 * 3600 * SECOND
    for minute, key in enumerate(keys[:20]):
        cache.store(key, merged, ())
        set_mtime(cache.directory / f"{key}.json", tomorrow + minute * 60 * SECOND)

    cache.store(keys[20], merged, ())

    assert entry_names(cache) == {f"{key}.json" for key in keys[1:]}


def test_pruning_leaves_the_files_that_arent_entries(cache: ConfigCache) -> None:
    others = ["notes.txt", f".{KEY}.json.x1y2.tmp", f"{KEY.upper()}.json"]
    cache.directory.mkdir(parents=True)
    for name in others:
        (cache.directory / name).write_text("", encoding="utf-8")
    directory = cache.directory / f"{'f' * 64}.json"
    directory.mkdir()
    set_mtime(directory, time.time_ns() + 24 * 3600 * SECOND)

    for minor in range(MAX_ENTRIES + 1):
        cache.store(
            cache_key([], {"flex-cli": f"0.{minor}"}), MergedDocument({}, {}), ()
        )

    assert all((cache.directory / name).is_file() for name in others)
    assert directory.is_dir()
    assert len(entry_names(cache) - {directory.name, others[2]}) == MAX_ENTRIES


# Disabled cache, directory and writes


def test_a_disabled_cache_writes_nothing(
    tmp_path: Path, files: list[FoundFile]
) -> None:
    cache = ConfigCache(tmp_path / "cache", enabled=False)
    key = cache_key(files, VERSIONS)
    stored = build(files)

    cache.store(key, stored.merged, stored.warnings)

    assert not (tmp_path / "cache").exists()


def test_a_disabled_cache_misses_the_stored_entries(
    cache: ConfigCache, files: list[FoundFile]
) -> None:
    key, _ = store(cache, files)

    assert dataclasses.replace(cache, enabled=False).load(key) is None


def test_the_directory_is_created_by_the_first_store(
    tmp_path: Path, cache: ConfigCache, files: list[FoundFile]
) -> None:
    key = cache_key(files, VERSIONS)
    stored = build(files)
    cache.load(key)
    assert not (tmp_path / "cache").exists()

    cache.store(key, stored.merged, stored.warnings)

    assert [path.name for path in cache.directory.iterdir()] == [f"{key}.json"]


@pytest.mark.skipif(not POSIX, reason="POSIX permissions")
def test_the_directory_and_the_entries_are_private(
    cache: ConfigCache, files: list[FoundFile]
) -> None:
    key, _ = store(cache, files)

    assert stat.S_IMODE(cache.directory.stat().st_mode) == 0o700
    assert stat.S_IMODE((cache.directory / f"{key}.json").stat().st_mode) == 0o600


def test_an_entry_is_written_to_a_temporary_file_and_moved_into_place(
    monkeypatch: pytest.MonkeyPatch, cache: ConfigCache, files: list[FoundFile]
) -> None:
    moves: list[tuple[Path, Path, bytes]] = []
    replace = os.replace

    def record_and_replace(source: Any, destination: Any) -> None:
        moves.append((Path(source), Path(destination), Path(source).read_bytes()))
        replace(source, destination)

    monkeypatch.setattr(os, "replace", record_and_replace)

    key, _ = store(cache, files)

    entry = cache.directory / f"{key}.json"
    [(temporary, destination, content)] = moves
    assert (temporary.parent, destination) == (cache.directory, entry)
    assert temporary != entry
    assert content == entry.read_bytes()
    assert list(cache.directory.iterdir()) == [entry]


def test_a_failed_write_leaves_no_entry_and_no_temporary_file(
    monkeypatch: pytest.MonkeyPatch, cache: ConfigCache, files: list[FoundFile]
) -> None:
    def fail(source: Any, destination: Any) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(os, "replace", fail)

    key, _ = store(cache, files)

    assert list(cache.directory.iterdir()) == []
    assert cache.load(key) is None


def test_a_directory_that_cant_be_created_isnt_an_error(
    tmp_path: Path, files: list[FoundFile]
) -> None:
    (tmp_path / "cache").write_text("a file, not a directory", encoding="utf-8")
    cache = ConfigCache(tmp_path / "cache" / "config")

    key, _ = store(cache, files)

    assert cache.load(key) is None


@pytest.mark.parametrize(
    "key",
    ["", "0" * 63, "0" * 65, "A" * 64, f"../{'0' * 61}", f"{'0' * 64}\n"],
)
def test_a_key_that_cache_key_cant_return_is_an_error(
    cache: ConfigCache, key: str
) -> None:
    with pytest.raises(ValueError, match="not a configuration cache key"):
        cache.load(key)
    with pytest.raises(ValueError, match="not a configuration cache key"):
        cache.store(key, MergedDocument({}, {}), ())
