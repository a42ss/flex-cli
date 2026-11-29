"""Validation rules for plans and architecture decision records (ADRs)."""

from __future__ import annotations

import datetime as dt
import re
from collections.abc import Sequence
from typing import Any

from .model import (
    ADR_ID_RE,
    ADR_REQUIRED_SECTIONS,
    ADR_STATUSES,
    CONFIG_FILE,
    PLAN,
    PLAN_ID_RE,
    PLAN_REQUIRED_SECTIONS,
    PLAN_SEALED_STATUSES,
    PLAN_STATUSES,
    REQUIRED_FRONT_KEYS,
    TASK_META_KEYS,
    TASK_STATUSES,
    Document,
    Issue,
    Repo,
    Task,
)
from .parser import fence_mask
from .seal import compute_digest

PLACEHOLDER_RE = re.compile(r"\{\{[^{}]*\}\}|\bTBD\b|\bTODO:|\bFIXME\b|\?\?\?")
INLINE_CODE_RE = re.compile(r"`[^`]*`")


class _Reporter:
    def __init__(self, document: Document) -> None:
        self.path = document.path.as_posix()
        self.issues: list[Issue] = []

    def error(self, line: int, message: str) -> None:
        self.issues.append(Issue("error", self.path, line, message))

    def warning(self, line: int, message: str) -> None:
        self.issues.append(Issue("warning", self.path, line, message))

    def readiness(self, strict: bool, line: int, message: str) -> None:
        (self.error if strict else self.warning)(line, message)


def validate_repo(repo: Repo) -> list[Issue]:
    issues = list(repo.load_issues)
    for document in repo.documents:
        issues.extend(validate_document(repo, document))
    issues.extend(_cycle_issues(repo))
    return sorted(issues, key=lambda issue: (issue.path, issue.line, issue.message))


def validate_document(
    repo: Repo, document: Document, approving: bool = False
) -> list[Issue]:
    """Validate one document.

    With approving=True the document is checked as if it were being approved now:
    readiness rules are strict and the (not yet written) approval seal is not checked.
    """
    reporter = _Reporter(document)
    if document.front_error:
        reporter.error(1, document.front_error)
        return reporter.issues
    _check_front_matter(document, reporter)
    if document.kind == PLAN:
        _validate_plan(repo, document, reporter, approving)
    else:
        _validate_adr(repo, document, reporter, approving)
    return reporter.issues


def _check_front_matter(document: Document, reporter: _Reporter) -> None:
    front = document.front
    for key in REQUIRED_FRONT_KEYS:
        if front.get(key) in (None, ""):
            reporter.error(
                _front_line(document, key), f"missing front matter key '{key}'"
            )

    id_re = PLAN_ID_RE if document.kind == PLAN else ADR_ID_RE
    example = "PLAN-0001" if document.kind == PLAN else "ADR-0001"
    if document.id:
        if not id_re.match(document.id):
            reporter.error(
                _front_line(document, "id"),
                f"invalid id '{document.id}' (expected the form {example})",
            )
        elif not (
            document.path.name == f"{document.id}.md"
            or document.path.name.startswith(f"{document.id}-")
        ):
            reporter.error(1, f"file name must start with '{document.id}-'")

    statuses = PLAN_STATUSES if document.kind == PLAN else ADR_STATUSES
    if document.status and document.status not in statuses:
        reporter.error(
            _front_line(document, "status"),
            f"invalid status '{document.status}' (allowed: {', '.join(statuses)})",
        )

    dates: dict[str, dt.date] = {}
    for key in ("created", "updated"):
        value = front.get(key)
        parsed = _as_date(value)
        if value not in (None, "") and parsed is None:
            reporter.error(
                _front_line(document, key), f"'{key}' must be an ISO date (YYYY-MM-DD)"
            )
        elif parsed is not None:
            dates[key] = parsed
    if (
        "created" in dates
        and "updated" in dates
        and dates["updated"] < dates["created"]
    ):
        reporter.warning(
            _front_line(document, "updated"), "'updated' is earlier than 'created'"
        )

    for key in ("adrs", "depends_on", "supersedes"):
        if key in front and not isinstance(front[key], list):
            reporter.error(_front_line(document, key), f"'{key}' must be a list")


