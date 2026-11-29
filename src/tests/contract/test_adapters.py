"""Tests of the adapters package: the adapter fixture and expectations()."""

import re
from types import ModuleType
from typing import Any

import pytest

from .adapters import ADAPTERS, expectations, legacy
from .inventory import ADR_0009

pytestmark = pytest.mark.unit

CASE: dict[str, Any] = {
    "features": ["F-13"],
    "expect": {"command": "echo hello world", "cwd": "."},
    "expect_after": {
        "C-07": {"command": "echo 'hello world'"},
        "C-08": {"prompts": []},
    },
}


def fake_adapter(*changes: str) -> ModuleType:
    module = ModuleType("fake_adapter")
    vars(module)["IMPLEMENTS"] = frozenset(changes)
    return module


def test_adapters_implement_only_deliberate_changes_of_adr_0009() -> None:
    changes = set(re.findall(r"^\| (C-\d{2}) \|", ADR_0009.read_text("utf-8"), re.M))

    for name, module in ADAPTERS.items():
        assert isinstance(module.IMPLEMENTS, frozenset), name
        assert changes.issuperset(module.IMPLEMENTS), name


def test_the_legacy_adapter_is_the_baseline() -> None:
    assert ADAPTERS["legacy"] is legacy
    assert not legacy.IMPLEMENTS


def test_the_adapter_fixture_provides_each_adapter_under_its_name(
    adapter: ModuleType, request: pytest.FixtureRequest
) -> None:
    name = request.node.name.rpartition("[")[2].rstrip("]")

    assert ADAPTERS[name] is adapter


def test_expectations_of_the_baseline_are_expect() -> None:
    assert expectations(CASE, legacy) == {"command": "echo hello world", "cwd": "."}


def test_expectations_take_the_keys_of_each_implemented_change() -> None:
    assert expectations(CASE, fake_adapter("C-07")) == {
        "command": "echo 'hello world'",
        "cwd": ".",
    }
    assert expectations(CASE, fake_adapter("C-07", "C-08", "C-12")) == {
        "command": "echo 'hello world'",
        "cwd": ".",
        "prompts": [],
    }


def test_expectations_copy_the_case() -> None:
    result = expectations(CASE, fake_adapter("C-08"))
    result["prompts"].append("message")

    assert CASE["expect_after"]["C-08"] == {"prompts": []}


def test_expectations_reject_changes_that_conflict() -> None:
    case = {
        "expect": {"command": "a"},
        "expect_after": {"C-07": {"command": "b"}, "C-12": {"command": "c"}},
    }

    with pytest.raises(ValueError, match="'expect_after.C-07' and 'expect_after.C-12'"):
        expectations(case, fake_adapter("C-07", "C-12"))


@pytest.mark.parametrize(
    ("case", "problem"),
    [
        ({"features": ["F-01"]}, "needs an 'expect' mapping"),
        ({"expect": {}, "expect_after": ["C-07"]}, "must map change ids"),
        ({"expect": {}, "expect_after": {"C-7": {}}}, "key 'C-7' isn't a change id"),
        ({"expect": {}, "expect_after": {"C-07": "x"}}, "'expect_after.C-07' must be"),
    ],
)
def test_expectations_reject_malformed_cases(
    case: dict[str, Any], problem: str
) -> None:
    with pytest.raises(ValueError, match=re.escape(problem)):
        expectations(case, legacy)
