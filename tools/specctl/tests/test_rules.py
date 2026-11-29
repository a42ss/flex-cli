from pathlib import Path

import pytest

from tools.specctl.model import PLAN, Issue
from tools.specctl.parser import parse_document
from tools.specctl.rules import validate_repo
from tools.specctl.seal import compute_digest

from .helpers import SpecRepo, plan_text, task_block


def _errors(issues: list[Issue]) -> list[str]:
    return [issue.message for issue in issues if issue.is_error]


def _warnings(issues: list[Issue]) -> list[str]:
    return [issue.message for issue in issues if not issue.is_error]


def _digest(text: str) -> str:
    return compute_digest(
        parse_document(PLAN, Path("docs/plans/PLAN-0001-plan.md"), text)
    )


def test_parses_tasks_metadata_and_acceptance_criteria(spec_repo: SpecRepo) -> None:
    spec_repo.write_plan(plan_text())
    repo = spec_repo.load()

    tasks = repo.plans["PLAN-0001"].tasks
    assert [task.id for task in tasks] == ["PLAN-0001-T01", "PLAN-0001-T02"]
    assert tasks[1].depends_on == ["PLAN-0001-T01"]
    assert tasks[1].acceptance_criteria == ["`make test` passes."]
    assert validate_repo(repo) == []


def test_headings_inside_code_fences_are_ignored(spec_repo: SpecRepo) -> None:
    fenced_example = "```markdown\n## Tasks\n### PLAN-0001-T99: not a task\n```\n"
    spec_repo.write_plan(
        plan_text(tasks=[task_block("PLAN-0001-T01") + "\n" + fenced_example])
    )
    plan = spec_repo.load().plans["PLAN-0001"]

    assert [task.id for task in plan.tasks] == ["PLAN-0001-T01"]
    assert [section.title for section in plan.sections].count("Tasks") == 1


def test_placeholders_are_warnings_in_drafts_and_errors_from_review_on(
    spec_repo: SpecRepo,
) -> None:
    draft = plan_text(status="draft").replace("Widgets are slow.", "TBD")
    path = spec_repo.write_plan(draft)
    issues = validate_repo(spec_repo.load())
    assert _errors(issues) == []
    assert any("placeholder 'TBD'" in message for message in _warnings(issues))

    path.write_text(draft.replace("status: draft", "status: review"), encoding="utf-8")
    assert any(
        "placeholder 'TBD'" in m for m in _errors(validate_repo(spec_repo.load()))
    )


def test_reports_broken_references_and_task_metadata(spec_repo: SpecRepo) -> None:
    tasks = [
        task_block("PLAN-0001-T01", agent="ghost"),
        task_block("PLAN-0001-T02", depends_on=["PLAN-0001-T09"], criteria=()),
        task_block("PLAN-0001-T03", status="blocked"),
    ]
    spec_repo.write_plan(plan_text(adrs=["ADR-0042"], tasks=tasks))
    issues = validate_repo(spec_repo.load())
    messages = _errors(issues)

    for expected in (
        "unknown ADR 'ADR-0042'",
        "unknown agent 'ghost'",
        "unknown task 'PLAN-0001-T09'",
        "missing '**Acceptance criteria**'",
        "blocked tasks need a 'blocked_reason'",
    ):
        assert any(expected in message for message in messages), expected
    assert any("plan is not approved but" in message for message in _warnings(issues))


def test_detects_task_dependency_cycles(spec_repo: SpecRepo) -> None:
    tasks = [
        task_block("PLAN-0001-T01", depends_on=["PLAN-0001-T02"]),
        task_block("PLAN-0001-T02", depends_on=["PLAN-0001-T01"]),
    ]
    spec_repo.write_plan(plan_text(tasks=tasks))

    assert any(
        "dependency cycle" in m for m in _errors(validate_repo(spec_repo.load()))
    )


def test_detects_cycles_through_plan_dependencies(spec_repo: SpecRepo) -> None:
    tasks = [task_block("PLAN-0001-T01", depends_on=["PLAN-0002-T01"])]
    spec_repo.write_plan(plan_text(tasks=tasks))
    spec_repo.write_plan(
        plan_text(plan_id="PLAN-0002", depends_on=["PLAN-0001"]), slug="next"
    )

    assert any(
        "dependency cycle: " in m and "PLAN-0002-T01" in m
        for m in _errors(validate_repo(spec_repo.load()))
    )


@pytest.mark.parametrize("where", ["front matter", "task metadata"])
def test_duplicate_yaml_keys_are_errors(spec_repo: SpecRepo, where: str) -> None:
    text = plan_text()
    if where == "front matter":
        text = text.replace("owner: alice\n", "owner: alice\nowner: bob\n", 1)
    else:
        text = text.replace("status: todo\n", "status: todo\nstatus: done\n", 1)
    spec_repo.write_plan(text)

    assert any("duplicate key" in m for m in _errors(validate_repo(spec_repo.load())))


def test_started_tasks_need_finished_dependencies(spec_repo: SpecRepo) -> None:
    tasks = [
        task_block("PLAN-0001-T01"),
        task_block("PLAN-0001-T02", status="done", depends_on=["PLAN-0001-T01"]),
    ]
    spec_repo.write_plan(plan_text(tasks=tasks))

    assert any(
        "depends on unfinished task(s): PLAN-0001-T01" in m
        for m in _errors(validate_repo(spec_repo.load()))
    )


def test_digest_ignores_mutable_fields() -> None:
    base = plan_text()
    progressed = (
        base.replace("status: review", "status: approved")
        .replace("updated: 2026-01-01", "updated: 2026-02-02")
        .replace("status: todo\n", "status: blocked\nblocked_reason: waiting\n", 1)
        + "\n\n"
    )

    assert _digest(progressed) == _digest(base)


@pytest.mark.parametrize(
    "old, new",
    [
        ("Cache widget lookups.", "Cache everything."),
        ("- [ ] `make test` passes.", "- [ ] `make lint` passes."),
        ("title: Improve widgets", "title: Improve gadgets"),
        ("depends_on: [PLAN-0001-T01]", "depends_on: []"),
        ("agent: implementer", "agent: reviewer"),
        ("Cache widget lookups.", "Cache widget lookups.  "),
    ],
)
def test_digest_changes_when_sealed_content_changes(old: str, new: str) -> None:
    base = plan_text()
    assert old in base

    assert _digest(base.replace(old, new, 1)) != _digest(base)