def _validate_plan(
    repo: Repo, plan: Document, reporter: _Reporter, approving: bool
) -> None:
    status = "approved" if approving else plan.status
    strict = status != "draft"
    _check_readiness(plan, reporter, strict, PLAN_REQUIRED_SECTIONS)

    tasks_section = plan.section("Tasks")
    if not plan.tasks:
        reporter.readiness(
            strict, tasks_section.line if tasks_section else 1, "plan has no tasks"
        )
    for heading in plan.malformed_task_headings:
        reporter.error(
            heading.line,
            f"malformed task heading '### {heading.title}' "
            f"(expected '### {plan.id or 'PLAN-NNNN'}-TNN: <title>')",
        )
    for task in plan.tasks:
        _validate_task(repo, plan, task, reporter, strict)

    for adr_id in plan.list_field("adrs"):
        adr = repo.adrs.get(adr_id)
        line = _front_line(plan, "adrs")
        if adr is None:
            reporter.error(line, f"unknown ADR '{adr_id}' in 'adrs'")
        elif status not in PLAN_SEALED_STATUSES or adr.status == "accepted":
            continue
        elif adr.status in ("deprecated", "superseded") and not approving:
            reporter.warning(
                line,
                f"{adr_id} is '{adr.status}': the plan's remaining tasks are on hold "
                "until "
                "a human amends the plan to rely on accepted ADRs",
            )
        else:
            successor = adr.front.get("superseded_by")
            hint = (
                f"reference {successor}, which supersedes it"
                if adr.status == "superseded" and successor
                else f"accept it with: make specs-approve ID={adr_id} BY=<handle>"
            )
            reporter.error(
                line,
                f"{adr_id} is '{adr.status}': approved plans may only rely on accepted "
                f"ADRs ({hint})",
            )

    for dependency in plan.list_field("depends_on"):
        line = _front_line(plan, "depends_on")
        other = repo.plans.get(dependency)
        if dependency == plan.id:
            reporter.error(line, "a plan cannot depend on itself")
        elif other is None:
            reporter.error(line, f"unknown plan '{dependency}' in 'depends_on'")
        elif status == "approved" and other.status not in ("approved", "done"):
            reporter.error(
                line,
                f"depends on {dependency}, which is '{other.status}' "
                "(approve it first)",
            )

    if status in ("draft", "review"):
        started = [task.id for task in plan.tasks if task.status != "todo"]
        if started:
            reporter.warning(
                _front_line(plan, "status"),
                "plan is not approved but these tasks are not 'todo' "
                "(expected only while amending a previously approved plan): "
                + ", ".join(started),
            )
    if status == "done":
        unfinished = [task.id for task in plan.tasks if task.status != "done"]
        if unfinished:
            reporter.error(
                _front_line(plan, "status"),
                "plan is 'done' but these tasks are not: " + ", ".join(unfinished),
            )
    if (
        status == "approved"
        and plan.tasks
        and all(t.status == "done" for t in plan.tasks)
    ):
        reporter.warning(
            _front_line(plan, "status"), "all tasks are done; set status to 'done'"
        )

    _check_approval(repo, plan, reporter, approving)


