import json
import os
import shlex
import shutil
import subprocess
import sys

import pytest

from tools.specctl import workflow
from tools.specctl.cli import main
from tools.specctl.edits import set_front_lines
from tools.specctl.model import ADR, PLAN, Repo
from tools.specctl.parser import SpecctlError
from tools.specctl.rules import validate_repo
from tools.specctl.workflow import approve, new_document, next_task, set_task_status

from .helpers import REPO_ROOT, SpecRepo, adr_text, plan_text


def _errors(repo: Repo) -> list[str]:
    return [issue.message for issue in validate_repo(repo) if issue.is_error]


def _approved(spec_repo: SpecRepo) -> Repo:
    spec_repo.write_adr(adr_text())
    spec_repo.write_plan(plan_text(adrs=["ADR-0001"]))
    approve(spec_repo.load(), "ADR-0001", "alice")
    approve(spec_repo.load(), "PLAN-0001", "@alice")
    return spec_repo.load()


def test_approval_requires_an_approver_and_accepted_adrs(
    spec_repo: SpecRepo,
) -> None:
    spec_repo.write_adr(adr_text())
    spec_repo.write_plan(plan_text(adrs=["ADR-0001"]))

    with pytest.raises(SpecctlError, match="not an approver"):
        approve(spec_repo.load(), "PLAN-0001", "mallory")
    with pytest.raises(SpecctlError, match="ADR-0001 is 'proposed'"):
        approve(spec_repo.load(), "PLAN-0001", "alice")

    approve(spec_repo.load(), "ADR-0001", "alice")
    approve(spec_repo.load(), "PLAN-0001", "alice")
    repo = spec_repo.load()
    assert repo.adrs["ADR-0001"].status == "accepted"
    assert repo.plans["PLAN-0001"].status == "approved"
    assert repo.plans["PLAN-0001"].front["approval"]["by"] == "alice"
    assert _errors(repo) == []


def test_approval_keeps_human_formatting(spec_repo: SpecRepo) -> None:
    repo = _approved(spec_repo)
    text = (spec_repo.root / repo.plans["PLAN-0001"].path).read_text(encoding="utf-8")

    assert "status: approved  # a human comment that must survive edits\n" in text
    assert "adrs: [ADR-0001]\n" in text


def test_changing_sealed_content_is_an_error(spec_repo: SpecRepo) -> None:
    repo = _approved(spec_repo)
    path = spec_repo.root / repo.plans["PLAN-0001"].path
    path.write_text(
        path.read_text(encoding="utf-8").replace(
            "Cache widget lookups.", "Rewrite it all."
        ),
        encoding="utf-8",
    )

    assert any(
        "content changed after approval" in message
        for message in _errors(spec_repo.load())
    )


def test_next_task_follows_dependencies_and_resumes_work_in_progress(
    spec_repo: SpecRepo,
) -> None:
    repo = _approved(spec_repo)
    task, _ = next_task(repo)
    assert task is not None and task.id == "PLAN-0001-T01"
    with pytest.raises(SpecctlError, match="unfinished task"):
        set_task_status(repo, "PLAN-0001-T02", "in-progress")

    set_task_status(spec_repo.load(), "PLAN-0001-T01", "in-progress")
    task, _ = next_task(spec_repo.load())
    assert task is not None and task.id == "PLAN-0001-T01"

    set_task_status(spec_repo.load(), "PLAN-0001-T01", "done")
    task, _ = next_task(spec_repo.load())
    assert task is not None and task.id == "PLAN-0001-T02"


def test_tasks_of_unapproved_plans_cannot_start(spec_repo: SpecRepo) -> None:
    spec_repo.write_plan(plan_text(status="review"))
    repo = spec_repo.load()

    task, notes = next_task(repo)
    assert task is None and "no approved plans" in notes[0]
    with pytest.raises(SpecctlError, match="only tasks of approved plans"):
        set_task_status(repo, "PLAN-0001-T01", "in-progress")


def test_blocking_requires_a_reason_and_keeps_the_seal(
    spec_repo: SpecRepo,
) -> None:
    _approved(spec_repo)
    with pytest.raises(SpecctlError, match="reason is required"):
        set_task_status(spec_repo.load(), "PLAN-0001-T01", "blocked")

    set_task_status(
        spec_repo.load(), "PLAN-0001-T01", "blocked", "Need a decision: which TTL?"
    )
    repo = spec_repo.load()
    assert repo.tasks["PLAN-0001-T01"].blocked_reason == "Need a decision: which TTL?"
    task, notes = next_task(repo)
    assert task is None and "Need a decision: which TTL?" in notes[0]
    assert _errors(repo) == []

    set_task_status(repo, "PLAN-0001-T01", "in-progress")
    assert spec_repo.load().tasks["PLAN-0001-T01"].blocked_reason is None


