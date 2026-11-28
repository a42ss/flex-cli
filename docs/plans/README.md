# Plans

Implementation plans for flex-cli. Agents implement only plans with status `approved`. The full
process is in [../development/ai-workflow.md](../development/ai-workflow.md), and the order of
plans is in the [roadmap](../roadmap.md).

Check the current status of every plan with `make specs-list`. Don't keep a status table in this
file: it would go stale.

## Lifecycle

| Status | Meaning | Who sets it |
| --- | --- | --- |
| `draft` | Being written. Readiness problems are warnings. | Author (human or `planner` agent) |
| `review` | The author considers it complete. Readiness problems are errors. | Author |
| `approved` | Validated and sealed. Agents may implement its tasks. | `make specs-approve` (approvers only) |
| `done` | All tasks are done. Reopening a task moves the plan back to `approved`. | `make specs-task` on the last task, or approval when all tasks are already done |
| `abandoned` | Dropped. Explain why in the Context section. | Owner |

Task statuses are `todo`, `in-progress`, `done` and `blocked` (blocked needs
`blocked_reason`). Change them only with
`make specs-task ID=<TASK-ID> STATUS=<status> [REASON="..."]`.

## Creating a plan

1. Run `make specs-new KIND=plan TITLE="..."`, or ask the `planner` agent (skill `draft-spec`).
2. Fill every section, and resolve every `TBD`.
3. Run `make specs-check`. A plan must have zero errors before you set `status: review`.
4. Optionally ask for an AI critique: skill `review-spec`.
5. Accept the ADRs it relies on, then run `make specs-approve ID=PLAN-NNNN BY=<handle>`.

## Changing an approved plan

Approved plans are sealed. To amend one:

1. Set `status: review` and delete the `approval:` block.
2. Edit the plan.
3. Run `make specs-check`.
4. Re-approve it. Task statuses that are already `done` stay `done`.