def _validate_task(
    repo: Repo, plan: Document, task: Task, reporter: _Reporter, strict: bool
) -> None:
    if plan.id and not task.id.startswith(f"{plan.id}-T"):
        reporter.error(task.line, f"task id {task.id} must start with '{plan.id}-T'")
    if task.meta_error:
        reporter.error(task.line, f"{task.id}: {task.meta_error}")
        return

    unknown = sorted(set(task.meta) - TASK_META_KEYS)
    if unknown:
        reporter.error(
            task.line,
            f"{task.id}: unknown metadata key(s) {', '.join(unknown)} "
            f"(allowed: {', '.join(sorted(TASK_META_KEYS))})",
        )
    if task.status not in TASK_STATUSES:
        reporter.error(
            task.line,
            f"{task.id}: invalid status '{task.status}' "
            f"(allowed: {', '.join(TASK_STATUSES)})",
        )
    for key in ("agent", "blocked_reason"):
        if task.meta.get(key) is not None and not isinstance(task.meta[key], str):
            reporter.error(task.line, f"{task.id}: '{key}' must be a string")
    if task.agent not in repo.agents:
        reporter.error(
            task.line,
            f"{task.id}: unknown agent '{task.agent}' "
            f"(no .github/agents/{task.agent}.agent.md)",
        )
    if "depends_on" in task.meta and not isinstance(task.meta["depends_on"], list):
        reporter.error(task.line, f"{task.id}: 'depends_on' must be a list")
    for dependency in task.depends_on:
        if dependency == task.id:
            reporter.error(task.line, f"{task.id}: a task cannot depend on itself")
        elif dependency not in repo.tasks:
            reporter.error(
                task.line, f"{task.id}: unknown task '{dependency}' in 'depends_on'"
            )
    if task.status in ("in-progress", "done"):
        unfinished = [
            dependency
            for dependency in task.depends_on
            if dependency in repo.tasks and repo.tasks[dependency].status != "done"
        ]
        if unfinished:
            reporter.error(
                task.line,
                f"{task.id} is '{task.status}' but depends on unfinished task(s): "
                + ", ".join(unfinished),
            )
        waiting = [
            dependency
            for dependency in plan.list_field("depends_on")
            if dependency in repo.plans and repo.plans[dependency].status != "done"
        ]
        if waiting:
            reporter.warning(
                task.line,
                f"{task.id} is '{task.status}' but prerequisite plan(s) are not done: "
                + ", ".join(waiting)
                + " (this plan's tasks can't progress until they are)",
            )
    if task.status == "blocked" and not task.blocked_reason:
        reporter.error(task.line, f"{task.id}: blocked tasks need a 'blocked_reason'")
    elif task.status != "blocked" and task.blocked_reason:
        reporter.warning(
            task.line, f"{task.id}: 'blocked_reason' is set but status is not 'blocked'"
        )
    if not task.acceptance_criteria:
        reporter.readiness(
            strict,
            task.line,
            f"{task.id}: missing '**Acceptance criteria**' list with items",
        )


def _validate_adr(
    repo: Repo, adr: Document, reporter: _Reporter, approving: bool
) -> None:
    status = "accepted" if approving else adr.status
    _check_readiness(adr, reporter, status != "draft", ADR_REQUIRED_SECTIONS)

    for reference in adr.list_field("supersedes"):
        if reference not in repo.adrs:
            reporter.error(
                _front_line(adr, "supersedes"),
                f"unknown ADR '{reference}' in 'supersedes'",
            )
    superseded_by = adr.front.get("superseded_by")
    line = _front_line(adr, "superseded_by")
    if status == "superseded":
        if not superseded_by:
            reporter.error(
                _front_line(adr, "status"), "superseded ADRs need 'superseded_by'"
            )
        elif str(superseded_by) not in repo.adrs:
            reporter.error(line, f"unknown ADR '{superseded_by}' in 'superseded_by'")
    elif superseded_by:
        reporter.warning(line, "'superseded_by' is set but status is not 'superseded'")

    _check_approval(repo, adr, reporter, approving)


def _check_readiness(
    document: Document, reporter: _Reporter, strict: bool, sections: Sequence[str]
) -> None:
    expected = f"{document.id}: {document.title}"
    if document.h1 is None:
        reporter.readiness(strict, 1, f"missing H1 heading '# {expected}'")
    elif document.h1 != expected:
        reporter.readiness(
            strict, document.h1_line, f"H1 heading must be '# {expected}'"
        )

    for name in sections:
        section = document.section(name)
        if section is None:
            reporter.readiness(strict, 1, f"missing section '## {name}'")
        elif name != "Tasks" and not section.text.strip():
            reporter.readiness(strict, section.line, f"section '## {name}' is empty")

    lines = document.text.split("\n")
    mask = fence_mask(lines, document.front_end_line)
    for index, line in enumerate(lines):
        if mask[index]:
            continue
        match = PLACEHOLDER_RE.search(INLINE_CODE_RE.sub("", line))
        if match:
            reporter.readiness(
                strict, index + 1, f"unresolved placeholder '{match.group(0)}'"
            )


