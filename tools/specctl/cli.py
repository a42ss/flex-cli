"""Command line interface: python -m tools.specctl <command>."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Callable, Dict, List, Optional

from . import __version__
from .model import ADR, PLAN, TASK_STATUSES, Repo
from .parser import SpecctlError, find_root, load_repo
from .rules import validate_repo
from .workflow import (
    approve,
    document_summary,
    new_document,
    next_task,
    set_task_status,
    task_brief,
)


EXIT_OK = 0
EXIT_FAILED = 1
EXIT_NO_READY_TASK = 3


def _cmd_validate(repo: Repo, args: argparse.Namespace) -> int:
    issues = validate_repo(repo)
    for issue in issues:
        print(issue.format())
    errors = sum(1 for issue in issues if issue.is_error)
    warnings = len(issues) - errors
    plans, adrs = len(repo.plans), len(repo.adrs)
    if errors:
        print(
            f"FAILED: {errors} error(s), {warnings} warning(s) in {plans} plan(s) and {adrs} ADR(s)"
        )
        return EXIT_FAILED
    print(f"OK: {plans} plan(s) and {adrs} ADR(s) valid, {warnings} warning(s)")
    return EXIT_OK


def _cmd_list(repo: Repo, args: argparse.Namespace) -> int:
    print("Plans")
    for plan_id, plan in sorted(repo.plans.items()):
        done = sum(1 for task in plan.tasks if task.status == "done")
        progress = f"{done}/{len(plan.tasks)} done"
        print(f"  {plan_id}  {plan.status:<9}  {progress:<10}  {plan.title}")
    print("ADRs")
    for adr_id, adr in sorted(repo.adrs.items()):
        print(f"  {adr_id}   {adr.status:<9}  {adr.title}")
    return EXIT_OK


def _cmd_next(repo: Repo, args: argparse.Namespace) -> int:
    task, notes = next_task(repo, args.plan)
    if args.json:
        if task is None:
            print(json.dumps({"task": None, "reasons": notes}, indent=2))
        else:
            plan = repo.plan_of(task)
            print(
                json.dumps(
                    {
                        "task": task.id,
                        "title": task.title,
                        "status": task.status,
                        "agent": task.agent,
                        "plan": plan.id,
                        "plan_path": plan.path.as_posix(),
                    },
                    indent=2,
                )
            )
    elif task is None:
        print("No ready task.")
        for note in notes:
            print(f"  - {note}")
    else:
        print(task_brief(repo, task), end="")
    return EXIT_OK if task is not None else EXIT_NO_READY_TASK


def _cmd_show(repo: Repo, args: argparse.Namespace) -> int:
    if args.id in repo.tasks:
        print(task_brief(repo, repo.tasks[args.id]), end="")
        return EXIT_OK
    document = repo.find(args.id)
    if document is None:
        raise SpecctlError(f"unknown id {args.id}")
    print(document_summary(repo, document), end="")
    return EXIT_OK


def _cmd_task(repo: Repo, args: argparse.Namespace) -> int:
    for message in set_task_status(repo, args.id, args.status, args.reason):
        print(message)
    return EXIT_OK


def _cmd_approve(repo: Repo, args: argparse.Namespace) -> int:
    for message in approve(repo, args.id, args.by):
        print(message)
    return EXIT_OK


def _cmd_new(repo: Repo, args: argparse.Namespace) -> int:
    path = new_document(
        repo, PLAN if args.kind == "plan" else ADR, args.title, args.owner
    )
    print(f"created {path.relative_to(repo.root).as_posix()} (status: draft)")
    return EXIT_OK


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="specctl",
        description="Validate and drive spec-driven development "
        "(see docs/development/ai-workflow.md).",
    )
    parser.add_argument("--version", action="version", version=f"specctl {__version__}")
    parser.add_argument(
        "--root",
        type=Path,
        help="repository root (default: auto-detected from the cwd)",
    )
    commands = parser.add_subparsers(dest="command", required=True, metavar="<command>")

    commands.add_parser(
        "validate", help="validate all plans and ADRs (exit 1 on errors)"
    )
    commands.add_parser("list", help="list plans and ADRs with status and progress")

    next_parser = commands.add_parser(
        "next", help=f"show the next ready task (exit {EXIT_NO_READY_TASK} if none)"
    )
    next_parser.add_argument("--plan", help="only consider this plan")
    next_parser.add_argument(
        "--json", action="store_true", help="machine-readable output"
    )

    show_parser = commands.add_parser("show", help="show a task brief, plan or ADR")
    show_parser.add_argument("id", help="task, plan or ADR id")

    task_parser = commands.add_parser(
        "task", help="change a task's status (approved plans only)"
    )
    task_parser.add_argument("id", help="task id, e.g. PLAN-0001-T01")
    task_parser.add_argument("--status", required=True, choices=TASK_STATUSES)
    task_parser.add_argument(
        "--reason", help="why the task is blocked (required for 'blocked')"
    )

    approve_parser = commands.add_parser(
        "approve",
        help="HUMAN ONLY: approve a plan / accept an ADR and seal its content",
    )
    approve_parser.add_argument("id", help="plan or ADR id")
    approve_parser.add_argument("--by", required=True, help="approver GitHub handle")

    new_parser = commands.add_parser("new", help="scaffold a new draft plan or ADR")
    new_parser.add_argument("kind", choices=("plan", "adr"))
    new_parser.add_argument("title")
    new_parser.add_argument(
        "--owner", help="GitHub handle of the owner (default: first approver)"
    )
    return parser


COMMANDS: Dict[str, Callable[[Repo, argparse.Namespace], int]] = {
    "validate": _cmd_validate,
    "list": _cmd_list,
    "next": _cmd_next,
    "show": _cmd_show,
    "task": _cmd_task,
    "approve": _cmd_approve,
    "new": _cmd_new,
}


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        root = args.root.resolve() if args.root else find_root(Path.cwd())
        return COMMANDS[args.command](load_repo(root), args)
    except SpecctlError as exc:
        print(f"specctl: error: {exc}", file=sys.stderr)
        return EXIT_FAILED
