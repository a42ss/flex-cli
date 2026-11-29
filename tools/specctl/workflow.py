"""Workflow operations: pick tasks, change statuses, approve and scaffold specs."""

from __future__ import annotations

import datetime as dt
import json
import re
from collections.abc import Callable
from pathlib import Path

from .edits import set_front_lines, set_front_value, set_task_value, yaml_scalar
from .model import (
    ADR,
    ADR_ID_RE,
    ADRS_DIR,
    CONFIG_FILE,
    PLAN,
    PLAN_ID_RE,
    PLANS_DIR,
    TASK_STATUSES,
    TEMPLATES_DIR,
    Document,
    Issue,
    Repo,
    Task,
)
from .parser import SpecctlError, load_repo
from .rules import validate_document, validate_repo
from .seal import compute_digest


def today() -> str:
    return dt.date.today().isoformat()


def _error_paths(issues: list[Issue]) -> set[str]:
    return {issue.path for issue in issues if issue.is_error}


def _plan_blockers(repo: Repo, plan: Document, broken: set[str]) -> str | None:
    if plan.path.as_posix() in broken:
        return "has validation errors (run: make specs-check)"
    for adr_id in plan.list_field("adrs"):
        adr = repo.adrs.get(adr_id)
        if adr is None:
            continue
        if adr.path.as_posix() in broken:
            return f"referenced {adr_id} has validation errors (run: make specs-check)"
        if adr.status in ("deprecated", "superseded"):
            return (
                f"relies on {adr_id}, which is '{adr.status}': a human must amend the "
                "plan to rely on accepted ADRs and re-approve it"
            )
    pending = [
        dependency
        for dependency in plan.list_field("depends_on")
        if dependency not in repo.plans or repo.plans[dependency].status != "done"
    ]
    if pending:
        return "waiting for plan(s) to be done: " + ", ".join(pending)
    return None


def _unfinished(repo: Repo, task_ids: list[str]) -> list[str]:
    return [
        task_id
        for task_id in task_ids
        if task_id not in repo.tasks or repo.tasks[task_id].status != "done"
    ]


def next_task(
    repo: Repo, only_plan: str | None = None
) -> tuple[Task | None, list[str]]:
    """Return the next task an agent should work on, plus reasons when nothing is ready.

    Within the first eligible approved plan (by id), an in-progress task is resumed
    before a new 'todo' task whose dependencies are all done is started.
    """
    broken = _error_paths(validate_repo(repo))
    notes: list[str] = []
    approved = [
        plan
        for plan_id, plan in sorted(repo.plans.items())
        if plan.status == "approved"
    ]
    if only_plan:
        if only_plan not in repo.plans:
            raise SpecctlError(f"unknown plan {only_plan}")
        approved = [plan for plan in approved if plan.id == only_plan]
    if not approved:
        notes.append(
            "no approved plans (an approver must run: make specs-approve ID=<PLAN-id>)"
        )
    for plan in approved:
        blocker = _plan_blockers(repo, plan, broken)
        if blocker:
            notes.append(f"{plan.id}: {blocker}")
            continue
        for task in plan.tasks:
            if task.status == "in-progress":
                if _unfinished(repo, task.depends_on):
                    notes.append(
                        f"{task.id} is in progress but its dependencies are not"
                    )
                    continue
                return task, notes
        for task in plan.tasks:
            if task.status == "todo" and not _unfinished(repo, task.depends_on):
                return task, notes
        blocked = [task for task in plan.tasks if task.status == "blocked"]
        if blocked:
            notes.append(
                f"{plan.id}: blocked: "
                + "; ".join(f"{task.id} ({task.blocked_reason})" for task in blocked)
            )
        else:
            notes.append(f"{plan.id}: no task is ready")
    return None, notes


