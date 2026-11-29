# AI-driven development workflow

This project is developed by AI agents from **plans and architecture decisions curated and
approved by humans**. You write and validate the specs; agents implement them; you review and
merge. The rationale is in
[ADR-0002](../architecture/decisions/ADR-0002-spec-driven-agent-implemented-development.md).

## Roles

| Role | Who | Responsibilities |
| --- | --- | --- |
| Architect / approver | Humans listed in `docs/specs.config.yaml` | Decide (ADRs), curate plans, approve, review and merge pull requests |
| `planner` agent | `.github/agents/planner.agent.md` | Drafts plans and ADRs, critiques specs. Never writes code, never approves |
| `implementer` agent | `.github/agents/implementer.agent.md` | Implements the next ready task of an approved plan, with tests and focused commits |
| `reviewer` agent | `.github/agents/reviewer.agent.md` | Read-only review of a task's commits against its acceptance criteria and the ADRs |
| `specctl` and CI | `tools/specctl`, `.github/workflows/ci.yml` | Enforce spec structure, approval seals, dependency order and the quality gates |

## Lifecycle

```mermaid
flowchart LR
  idea([Idea, issue or finding]) --> draft[Draft plan or ADR<br/>you or the planner]
  draft --> review[status: review / proposed<br/>review-spec critique]
  review -->|make specs-approve| approved[(Approved and sealed)]
  approved -->|make specs-next| impl[implementer:<br/>one task at a time<br/>on plan/plan-id]
  impl --> rev[reviewer agent and you]
  rev -->|changes needed| impl
  rev -->|push and pull request| ci[CI: Checks and Tests]
  ci --> merge([You merge])
  impl -->|spec unclear| blocked[Task blocked with reason]
  blocked -->|amend and re-approve| approved
```

## Quick start

1. **Set up the environment** once per machine. The code needs Python 3.11 or newer; the macOS
   system Python is 3.9.

   ```bash
   make setup
   make specs-check
   ```

2. **Curate.** Read the [baseline review](../reviews/2026-11-28-baseline-review.md), the
   [architecture overview](../architecture/overview.md), the ADRs and
   [PLAN-0001](../plans/PLAN-0001-stabilize-the-baseline.md). Edit anything you disagree with:
   they're proposals until you approve them. Ask the `planner` agent or the `review-spec` skill
   for help.
3. **Approve.** Accept the ADRs first, then approve the plan:

   ```bash
   make specs-approve ID=ADR-0001 BY=georgebabarus
   make specs-approve ID=ADR-0002 BY=georgebabarus
   make specs-approve ID=ADR-0003 BY=georgebabarus
   make specs-approve ID=PLAN-0001 BY=georgebabarus
   git add docs && git commit -m "Accept ADR-0001..0003 and approve PLAN-0001"
   ```

4. **Implement.** Open the Chat view in VS Code, select the `implementer` agent and ask:
   *"Implement the next task"*, or run the skill `/implement-next-task` (add `all` to continue
   through the plan). In any other agent that reads `AGENTS.md` (Copilot CLI, Codex, Claude Code),
   ask: *"Implement the next ready task, following AGENTS.md"*.
5. **Review.** Select the `reviewer` agent and ask: *"Review the commits on this branch"*. Read
   the diff yourself, then push the `plan/plan-0001` branch, open a pull request (the template
   asks for traceability and evidence) and merge when CI is green.

## Workflow validation

