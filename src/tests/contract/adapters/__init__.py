"""The implementations that golden cases run against.

A golden case (a YAML file below src/tests/contract/cases/) holds inputs and the
expected results; an adapter turns the inputs into results for one implementation.
Golden-case tests take the ``adapter`` fixture, so that every case runs against every
adapter, and compare the results with ``expectations(case, adapter)``.

Each adapter module declares IMPLEMENTS: the deliberate changes of ADR-0009 (C-NN)
that its implementation has made. A case whose result changes with a deliberate change
adds ``expect_after: {C-NN: <expectations>}``.
"""

import copy
import re
from collections.abc import Mapping
from types import ModuleType
from typing import Any

import pytest

from . import legacy

ADAPTERS: Mapping[str, ModuleType] = {"legacy": legacy}

CHANGE_ID = re.compile(r"C-\d{2}")


@pytest.fixture(params=sorted(ADAPTERS))
def adapter(request: pytest.FixtureRequest) -> ModuleType:
    """Each adapter module of ADAPTERS in turn; the test ids are the adapters' names."""
    return ADAPTERS[request.param]


def expectations(case: Mapping[str, Any], adapter: ModuleType) -> dict[str, Any]:
    """Return the results that ``adapter`` must produce for ``case``.

    The result is a copy of ``case["expect"]``. For each deliberate change in
    ``adapter.IMPLEMENTS``, in ascending order, the keys of
    ``case["expect_after"][<C-NN>]`` replace the same keys of the result. Raises
    ValueError when ``expect`` is missing, when ``expect_after`` isn't a mapping from
    change ids (C-NN) to mappings, or when two implemented changes set one key to
    different values.
    """
    expect = case.get("expect")
    if not isinstance(expect, Mapping):
        raise ValueError("A golden case needs an 'expect' mapping.")
    after = case.get("expect_after") or {}
    if not isinstance(after, Mapping):
        raise ValueError("'expect_after' must map change ids such as C-07 to mappings.")
    for change, entry in after.items():
        if not (isinstance(change, str) and CHANGE_ID.fullmatch(change)):
            raise ValueError(f"'expect_after' key {change!r} isn't a change id (C-NN).")
        if not isinstance(entry, Mapping):
            raise ValueError(f"'expect_after.{change}' must be a mapping.")
    result = copy.deepcopy(dict(expect))
    set_by: dict[str, str] = {}
    for change in sorted(set(adapter.IMPLEMENTS) & set(after)):
        for key, value in after[change].items():
            if key in set_by and result[key] != value:
                raise ValueError(
                    f"'expect_after.{set_by[key]}' and 'expect_after.{change}' set "
                    f"{key!r} to different values."
                )
            result[key] = copy.deepcopy(value)
            set_by[key] = change
    return result