def set_task_status(
    repo: Repo, task_id: str, status: str, reason: str | None = None
) -> list[str]:
    """Move a task to a new status, enforcing the workflow rules.

    Tasks of approved plans move freely in dependency order. A done task can be reopened
    (which also reopens a done plan) only while nothing that depends on it has started.
    """
    task = repo.tasks.get(task_id)
    if task is None:
        raise SpecctlError(f"unknown task {task_id}")
    if status not in TASK_STATUSES:
        raise SpecctlError(
            f"invalid status '{status}' (allowed: {', '.join(TASK_STATUSES)})"
        )
    reason = reason.strip() if reason else None
    if status == task.status and status != "blocked":
        return [f"{task.id}: already {status}"]
    if status == "blocked" and not reason:
        raise SpecctlError("a reason is required to block a task (--reason)")

    plan = repo.plan_of(task)
    reopening = task.status == "done"
    if plan.status == "abandoned":
        raise SpecctlError(f"{plan.id} is abandoned; its tasks can't change status")
    if plan.status not in ("approved", "done"):
        raise SpecctlError(
            f"{plan.id} is '{plan.status}': only tasks of approved plans can "
            "change status. "
            "An approver must review and approve it first "
            f"(make specs-approve ID={plan.id} "
            "BY=<github-handle>)."
        )
    blocker = _plan_blockers(repo, plan, _error_paths(validate_repo(repo)))
    if blocker:
        raise SpecctlError(f"{plan.id} {blocker}")
    if status in ("in-progress", "done"):
        pending = _unfinished(repo, task.depends_on)
        if pending:
            raise SpecctlError(
                f"{task.id} depends on unfinished task(s): {', '.join(pending)}"
            )
    if reopening:
        started = sorted(
            other.id
            for other in repo.tasks.values()
            if task.id in other.depends_on and other.status in ("in-progress", "done")
        )
        if plan.status == "done":
            started += sorted(
                other.id
                for other in repo.plans.values()
                if plan.id in other.list_field("depends_on")
                and any(t.status in ("in-progress", "done") for t in other.tasks)
            )
        if started:
            raise SpecctlError(
                f"cannot reopen {task.id}: work that depends on it has already started "
                f"({', '.join(started)}). Fix it in a follow-up commit instead."
            )

    plan_status = plan.status
    if status == "done" and all(
        other.status == "done" for other in plan.tasks if other is not task
    ):
        plan_status = "done"
    elif reopening:
        plan_status = "approved"

    path = repo.root / plan.path
    original = path.read_text(encoding="utf-8")
    text = set_task_value(original, task.id, "status", status)
    text = set_task_value(
        text,
        task.id,
        "blocked_reason",
        yaml_scalar(reason) if status == "blocked" and reason else None,
    )
    messages = [f"{task.id}: {task.status} -> {status}"]
    if plan_status != plan.status:
        text = set_front_value(text, "status", plan_status)
        text = set_front_value(text, "updated", today())
        messages.append(
            f"{plan.id}: all tasks done -> plan status 'done'"
            if plan_status == "done"
            else f"{plan.id}: reopened -> plan status 'approved'"
        )

    expected_reason = reason if status == "blocked" else None

    def verify(reloaded: Repo) -> str | None:
        moved = reloaded.tasks.get(task.id)
        owner = reloaded.plans.get(plan.id)
        if moved is None or moved.status != status:
            return f"{task.id} does not have status '{status}' after the edit"
        if moved.blocked_reason != expected_reason:
            return f"{task.id} does not have the expected blocked_reason after the edit"
        if owner is None or owner.status != plan_status:
            return f"{plan.id} does not have status '{plan_status}' after the edit"
        return None

    _write_checked(repo.root, path, original, text, plan.id, verify)
    return messages


def approve(repo: Repo, doc_id: str, approver: str) -> list[str]:
    document = repo.find(doc_id)
    if document is None:
        raise SpecctlError(f"unknown plan or ADR {doc_id}")
    approver = approver.lstrip("@")
    if approver not in repo.approvers:
        raise SpecctlError(
            f"'{approver}' is not an approver (see 'approvers' in "
            f"{CONFIG_FILE.as_posix()})"
        )
    final = (
        ("done", "abandoned")
        if document.kind == PLAN
        else ("rejected", "deprecated", "superseded")
    )
    if document.status in final:
        raise SpecctlError(
            f"{document.id} is '{document.status}' and cannot be approved"
        )
    errors = [
        issue
        for issue in validate_document(repo, document, approving=True)
        if issue.is_error
    ]
    if errors:
        raise SpecctlError(
            f"{document.id} is not ready for approval:\n"
            + "\n".join("  " + issue.format() for issue in errors)
        )

    target = "approved" if document.kind == PLAN else "accepted"
    if document.tasks and all(task.status == "done" for task in document.tasks):
        target = "done"
    digest = compute_digest(document)
    path = repo.root / document.path
    original = path.read_text(encoding="utf-8")
    text = set_front_value(original, "status", target)
    text = set_front_value(text, "updated", today())
    text = set_front_lines(
        text,
        "approval",
        [
            "approval:",
            f"  by: {yaml_scalar(approver)}",
            f"  date: {today()}",
            f"  digest: {json.dumps(digest)}",
        ],
    )

    def verify(reloaded: Repo) -> str | None:
        sealed = reloaded.find(document.id)
        if sealed is None or sealed.status != target:
            return f"{document.id} does not have status '{target}' after the edit"
        if (sealed.front.get("approval") or {}).get("digest") != digest:
            return f"{document.id} does not carry the new approval digest"
        return None

    _write_checked(repo.root, path, original, text, document.id, verify)
    return [f"{document.id}: {document.status} -> {target} (by {approver}, {digest})"]