Use the official [actionlint 1.7.12 release](https://github.com/rhysd/actionlint/releases/tag/v1.7.12)
to validate GitHub Actions workflows. It is a Go binary, not a Python package runnable through
uv. On macOS, install it with Homebrew:

```bash
brew install actionlint
```

For other platforms, download the prebuilt binary from the official release. Verify its
published checksum or GitHub artifact attestation, put it on `PATH`, and confirm
`actionlint -version` reports `1.7.12`. Do not ignore deprecated-action findings or disable
validator checks.

## Spec format

Use the templates in [docs/templates/](../templates/). Scaffold new specs with
`make specs-new KIND=plan|adr TITLE="..."`.

### Plans: `docs/plans/PLAN-NNNN-<slug>.md`

**Front matter**

| Key | Meaning |
| --- | --- |
| `id`, `title` | The H1 must be `# <id>: <title>` |
| `status` | `draft`, `review`, `approved`, `done` or `abandoned` |
| `owner` | GitHub handle |
| `created`, `updated` | ISO dates |
| `adrs` | ADRs the plan relies on. They must be accepted before the plan can be approved |
| `depends_on` | Plans that must be done before this plan's tasks become ready |
| `approval` | Written by `specctl approve`: `by`, `date`, `digest`. Never edit it by hand |

**Sections:** Context, Goals, Non-goals, Approach, Tasks, Validation, Risks.

**Tasks** use this shape:

````markdown
### PLAN-0001-T03: Imperative title

```yaml
status: todo          # todo | in-progress | done | blocked
depends_on: [PLAN-0001-T02]
agent: implementer    # a file in .github/agents/<agent>.agent.md
```

What to change and where, with hints.

**Acceptance criteria**

- [ ] An observable outcome: a command and its expected result.
````

### ADRs: `docs/architecture/decisions/ADR-NNNN-<slug>.md`

**Front matter:** `id`, `title`, `status` (`draft`, `proposed`, `accepted`, `rejected`,
`deprecated` or `superseded`), `owner`, `created`, `updated`, `supersedes`, and `superseded_by`
when superseded.

**Sections:** Context, Decision, Consequences, and Alternatives considered (recommended).

### Writing specs agents implement well

- Keep each task focused on one responsibility, roughly under 400 changed lines. Name the files
  and functions to touch.
- Use one or more focused commits per task. `make test` must pass after each implementation
  commit; all required gates must pass before marking the task done.
- Acceptance criteria are checks, not wishes: "`make test` passes and
  `python -m flex_cli --version` prints `flex-cli 0.4.0`".
- Put decisions in ADRs and reference them. Don't leave design choices to the implementer.
- State non-goals explicitly. That is what prevents scope creep.
- Mark open questions with `TBD`. `specctl` refuses to approve a plan while any remain.

## Validation and the approval seal

`make specs-check` (and the `Specs` CI workflow on every pull request) validates:

- **Structure:** front matter, ids and file names, required sections, the H1, task headings and
  metadata, acceptance criteria.
- **References:** ADRs, plans, task dependencies and agent profiles all exist; there are no
  dependency cycles.
- **Readiness:** no `TBD`, `TODO:`, `FIXME`, `???` or `{{...}}` placeholders. In drafts these are
  only warnings.
- **Approval rules:** approving a plan requires every ADR it lists to be accepted and every plan
  it depends on to be approved or done. If an ADR is later deprecated or superseded, the plans
  that rely on it are put on hold (validation warns, `make specs-next` skips them) until a human
  amends them.
- **Seals:** approving stores a SHA-256 digest of the document's content. The mutable fields are
  excluded from the digest: `status`, `updated`, `approval`, `superseded_by`, and each task's
  `status` and `blocked_reason`. Front matter and task metadata are compared as parsed YAML; the
  rest of the text is compared exactly, whitespace included. Any other edit afterwards fails
  validation, until a human re-approves. Editors that strip trailing whitespace on save can
  therefore break a seal: if that happens, revert the whitespace change.
- **Consistency:** duplicate YAML keys are errors, and a task can only be `in-progress` or
  `done` while all of its dependencies are done.

Agents can still move tasks through `todo` → `in-progress` → `done` (or `blocked`) with
`make specs-task`, which refuses to:

- touch plans that aren't approved (reopening a task of a `done` plan is the only exception: it
  moves the plan back to `approved`);
- start a task before its dependencies are done;
- reopen a task once work that depends on it has started;
- leave a document invalid (it verifies every edit and rolls it back on any problem).

The make targets pass their arguments to specctl literally: `$`, backticks and quotes in a
`REASON` or `TITLE` are never interpreted by make or the shell.

## Command reference

