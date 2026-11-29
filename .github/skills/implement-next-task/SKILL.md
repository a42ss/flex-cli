---
name: implement-next-task
description: Implement the next ready task (or a named task) of an approved plan in docs/plans. Picks the task with specctl, implements it with tests, verifies every acceptance criterion, updates the task status and commits. Use when asked to implement, continue or work on the plan or roadmap.
argument-hint: "[PLAN-NNNN | PLAN-NNNN-TNN] [all]"
---

# Implement the next task of an approved plan

Follow `AGENTS.md` at all times. This procedure covers one task. Repeat it only if the user
asked for more (see "Continuing").

## 1. Preflight

1. `git status --short` must be empty. If it isn't, stop and ask the user what to do with the
   changes.
2. Set up or synchronize the project environment with `make setup`.

## 2. Find the plan and switch to its branch

The plan branch holds the authoritative task statuses: `main` only learns about finished tasks
when the branch is merged. Pick the task only after switching.

1. Find the plan: the one the user named (`PLAN-NNNN`, or the prefix of a named task), or the
   plan of the task that `make specs-next` prints. If it prints `No ready task.` (make then
   reports `Error 3`), report the reasons it lists and stop.
2. Switch to `plan/<plan-id-lowercase>`. If the branch exists, run `git switch` to it and then
   `git merge --no-edit main`; on a conflict, run `git merge --abort` and ask the user.
   Otherwise create it with `git switch -c plan/<plan-id-lowercase> main`. Never work on `main`.

## 3. Select the task on the plan branch

1. `make specs-check` must report no errors. If it does, report them and stop. Don't fix specs.
2. If the user named a task, run `make specs-show ID=<TASK-ID>`. Its plan must be `approved`, its
   status `todo` or `in-progress`, and all of its `depends_on` tasks `done`. Otherwise report why
   and stop.
3. Otherwise run `make specs-next PLAN=<PLAN-ID>`. If it prints `No ready task.`, report the
   reasons and stop.

## 4. Prepare

1. `make specs-task ID=<TASK-ID> STATUS=in-progress` (skip if it is already in progress).
2. Read the whole brief, every ADR it lists, the code areas it names and their existing tests.
3. Write a short todo list that maps each acceptance criterion to how you will satisfy it and
   how you will verify it.

## 5. Implement

- Make the smallest change that satisfies every acceptance criterion, following the ADRs and
  `.github/instructions/*.instructions.md`.
- Where practical, write the test first and watch it fail, then make it pass.
- Don't touch plan or ADR content or unrelated files.
- If the task needs intermediate implementation commits, keep its status `in-progress` and
  use `<TASK-ID>: <task title>` for each. Run `make test` after each commit and require it to
  pass before continuing.

## 6. Verify

1. Run every command named in the acceptance criteria and compare the actual output with the
   expected result.
2. Run the gates: `make test`, `make lint` and `make specs-check`.
3. Review your own diff (`git diff`) for scope creep, debugging leftovers and secrets.

## 7. Complete

1. `make specs-task ID=<TASK-ID> STATUS=done`
2. Commit the code and the plan file together:
   `git add -A && git commit -m "<TASK-ID>: <task title>" -m "<what changed, why, how it was verified>"`
3. Run `make test` after the final implementation commit and require it to pass.
4. Report: the task, the files changed, the evidence for each acceptance criterion, gate results,
   and follow-ups or risks for the human.

## When blocked

Block instead of guessing when:

- the acceptance criteria are ambiguous or contradictory,
- the spec conflicts with the code or an accepted ADR,
- the task needs changes outside its scope,
- a gate fails for reasons unrelated to the task, or
- the environment can't be set up.

Then:

1. Discard partial code changes (`git restore --staged --worktree -- <paths>`), unless the user
   asked to keep them.
2. `make specs-task ID=<TASK-ID> STATUS=blocked REASON="<one sentence: what you need from a human>"`
3. `git add docs/plans && git commit -m "<TASK-ID>: blocked"`
4. Stop and report the reason, what you tried, and the options you see.

## Addressing review feedback

When a reviewer (the `reviewer` agent or a human) finds problems in a finished task:

1. On the plan branch, fix them in a follow-up commit:
   `git commit -m "<TASK-ID>: address review feedback"`. Leave task statuses unchanged.
2. Re-verify the affected acceptance criteria and the gates, and report the evidence.
3. Only if the task must be redone from scratch, reopen it with
   `make specs-task ID=<TASK-ID> STATUS=in-progress`. This also reopens a `done` plan, and
   specctl refuses it once later work depends on the task.

## Continuing

If the user asked for more than one task ("all", or a plan id), repeat from step 3 after each
completed task, staying on the same plan branch. Stop at the first blocked task or failed gate,
or when `make specs-next` reports nothing ready.
