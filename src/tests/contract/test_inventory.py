"""The inventory check of ADR-0009, and unit tests of its parser and scanner."""

from pathlib import Path

import pytest

from .inventory import (
    ADR_0009,
    CONTRACT_TESTS,
    PENDING,
    case_feature_ids,
    find_feature_ids,
    invalid_feature_ids,
    parse_inventory,
    python_feature_ids,
    stale_pending_features,
    uncovered_features,
)

pytestmark = pytest.mark.unit

TABLE = """\
# Inventory

Dispositions: **Keep**, **Change** and **Drop**. F-01 to F-03 are listed below.

| Id | Feature | Evidence | Disposition |
| --- | --- | --- | --- |
| F-01 | Layers merge; `a | b` wins. | `src/a.py` | Change C-01, C-02 |
| F-02 | Kept as is. | `src/b.py` | Keep |
| F-03 | Removed. | `src/c.py` | Drop D-02 |

| Id | Features | Change | Reason |
| --- | --- | --- | --- |
| C-01 | F-01 | Moves. | R-17 |
"""

MARKERS = '''\
import pytest

pytestmark = pytest.mark.feature("F-01")
feature = pytest.mark.feature


@pytest.mark.feature("F-02", "F-03")
def test_decorated() -> None: ...


@feature("F-04")
def test_alias() -> None: ...


@pytest.mark.parametrize("case", [pytest.param(1, marks=pytest.mark.feature("F-05"))])
def test_param(case: int) -> None: ...


@pytest.mark.parametrize("value", ["F-06"])
def test_other_calls(value: str) -> None:
    """Mentions feature("F-07") in a docstring only."""
    other.feature("F-08")
    pytest.mark.feature(*CASE["features"])
'''

SYNTHETIC_TEST = """\
import pytest

feature = pytest.mark.feature


@feature("F-99")
def test_synthetic() -> None:
    pass
"""


@pytest.fixture(scope="module")
def features() -> dict[str, str]:
    return parse_inventory(ADR_0009.read_text("utf-8"))


@pytest.fixture(scope="module")
def used() -> dict[str, list[str]]:
    return find_feature_ids(CONTRACT_TESTS)


def test_every_kept_or_changed_feature_is_covered_or_pending(
    features: dict[str, str], used: dict[str, list[str]]
) -> None:
    problems = uncovered_features(features, used, PENDING)

    assert not problems, (
        "Mark a contract test with @pytest.mark.feature(...) for each of these:\n"
        + "\n".join(problems)
    )


def test_pending_stays_empty() -> None:
    # Every feature that ADR-0009 keeps or changes has a contract test.
    assert not PENDING, (
        "Add a contract test for each of these features instead of listing them in "
        "PENDING in src/tests/contract/inventory.py: " + ", ".join(sorted(PENDING))
    )


def test_no_pending_feature_is_covered(
    features: dict[str, str], used: dict[str, list[str]]
) -> None:
    problems = stale_pending_features(features, used, PENDING)

    assert not problems, (
        "Remove these ids from PENDING in src/tests/contract/inventory.py:\n"
        + "\n".join(problems)
    )


def test_every_feature_used_by_a_test_exists_and_is_not_dropped(
    features: dict[str, str], used: dict[str, list[str]]
) -> None:
    problems = invalid_feature_ids(features, used)

    assert not problems, "Fix these feature ids:\n" + "\n".join(problems)


def test_adr_0009_lists_consecutive_features_with_known_dispositions(
    features: dict[str, str],
) -> None:
    assert list(features) == [
        f"F-{number:02d}" for number in range(1, len(features) + 1)
    ]
    assert {disposition.split()[0] for disposition in features.values()} == {
        "Keep",
        "Change",
        "Drop",
    }


def test_parse_inventory_maps_feature_rows_to_their_dispositions() -> None:
    assert parse_inventory(TABLE) == {
        "F-01": "Change C-01, C-02",
        "F-02": "Keep",
        "F-03": "Drop D-02",
    }


def test_parse_inventory_rejects_an_unknown_disposition() -> None:
    table = TABLE + "| F-04 | Maybe. | `src/d.py` | Perhaps |\n"

    with pytest.raises(ValueError, match="disposition of F-04 must start with Keep"):
        parse_inventory(table)


def test_parse_inventory_rejects_a_feature_listed_twice() -> None:
    table = TABLE + "| F-02 | Again. | `src/b.py` | Keep |\n"

    with pytest.raises(ValueError, match="F-02 is listed twice"):
        parse_inventory(table)


