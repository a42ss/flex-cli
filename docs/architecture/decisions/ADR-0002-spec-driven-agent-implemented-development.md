---
id: ADR-0002
title: Spec-driven, agent-implemented development
status: proposed
owner: georgebabarus
created: 2026-11-28
updated: 2026-11-29
supersedes: []
---

# ADR-0002: Spec-driven, agent-implemented development

## Context

The maintainer wants to author and curate only plans and architecture documents, and have AI
agents implement the rest once those documents are validated. Without guardrails this goes wrong
in known ways:

- agents implement work nobody approved, or misread the intent;
- agents edit the spec to match their implementation;
- changes grow beyond their scope;
- agents claim checks passed without running them;
- humans lose track of what was decided and why.

The baseline review ([2026-11-28](../../reviews/2026-11-28-baseline-review.md)) also shows a
weak safety net (12% coverage, red lint gate), so verification has to be explicit.

## Decision

1. **Specs are the source of intent.** Plans live in `docs/plans/` (template
   `docs/templates/plan.md`) and ADRs in `docs/architecture/decisions/`
   ([ADR-0001](ADR-0001-record-architecture-decisions.md)). Each plan task has an id
   (`PLAN-NNNN-TNN`), explicit dependencies, an assigned agent profile and observable acceptance
   criteria.
2. **Approval gate.** Agents may only implement tasks of approved plans. Approving a plan
   requires its ADRs to be accepted, and seals the plan with a content digest. The tool
   `tools/specctl` (exposed as `make specs-*`) enforces this:
   - task statuses can only change in approved plans, in dependency order;
   - sealed content can't change without re-approval;
   - only listed approvers can approve.
3. **Agents run locally.** Implementation happens in agent sessions a human starts: GitHub Copilot
   in VS Code, Copilot CLI, or any agent that reads `AGENTS.md`. Agents follow `AGENTS.md`, the
   custom agents in `.github/agents/` (planner, implementer, reviewer) and the skills in
   `.github/skills/`. Nothing dispatches work to agents automatically from GitHub.
4. **Delivery.** One branch per plan (`plan/<plan-id>`), with one or more focused commits per
   task (`<TASK-ID>: <title>`). A human reviews and merges every pull request. There is no
   auto-merge.
5. **Quality gates.** `make test` must pass after each implementation commit. `make test`,
   `make lint` and `make specs-check` run locally and in CI, and all required gates must pass
   before marking a task done. Every task must meet the Definition of Done in `AGENTS.md`.
6. **Escalation instead of guessing.** When a spec is ambiguous, wrong or conflicts with the
   code, the agent sets the task to `blocked` with a reason and stops. A human amends the spec
   and re-approves it.
7. **Explicit exceptions.** A human may explicitly ask an agent for a change without a plan,
   such as an urgent fix. The pull request then says so.

## Consequences

- Human effort goes into intent and review. Every commit traces back to a task, a plan and the
  decisions behind it.
- The workflow doesn't depend on one agent product: it is Markdown plus a small CLI.
- Plans must be precise up front, and amending an approved plan needs re-approval.
- Local agents need a working development environment (`make install_all`).
- Compliance is checked by the `Specs` CI workflow, CODEOWNERS on specs and agent configuration,
  and the pull request template.

## Alternatives considered

- **Copilot cloud agent with automatic issue dispatch from approved plans.** More automation,
  but it needs a personal access token secret and a plan that includes the cloud agent. Rejected
  for now in favour of local agents; it can be added later by a new ADR without changing the
  spec format.
- **External spec frameworks** (for example GitHub Spec Kit). More moving parts and an external
  CLI, while our needs are small and repository-specific.
- **GitHub issues as the spec.** Weak structure, no seal, and harder for agents to parse and
  validate.