def _check_approval(
    repo: Repo, document: Document, reporter: _Reporter, approving: bool
) -> None:
    approval = document.front.get("approval")
    line = _front_line(document, "approval")
    if approving:
        return
    if not document.sealed:
        if approval is not None:
            reporter.warning(
                line,
                "stale 'approval' block on an unapproved document "
                "(remove it or re-approve)",
            )
        return
    if not isinstance(approval, dict):
        reporter.error(
            _front_line(document, "status"),
            f"status '{document.status}' requires an approval seal; "
            "an approver must run: "
            f"make specs-approve ID={document.id} BY=<github-handle>",
        )
        return
    approver = str(approval.get("by") or "").lstrip("@")
    if approver not in repo.approvers:
        reporter.error(
            line,
            f"approval.by '{approver}' is not an approver listed in "
            f"{CONFIG_FILE.as_posix()}",
        )
    if _as_date(approval.get("date")) is None:
        reporter.error(line, "approval.date must be an ISO date (YYYY-MM-DD)")
    sealed = approval.get("digest")
    actual = compute_digest(document)
    if sealed != actual:
        reporter.error(
            line,
            "content changed after approval (sealed digest does not match). "
            "Revert the change, or have an approver review it and re-approve: "
            f"make specs-approve ID={document.id} BY=<github-handle>",
        )


def _cycle_issues(repo: Repo) -> list[Issue]:
    """Report cycles in the combined execution graph of tasks and plans.

    A task waits for its `depends_on` tasks and its plan's dependencies. A plan is done
    when all its tasks are, so cycles can pass through both kinds of node.
    """
    graph: dict[str, list[str]] = {}
    for plan_id, plan in repo.plans.items():
        prerequisites = [
            other
            for other in plan.list_field("depends_on")
            if other in repo.plans and other != plan_id
        ]
        graph[plan_id] = [task.id for task in plan.tasks if task.id in repo.tasks]
        graph[plan_id] += prerequisites
        for task in plan.tasks:
            if repo.tasks.get(task.id) is task:
                graph[task.id] = [
                    dependency
                    for dependency in task.depends_on
                    if dependency in repo.tasks
                ] + prerequisites

    issues: list[Issue] = []
    reported: set[frozenset[str]] = set()
    for cycle in _find_cycles(graph):
        if frozenset(cycle) in reported:
            continue
        reported.add(frozenset(cycle))
        if cycle[0] in repo.tasks:
            task = repo.tasks[cycle[0]]
            path, line = repo.plan_of(task).path, task.line
        else:
            plan = repo.plans[cycle[0]]
            path, line = plan.path, _front_line(plan, "depends_on")
        issues.append(
            Issue(
                "error",
                path.as_posix(),
                line,
                "dependency cycle: " + " -> ".join(cycle),
            )
        )
    return issues


def _find_cycles(graph: dict[str, list[str]]) -> list[list[str]]:
    visiting, done = set(), set()
    cycles: list[list[str]] = []

    def visit(node: str, stack: list[str]) -> None:
        visiting.add(node)
        stack.append(node)
        for successor in graph.get(node, []):
            if successor == node or successor not in graph:
                continue
            if successor in visiting:
                cycles.append([*stack[stack.index(successor) :], successor])
            elif successor not in done:
                visit(successor, stack)
        stack.pop()
        visiting.discard(node)
        done.add(node)

    for node in sorted(graph):
        if node not in done:
            visit(node, [])
    return cycles


def _front_line(document: Document, key: str) -> int:
    key_re = re.compile(rf"^{re.escape(key)}\s*:")
    lines = document.text.split("\n")
    for index in range(1, max(document.front_end_line - 1, 1)):
        if key_re.match(lines[index]):
            return index + 1
    return 1


def _as_date(value: Any) -> dt.date | None:
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    if isinstance(value, str):
        try:
            return dt.date.fromisoformat(value)
        except ValueError:
            return None
    return None
