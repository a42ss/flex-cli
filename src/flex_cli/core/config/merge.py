"""Merge the documents of the configuration layers and record where values come from.

`merge` combines documents in the order given, so that a later document wins
(ADR-0010 rule 4, ADR-0009 F-03):

- A mapping merges into a mapping key by key, recursively.
- Any other value replaces the earlier value: lists aren't concatenated, a scalar
  replaces a mapping, and a mapping replaces a scalar or a list.
- A key set to null is removed, with everything in it. When no earlier document
  sets the key, there is nothing to remove, so a merged mapping never holds null.
- Lists are values that are never merged: their items, including mappings and
  nulls, are copied as written.

A key keeps its place when a later document changes it. New keys, and keys set again
after a null removed them, come after the existing keys. No key has a special
meaning to the merge.
"""

import copy
from collections.abc import Hashable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .yaml import KeyPath, Position


@dataclass(frozen=True)
class Origin:
    """Where a document sets a value: the file, the line and the file's layer.

    `line` is the line of the value's key, or of the list item, in `file`, or None
    when the document gives no position for the value.
    """

    file: Path
    line: int | None
    layer: str


@dataclass(frozen=True)
class SourcedDocument:
    """A document to merge, with where it comes from.

    Attributes:
        file: The file that the document was read from.
        data: The values: the `data` of a `YamlDocument`, or what a format reader
            made of it. `merge` doesn't change them.
        positions: The position of the values by key path, as in
            `YamlDocument.positions`. A value without a position gets an origin
            without a line.
        layer: The name of the file's layer (ADR-0010 rule 2).
    """

    file: Path
    data: Mapping[Hashable, Any]
    positions: Mapping[KeyPath, Position]
    layer: str


@dataclass(frozen=True)
class MergedDocument:
    """Documents merged into one, with the origins of every value.

    Attributes:
        data: The merged values. Its mappings and lists are new objects that share
            nothing with the documents.
        provenance: The origins of the value at each key path in `data`, in merge
            order, for every key path but the top level `()`. The key paths come in
            the order of `data`, each before the key paths in its value.

            - Each document that sets a key path adds its origin, whether its value
              merges into the earlier one (a mapping into a mapping) or replaces it.
              The last origin of a scalar or a list is the one that set its value.
            - The key paths in a replaced value, such as the keys of a mapping that
              a scalar replaces, disappear with it.
            - A null removes a key together with its origins and isn't recorded, so
              a key that a later document sets again has only the origins from then
              on.
            - The items of a list, and the key paths in them, have one origin: the
              document that set the list, with the line of the item or key.
    """

    data: Mapping[Hashable, Any]
    provenance: Mapping[KeyPath, tuple[Origin, ...]]


def merge(documents: Sequence[SourcedDocument]) -> MergedDocument:
    """Merge `documents`, in the order given, so that a later document wins.

    The module documentation gives the rules, and `MergedDocument` the provenance.
    Without documents, the merged document is empty.
    """
    merger = _Merger()
    for document in documents:
        merger.add(document)
    return merger.result()


class _Merger:
    """Merges documents one after the other."""

    def __init__(self) -> None:
        self._data: dict[Hashable, Any] = {}
        # The origins by key path. A key path that disappears from the data keeps
        # its entry, which starts afresh when the key path appears again; result()
        # keeps the key paths of the data only.
        self._origins: dict[KeyPath, list[Origin]] = {}

    def add(self, document: SourcedDocument) -> None:
        self._merge(self._data, document.data, (), document)

    def result(self) -> MergedDocument:
        provenance = {
            path: tuple(self._origins[path]) for path in _key_paths(self._data, ())
        }
        return MergedDocument(self._data, provenance)

    def _merge(
        self,
        target: dict[Hashable, Any],
        source: Mapping[Hashable, Any],
        path: KeyPath,
        document: SourcedDocument,
    ) -> None:
        """Merge the mapping `source`, which `document` has at `path`, into `target`."""
        for key, value in source.items():
            child = (*path, key)
            if value is None:
                target.pop(key, None)
                continue
            origin = _origin(document, child)
            if key not in target:
                self._origins[child] = [origin]
            else:
                self._origins[child].append(origin)
                current = target[key]
                if isinstance(current, dict) and isinstance(value, Mapping):
                    self._merge(current, value, child, document)
                    continue
            target[key] = self._copy(value, child, document)

    def _copy(self, value: Any, path: KeyPath, document: SourcedDocument) -> Any:
        """Copy the value that `document` sets at `path`; record the origins in it."""
        if isinstance(value, Mapping):
            mapping: dict[Hashable, Any] = {}
            self._merge(mapping, value, path, document)
            return mapping
        if isinstance(value, list):
            return [
                self._copy_item(item, (*path, index), document)
                for index, item in enumerate(value)
            ]
        return copy.deepcopy(value)

    def _copy_item(self, value: Any, path: KeyPath, document: SourcedDocument) -> Any:
        """Copy a list item, or a value in one, and record its origin; keep nulls."""
        self._origins[path] = [_origin(document, path)]
        if isinstance(value, Mapping):
            return {
                key: self._copy_item(item, (*path, key), document)
                for key, item in value.items()
            }
        if isinstance(value, list):
            return [
                self._copy_item(item, (*path, index), document)
                for index, item in enumerate(value)
            ]
        return copy.deepcopy(value)


def _origin(document: SourcedDocument, path: KeyPath) -> Origin:
    position = document.positions.get(path)
    line = None if position is None else position.line
    return Origin(document.file, line, document.layer)


def _key_paths(value: Any, path: KeyPath) -> Iterator[KeyPath]:
    """The key paths in `value`, which is at `path`, each before those in its value."""
    if isinstance(value, dict):
        for key, item in value.items():
            yield (*path, key)
            yield from _key_paths(item, (*path, key))
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield (*path, index)
            yield from _key_paths(item, (*path, index))
