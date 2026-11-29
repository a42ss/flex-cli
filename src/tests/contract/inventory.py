"""The ADR-0009 inventory, and the feature ids that the contract tests use.

test_inventory.py checks three rules with these functions:

- every feature that ADR-0009 keeps or changes is covered by a contract test or is in
  PENDING (uncovered_features);
- no feature in PENDING is covered by a test, and PENDING lists only features that
  ADR-0009 keeps or changes (stale_pending_features);
- every id that a test uses is a feature that ADR-0009 lists and doesn't drop
  (invalid_feature_ids).
"""

import ast
import re
from collections.abc import Collection, Mapping, Sequence
from pathlib import Path

import yaml

REPOSITORY = Path(__file__).resolve().parents[3]
ADR_0009 = (
    REPOSITORY
    / "docs"
    / "architecture"
    / "decisions"
    / "ADR-0009-functional-baseline-for-the-architecture-consolidation.md"
)
CONTRACT_TESTS = Path(__file__).resolve().parent

# The features that don't have a contract test yet. Each task of PLAN-0004 removes the
# ids that its tests cover.
PENDING: frozenset[str] = frozenset(
    {
        "F-01",
        "F-02",
        "F-03",
        "F-04",
        "F-05",
        "F-06",
        "F-07",
        "F-08",
        "F-09",
        "F-10",
        "F-11",
        "F-12",
        "F-13",
        "F-14",
        "F-15",
        "F-16",
        "F-17",
        "F-18",
        "F-19",
        "F-20",
        "F-21",
        "F-22",
        "F-23",
        "F-24",
        "F-25",
        "F-26",
        "F-27",
        "F-28",
        "F-29",
        "F-30",
        "F-31",
        "F-32",
        "F-33",
        "F-34",
        "F-35",
        "F-36",
        "F-39",
        "F-40",
        "F-41",
        "F-42",
        "F-43",
        "F-44",
        "F-45",
        "F-46",
        "F-47",
        "F-48",
        "F-49",
        "F-50",
        "F-51",
        "F-52",
    }
)

FEATURE_ID = re.compile(r"F-\d+")
DISPOSITION = re.compile(r"(Keep|Change|Drop)\b")


def parse_inventory(markdown: str) -> dict[str, str]:
    """Map the id of each inventory row ``| F-NN | ... | <disposition> |`` to its
    disposition, such as "Keep", "Change C-07, C-08" or "Drop D-02".

    Rows of other tables (C-NN, D-NN, R-NN) and other text are ignored. Raises
    ValueError for a disposition that doesn't start with Keep, Change or Drop, and for
    an id listed twice.
    """
    features: dict[str, str] = {}
    for number, line in enumerate(markdown.splitlines(), start=1):
        row = line.strip()
        if not row.startswith("|"):
            continue
        cells = [cell.strip() for cell in row.strip("|").split("|")]
        if len(cells) < 2 or not FEATURE_ID.fullmatch(cells[0]):
            continue
        feature, disposition = cells[0], cells[-1]
        if not DISPOSITION.match(disposition):
            raise ValueError(
                f"Line {number}: the disposition of {feature} must start with Keep, "
                f"Change or Drop, not {disposition!r}."
            )
        if feature in features:
            raise ValueError(f"Line {number}: {feature} is listed twice.")
        features[feature] = disposition
    return features


def is_dropped(disposition: str) -> bool:
    """Whether a disposition removes the feature (Drop D-NN)."""
    return disposition.startswith("Drop")


def find_feature_ids(directory: Path) -> dict[str, list[str]]:
    """Map each feature id that the tests below ``directory`` use to where they use it.

    Python files are parsed, not imported (see python_feature_ids()). Golden cases,
    ``cases/**/*.yaml``, list their ids under ``features:``. The locations are
    ``<path>:<line>`` for Python files and ``<path>`` for cases, relative to
    ``directory``.
    """
    used: dict[str, list[str]] = {}
    for path in sorted(directory.rglob("*.py")):
        name = path.relative_to(directory).as_posix()
        for feature, line in python_feature_ids(path.read_text("utf-8"), name):
            used.setdefault(feature, []).append(f"{name}:{line}")
    cases = directory / "cases"
    for path in sorted(cases.rglob("*.yaml") if cases.is_dir() else []):
        name = path.relative_to(directory).as_posix()
        for feature in case_feature_ids(path.read_text("utf-8"), name):
            used.setdefault(feature, []).append(name)
    return used