def new_document(repo: Repo, kind: str, title: str, owner: str | None = None) -> Path:
    title = title.strip()
    if not title:
        raise SpecctlError("a title is required")
    template = repo.root / TEMPLATES_DIR / ("plan.md" if kind == PLAN else "adr.md")
    if not template.is_file():
        raise SpecctlError(
            f"missing template {template.relative_to(repo.root).as_posix()}"
        )
    prefix, id_re, directory = (
        ("PLAN", PLAN_ID_RE, PLANS_DIR)
        if kind == PLAN
        else ("ADR", ADR_ID_RE, ADRS_DIR)
    )
    numbers = [
        int(document.id.split("-")[1])
        for document in repo.documents
        if document.kind == kind and id_re.match(document.id)
    ]
    new_id = f"{prefix}-{max(numbers, default=0) + 1:04d}"
    slug = (
        re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:60].strip("-")
        or "untitled"
    )
    path = repo.root / directory / f"{new_id}-{slug}.md"
    if path.exists():
        raise SpecctlError(f"{path} already exists")

    values = {
        "id": new_id,
        "title": title,
        "date": today(),
        "owner": (owner or (repo.approvers[0] if repo.approvers else "owner")).lstrip(
            "@"
        ),
    }
    # Render the front matter title as YAML before the plain-text substitutions.
    text = set_front_value(
        template.read_text(encoding="utf-8"), "title", yaml_scalar(title)
    )
    for key, value in values.items():
        text = text.replace("{{" + key + "}}", value)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _write_checked(
    root: Path,
    path: Path,
    original: str,
    text: str,
    doc_id: str,
    verify: Callable[[Repo], str | None] | None = None,
) -> None:
    """Write an edit, re-validate the document and roll back if anything is wrong."""
    path.write_text(text, encoding="utf-8")
    try:
        reloaded = load_repo(root)
        document = reloaded.find(doc_id)
        if document is None:
            problems = [f"{doc_id} disappeared after the edit"]
        else:
            problems = [
                issue.format()
                for issue in validate_document(reloaded, document)
                if issue.is_error
            ]
        if not problems and verify is not None:
            problem = verify(reloaded)
            problems = [problem] if problem else []
    except Exception as exc:
        path.write_text(original, encoding="utf-8")
        raise SpecctlError(
            f"edit rolled back: checking {doc_id} failed with {exc!r}"
        ) from exc
    except BaseException:
        path.write_text(original, encoding="utf-8")
        raise
    if problems:
        path.write_text(original, encoding="utf-8")
        raise SpecctlError(
            f"edit rolled back because it would leave {doc_id} invalid:\n"
            + "\n".join("  " + problem for problem in problems)
        )


def task_brief(repo: Repo, task: Task) -> str:
    plan = repo.plan_of(task)
    dependency_items = []
    for dependency in task.depends_on:
        dependency_task = repo.tasks.get(dependency)
        status = dependency_task.status if dependency_task is not None else "missing"
        dependency_items.append(f"{dependency} ({status})")
    dependencies = ", ".join(dependency_items) or "none"
    lines = [
        f"# {task.id}: {task.title}",
        "",
        f"- Plan: {plan.id} - {plan.title} "
        f"({plan.path.as_posix()}), status: {plan.status}",
        f"- Task status: {task.status}",
        f"- Depends on: {dependencies}",
        f"- Agent: {task.agent} (.github/agents/{task.agent}.agent.md)",
    ]
    if task.blocked_reason:
        lines.append(f"- Blocked because: {task.blocked_reason}")
    lines += ["", "## Task", "", task.body.strip(), ""]
    for name in ("Goals", "Non-goals", "Approach", "Validation", "Risks"):
        section = plan.section(name)
        if section is not None and section.text.strip():
            lines += [f"## Plan {name.lower()}", "", section.text.strip(), ""]
    adr_ids = plan.list_field("adrs")
    if adr_ids:
        lines += ["## Architecture decisions to respect", ""]
        for adr_id in adr_ids:
            adr = repo.adrs.get(adr_id)
            lines.append(
                f"- {adr_id}: {adr.title} ({adr.path.as_posix()}, {adr.status})"
                if adr is not None
                else f"- {adr_id}: missing"
            )
        lines.append("")
    lines += [
        "## Workflow",
        "",
        f"- Start:  make specs-task ID={task.id} STATUS=in-progress",
        "- Finish: verify every acceptance criterion, run the quality gates, then "
        f"make specs-task ID={task.id} STATUS=done",
        f'- Stuck: make specs-task ID={task.id} STATUS=blocked REASON="<why>" and stop',
        f"- Commit: {task.id}: {task.title}",
    ]
    return "\n".join(lines).rstrip() + "\n"


def document_summary(repo: Repo, document: Document) -> str:
    lines = [
        f"# {document.id}: {document.title}",
        "",
        f"- Kind: {document.kind}",
        f"- Status: {document.status}",
        f"- File: {document.path.as_posix()}",
    ]
    if document.kind == PLAN:
        if document.list_field("adrs"):
            lines.append(f"- ADRs: {', '.join(document.list_field('adrs'))}")
        if document.list_field("depends_on"):
            lines.append(
                f"- Depends on: {', '.join(document.list_field('depends_on'))}"
            )
        lines += ["", "## Tasks", ""]
        for task in document.tasks:
            suffix = f" (blocked: {task.blocked_reason})" if task.blocked_reason else ""
            lines.append(f"- [{task.status}] {task.id}: {task.title}{suffix}")
    elif document.kind == ADR and document.front.get("superseded_by"):
        lines.append(f"- Superseded by: {document.front['superseded_by']}")
    return "\n".join(lines).rstrip() + "\n"