| Command | Purpose |
| --- | --- |
| `make specs-check` | Validate every plan and ADR. Fails on errors |
| `make specs-list` | Status and progress of every plan and ADR |
| `make specs-next [PLAN=PLAN-NNNN]` | Brief of the next ready task, or `No ready task.` with the reasons (then make reports `Error 3`) |
| `make specs-show ID=<id>` | Task brief, plan summary or ADR |
| `make specs-task ID=<TASK-ID> STATUS=<status> [REASON="..."]` | Move a task (approved plans only) |
| `make specs-new KIND=plan\|adr TITLE="..."` | Scaffold a draft from the templates |
| `make specs-approve ID=<id> BY=<handle>` | **Humans only.** Approve a plan or accept an ADR, and seal it |

The same commands are available as `python -m tools.specctl <command>` (it needs PyYAML). Its
exit codes are 0 for success, 1 for errors and 3 when no task is ready. Through make, any
failure shows up as make's own exit code 2.

## Changing your mind

| Situation | What to do |
| --- | --- |
| An approved plan needs changes | Set `status: review`, delete the `approval:` block, edit, `make specs-check`, re-approve. Tasks that are done stay done, and a plan whose tasks are all done becomes `done` again |
| A reviewer finds problems in a finished task | The implementer fixes them in a follow-up commit `<TASK-ID>: address review feedback`. Only a task that must be redone is reopened (`STATUS=in-progress`); that also reopens a `done` plan |
| A task is `blocked` | Read its `blocked_reason` (`make specs-show ID=...`). Amend and re-approve the plan, then `make specs-task ID=... STATUS=todo` |
| An accepted decision is wrong | Write a new ADR with `supersedes: [ADR-NNNN]`; set the old one to `superseded` with `superseded_by`. Then amend the plans that relied on it |
| A quality-gate policy needs to change | First verify the measurement uses the canonical test command and includes subprocess coverage. A human must update any conflicting agent rule, draft a successor ADR for the accepted policy, and amend and reapprove affected plans. Until then, agents keep the existing gate; they must not lower a threshold just to make a check pass |
| A plan is no longer wanted | Set `status: abandoned` and explain why in its Context section |

## Guardrails and what enforces them

| Rule | Enforced by |
| --- | --- |
| Only approved plans are implemented | `specctl` (`next`, `task`), `AGENTS.md`, the implementer agent |
| Approved specs don't change silently | Approval digest, `Specs` CI workflow, CODEOWNERS |
| Only humans approve | `docs/specs.config.yaml` approvers, `AGENTS.md`, review of the `approval:` diff |
| Work happens in dependency order | `specctl` |
| Quality gates pass | Definition of Done in `AGENTS.md`, CI, the pull request template, the reviewer agent |
| Humans merge | Recommended GitHub settings, below |

The approval seal is an **integrity check, not a cryptographic signature**. It reliably catches
accidental or unnoticed edits to approved specs. But anyone with write access could recompute a
digest and write an `approval:` block, so treat any change to an `approval:` block in a pull
request as an approval event and verify who made it. CODEOWNERS review covers this. Possible
hardening for later: a CI check that only accepts `approval:` changes in commits authored by a
listed approver.

## Recommended GitHub settings (one-time, repository admin)

- Protect `main`: require a pull request, require the status checks `Build` and `Specs` (and
  `CodeQL`), require review from code owners, and disallow force pushes.
- Re-enable the CodeQL workflow. GitHub disabled it for inactivity.
- Optional: enable Copilot code review on pull requests as an extra reviewer.

## Troubleshooting

| Symptom | Fix |
| --- | --- |
| `content changed after approval` | Revert the unintended edit, or amend and re-approve the spec |
| `No ready task` | Read the reasons it prints: no approved plans, a blocked task, a prerequisite plan not done, a deprecated or superseded ADR, or validation errors |
| `unknown agent '<name>'` | Create `.github/agents/<name>.agent.md`, or fix the task's `agent:` |
| A Make target reports `uv: command not found` | Install uv using the instructions in the [README](../../README.md) |
| `ModuleNotFoundError: yaml` from specctl | Install uv; the spec targets provide PyYAML through uv |

## Extending the workflow

- **More approvers:** add GitHub handles to `docs/specs.config.yaml` and `.github/CODEOWNERS`.
- **Specialized agents** (for example a documentation writer): add
  `.github/agents/<name>.agent.md` and use `agent: <name>` in tasks.
- **Cloud agents** (Copilot cloud agent with automatic task dispatch): possible later, through a
  new ADR. The spec format doesn't need to change.