def test_python_feature_ids_finds_the_literal_ids_of_feature_markers() -> None:
    assert python_feature_ids(MARKERS) == [
        ("F-01", 3),
        ("F-02", 7),
        ("F-03", 7),
        ("F-04", 11),
        ("F-05", 15),
    ]


def test_find_feature_ids_scans_python_files_and_golden_cases(tmp_path: Path) -> None:
    (tmp_path / "test_one.py").write_text(MARKERS, encoding="utf-8")
    (tmp_path / "nested").mkdir()
    (tmp_path / "nested" / "test_two.py").write_text(
        'import pytest\n\n\n@pytest.mark.feature("F-02")\ndef test_two(): ...\n',
        encoding="utf-8",
    )
    (tmp_path / "cases" / "tree").mkdir(parents=True)
    (tmp_path / "cases" / "tree" / "defaults.yaml").write_text(
        "features: [F-02, F-09]\nexpect: {}\n", encoding="utf-8"
    )
    (tmp_path / "cases" / "tree" / "notes.yml").write_text(
        "features: [F-10]\n", encoding="utf-8"
    )
    (tmp_path / "data.yaml").write_text("features: [F-11]\n", encoding="utf-8")

    assert find_feature_ids(tmp_path) == {
        "F-01": ["test_one.py:3"],
        "F-02": ["nested/test_two.py:4", "test_one.py:7", "cases/tree/defaults.yaml"],
        "F-03": ["test_one.py:7"],
        "F-04": ["test_one.py:11"],
        "F-05": ["test_one.py:15"],
        "F-09": ["cases/tree/defaults.yaml"],
    }


@pytest.mark.parametrize(
    ("text", "problem"),
    [
        ("features: F-01\n", "'features' must be a list of feature ids"),
        ("features: [1]\n", "'features' must be a list of feature ids"),
        ("- F-01\n", "a golden case must be a mapping"),
    ],
)
def test_case_feature_ids_rejects_malformed_cases(text: str, problem: str) -> None:
    with pytest.raises(ValueError, match=f"broken.yaml: {problem}"):
        case_feature_ids(text, "broken.yaml")


def test_uncovered_features_names_kept_and_changed_features_without_a_test() -> None:
    features = parse_inventory(TABLE)

    assert uncovered_features(features, {"F-01": ["test_one.py:3"]}, set()) == [
        "F-02 (Keep) has no contract test and isn't in PENDING."
    ]
    assert uncovered_features(features, {"F-01": ["test_one.py:3"]}, {"F-02"}) == []


def test_stale_pending_features_names_covered_unknown_and_dropped_ids() -> None:
    features = parse_inventory(TABLE)
    used = {"F-01": ["test_one.py:3", "cases/tree/defaults.yaml"]}

    assert stale_pending_features(features, used, {"F-01", "F-02", "F-03", "F-99"}) == [
        "F-01 is in PENDING, but it's covered by test_one.py:3, "
        "cases/tree/defaults.yaml.",
        "F-03 is in PENDING, but ADR-0009 drops it (Drop D-02).",
        "F-99 is in PENDING, but ADR-0009 doesn't list it.",
    ]


def test_invalid_feature_ids_names_dropped_features() -> None:
    features = parse_inventory(TABLE)

    assert invalid_feature_ids(features, {"F-03": ["cases/tree/defaults.yaml"]}) == [
        "F-03 is used by cases/tree/defaults.yaml, but ADR-0009 drops it (Drop D-02)."
    ]


def test_a_test_using_an_unknown_feature_fails_the_check(tmp_path: Path) -> None:
    (tmp_path / "test_synthetic.py").write_text(SYNTHETIC_TEST, encoding="utf-8")

    problems = invalid_feature_ids(parse_inventory(TABLE), find_feature_ids(tmp_path))

    assert problems == [
        "F-99 is used by test_synthetic.py:6, but ADR-0009 doesn't list it."
    ]


def test_the_checks_pass_when_tests_and_pending_cover_the_inventory(
    tmp_path: Path,
) -> None:
    (tmp_path / "test_covered.py").write_text(
        'import pytest\n\npytestmark = pytest.mark.feature("F-01")\n', encoding="utf-8"
    )
    features = parse_inventory(TABLE)
    used = find_feature_ids(tmp_path)

    assert uncovered_features(features, used, {"F-02"}) == []
    assert stale_pending_features(features, used, {"F-02"}) == []
    assert invalid_feature_ids(features, used) == []