def test_finishing_the_last_task_completes_the_plan(spec_repo: SpecRepo) -> None:
    _approved(spec_repo)
    for task_id in ("PLAN-0001-T01", "PLAN-0001-T02"):
        set_task_status(spec_repo.load(), task_id, "in-progress")
        messages = set_task_status(spec_repo.load(), task_id, "done")

    repo = spec_repo.load()
    assert "plan status 'done'" in messages[-1]
    assert repo.plans["PLAN-0001"].status == "done"
    assert _errors(repo) == []
    assert next_task(repo)[0] is None


def test_reopening_a_done_task_reopens_the_plan_unless_work_depends_on_it(
    spec_repo: SpecRepo,
) -> None:
    _approved(spec_repo)
    for task_id in ("PLAN-0001-T01", "PLAN-0001-T02"):
        set_task_status(spec_repo.load(), task_id, "in-progress")
        set_task_status(spec_repo.load(), task_id, "done")

    messages = set_task_status(spec_repo.load(), "PLAN-0001-T02", "in-progress")
    repo = spec_repo.load()
    assert "reopened" in messages[-1]
    assert repo.plans["PLAN-0001"].status == "approved"
    task, _ = next_task(repo)
    assert task is not None and task.id == "PLAN-0001-T02"
    with pytest.raises(SpecctlError, match="cannot reopen PLAN-0001-T01"):
        set_task_status(repo, "PLAN-0001-T01", "todo")
    assert _errors(spec_repo.load()) == []


def test_unblocking_removes_a_multiline_reason_completely(
    spec_repo: SpecRepo,
) -> None:
    repo = _approved(spec_repo)
    path = spec_repo.root / repo.plans["PLAN-0001"].path
    path.write_text(
        path.read_text(encoding="utf-8").replace(
            "status: todo\ndepends_on: []\nagent: implementer\n",
            "status: blocked\ndepends_on: []\nagent: implementer\nblocked_reason: |-\n"
            "  Need human input.\n\n  1: example\n  x: example\n",
            1,
        ),
        encoding="utf-8",
    )
    assert _errors(spec_repo.load()) == []

    set_task_status(spec_repo.load(), "PLAN-0001-T01", "todo")
    repo = spec_repo.load()
    assert repo.tasks["PLAN-0001-T01"].meta == {
        "status": "todo",
        "depends_on": [],
        "agent": "implementer",
    }
    assert "example" not in path.read_text(encoding="utf-8")
    assert _errors(repo) == []