def python_feature_ids(
    source: str, filename: str = "<string>"
) -> list[tuple[str, int]]:
    """Return ``(id, line)`` for each feature id in the Python ``source``.

    An id counts when it's a string literal passed to a call of ``pytest.mark.feature``
    or ``feature``: in a decorator, in ``pytestmark`` or in
    ``pytest.param(..., marks=...)``. Other arguments, such as ``*case["features"]``,
    are ignored.
    """
    found = [
        (argument.value, argument.lineno)
        for node in ast.walk(ast.parse(source, filename))
        if isinstance(node, ast.Call) and _is_feature_marker(node.func)
        for argument in node.args
        if isinstance(argument, ast.Constant) and isinstance(argument.value, str)
    ]
    return sorted(found, key=lambda item: (item[1], item[0]))


def case_feature_ids(text: str, filename: str = "<string>") -> list[str]:
    """Return the feature ids that a golden case lists under ``features:``."""
    case = yaml.safe_load(text)
    if not isinstance(case, dict):
        raise ValueError(f"{filename}: a golden case must be a mapping.")
    features = case.get("features", [])
    if not isinstance(features, list) or not all(
        isinstance(feature, str) for feature in features
    ):
        raise ValueError(
            f"{filename}: 'features' must be a list of feature ids, such as [F-01]."
        )
    return features


def uncovered_features(
    features: Mapping[str, str],
    used: Mapping[str, Sequence[str]],
    pending: Collection[str],
) -> list[str]:
    """Explain each feature that ADR-0009 keeps or changes, that no test covers and
    that isn't in ``pending``."""
    return [
        f"{feature} ({disposition}) has no contract test and isn't in PENDING."
        for feature, disposition in sorted(features.items())
        if not is_dropped(disposition)
        and feature not in used
        and feature not in pending
    ]


def stale_pending_features(
    features: Mapping[str, str],
    used: Mapping[str, Sequence[str]],
    pending: Collection[str],
) -> list[str]:
    """Explain each id in ``pending`` that a test covers, or that isn't a feature that
    ADR-0009 keeps or changes."""
    problems = []
    for feature in sorted(pending):
        if feature in used:
            problems.append(
                f"{feature} is in PENDING, but it's covered by {_join(used[feature])}."
            )
        elif feature not in features:
            problems.append(f"{feature} is in PENDING, but ADR-0009 doesn't list it.")
        elif is_dropped(features[feature]):
            problems.append(
                f"{feature} is in PENDING, but ADR-0009 drops it ({features[feature]})."
            )
    return problems


def invalid_feature_ids(
    features: Mapping[str, str], used: Mapping[str, Sequence[str]]
) -> list[str]:
    """Explain each id that a test uses but that ADR-0009 doesn't list or drops."""
    problems = []
    for feature, locations in sorted(used.items()):
        if feature not in features:
            problems.append(
                f"{feature} is used by {_join(locations)}, but ADR-0009 doesn't "
                "list it."
            )
        elif is_dropped(features[feature]):
            problems.append(
                f"{feature} is used by {_join(locations)}, but ADR-0009 drops it "
                f"({features[feature]})."
            )
    return problems


def _is_feature_marker(function: ast.expr) -> bool:
    if isinstance(function, ast.Name):
        return function.id == "feature"
    return (
        isinstance(function, ast.Attribute)
        and function.attr == "feature"
        and isinstance(function.value, ast.Attribute)
        and function.value.attr == "mark"
        and isinstance(function.value.value, ast.Name)
        and function.value.value.id == "pytest"
    )


def _join(locations: Sequence[str]) -> str:
    return ", ".join(locations)