def test_failed_post_edit_checks_restore_the_file(
    spec_repo: SpecRepo, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _approved(spec_repo)
    path = spec_repo.root / repo.plans["PLAN-0001"].path
    before = path.read_text(encoding="utf-8")

    def explode(*args: object, **kwargs: object) -> None:
        raise RuntimeError("boom")

    monkeypatch.setattr(workflow, "validate_document", explode)
    with pytest.raises(SpecctlError, match="rolled back"):
        set_task_status(repo, "PLAN-0001-T01", "in-progress")
    assert path.read_text(encoding="utf-8") == before


def test_superseded_adrs_put_plans_on_hold(spec_repo: SpecRepo) -> None:
    repo = _approved(spec_repo)
    spec_repo.write_adr(adr_text("ADR-0002", title="Use better widgets"), slug="better")
    approve(spec_repo.load(), "ADR-0002", "alice")
    adr_path = spec_repo.root / repo.adrs["ADR-0001"].path
    adr_path.write_text(
        adr_path.read_text(encoding="utf-8").replace(
            "status: accepted", "status: superseded\nsuperseded_by: ADR-0002", 1
        ),
        encoding="utf-8",
    )
    repo = spec_repo.load()
    assert _errors(repo) == []
    task, notes = next_task(repo)
    assert task is None and "ADR-0001, which is 'superseded'" in notes[0]

    spec_repo.write_plan(plan_text(plan_id="PLAN-0002", adrs=["ADR-0001"]), slug="new")
    with pytest.raises(SpecctlError, match="reference ADR-0002"):
        approve(spec_repo.load(), "PLAN-0002", "alice")


@pytest.mark.skipif(shutil.which("make") is None, reason="needs make")
def test_make_targets_pass_arguments_literally(spec_repo: SpecRepo) -> None:
    _approved(spec_repo)
    shutil.copy(REPO_ROOT / "Makefile", spec_repo.root / "Makefile")
    reason = 'Confirm `printf EXECUTED`, $HOME, $(shell echo X) and "it\'s"'
    env = {
        k: v
        for k, v in os.environ.items()
        if k not in ("MAKEFLAGS", "MFLAGS", "MAKELEVEL")
    }
    result = subprocess.run(  # noqa: S603 -- Controlled Makefile fixture uses fixed arguments.
        [  # noqa: S607 -- The test intentionally resolves make through PATH.
            "make",
            "-s",
            "specs-task",
            "ID=PLAN-0001-T01",
            "STATUS=blocked",
            f"REASON={reason}",
            f"SPECCTL={shlex.quote(sys.executable)} -m tools.specctl",
        ],
        cwd=spec_repo.root,
        env={**env, "PYTHONPATH": str(REPO_ROOT)},
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert spec_repo.load().tasks["PLAN-0001-T01"].blocked_reason == reason


def test_amending_an_approved_plan_keeps_completed_tasks(
    spec_repo: SpecRepo,
) -> None:
    repo = _approved(spec_repo)
    set_task_status(repo, "PLAN-0001-T01", "in-progress")
    set_task_status(spec_repo.load(), "PLAN-0001-T01", "done")

    path = spec_repo.root / repo.plans["PLAN-0001"].path
    text = set_front_lines(path.read_text(encoding="utf-8"), "approval", None)
    text = text.replace("status: approved", "status: review")
    path.write_text(
        text.replace("Cache widget lookups.", "Cache with a TTL."), encoding="utf-8"
    )
    assert _errors(spec_repo.load()) == []

    approve(spec_repo.load(), "PLAN-0001", "alice")
    repo = spec_repo.load()
    assert repo.tasks["PLAN-0001-T01"].status == "done"
    assert _errors(repo) == []
    task, _ = next_task(repo)
    assert task is not None and task.id == "PLAN-0001-T02"


def test_plans_wait_for_prerequisite_plans(spec_repo: SpecRepo) -> None:
    spec_repo.write_plan(plan_text())
    spec_repo.write_plan(
        plan_text(plan_id="PLAN-0002", depends_on=["PLAN-0001"]), slug="next"
    )
    with pytest.raises(SpecctlError, match="depends on PLAN-0001, which is 'review'"):
        approve(spec_repo.load(), "PLAN-0002", "alice")

    approve(spec_repo.load(), "PLAN-0001", "alice")
    approve(spec_repo.load(), "PLAN-0002", "alice")
    task, notes = next_task(spec_repo.load(), "PLAN-0002")
    assert task is None and "waiting for plan(s) to be done: PLAN-0001" in notes[0]


def test_new_documents_from_templates_are_valid_drafts(
    spec_repo: SpecRepo,
) -> None:
    new_document(spec_repo.load(), PLAN, "Ship: the widget")
    new_document(spec_repo.load(), ADR, "Use widgets")
    path = new_document(spec_repo.load(), ADR, "Use gadgets # carefully")
    repo = spec_repo.load()

    assert repo.plans["PLAN-0001"].title == "Ship: the widget"
    assert sorted(repo.adrs) == ["ADR-0001", "ADR-0002"]
    assert repo.adrs["ADR-0002"].title == "Use gadgets # carefully"
    assert 'title: "Use gadgets # carefully"\n' in path.read_text(encoding="utf-8")
    issues = validate_repo(repo)
    assert [issue for issue in issues if issue.is_error] == []
    assert any("placeholder" in issue.message for issue in issues)


def test_cli_exit_codes_and_json_output(
    spec_repo: SpecRepo, capsys: pytest.CaptureFixture[str]
) -> None:
    root = str(spec_repo.root)
    assert main(["--root", root, "validate"]) == 0
    assert main(["--root", root, "next"]) == 3

    _approved(spec_repo)
    capsys.readouterr()
    assert main(["--root", root, "next", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert (payload["task"], payload["plan"]) == ("PLAN-0001-T01", "PLAN-0001")

    spec_repo.write_plan(
        plan_text(plan_id="PLAN-0002", adrs=["ADR-0404"]), slug="broken"
    )
    assert main(["--root", root, "validate"]) == 1
    assert "unknown ADR 'ADR-0404'" in capsys.readouterr().out
