---
applyTo: "docs/plans/**,docs/architecture/**,docs/templates/**,docs/specs.config.yaml,docs/roadmap.md"
---

# Specs: plans, ADRs and templates

Process and rationale: `docs/development/ai-workflow.md`. Run `make specs-check` after every
edit and leave zero errors.

## Sealed documents are read-only

- Plans with status `approved` or `done`, and ADRs with status `accepted`, `deprecated` or
  `superseded`, are sealed by an approval digest.
- The only allowed change to a sealed plan is a task status transition with
  `make specs-task ID=<TASK-ID> STATUS=<status> [REASON="..."]`.
- Never edit `approval:` blocks, never run `make specs-approve`, and never modify
  `docs/specs.config.yaml`. These are reserved for humans.
- Never set a status by hand, except moving an unsealed document between `draft` and `review`
  (plans) or `draft` and `proposed` (ADRs) when the user asks. Task statuses change only through
  `make specs-task`.
- To change an approved plan, a human moves it back to `review` (deleting its `approval:`
  block), amends it and re-approves it. To change an accepted ADR, write a new ADR whose
  `supersedes:` lists the old one.

## Writing a plan

- Create it with `make specs-new KIND=plan TITLE="..."` (never pick ids by hand), then replace
  every `TBD`.
- Write for an implementer whose only context is the plan, its ADRs and the code. Cite file
  paths for claims about the current system.
- Required sections: Context, Goals, Non-goals, Approach, Tasks, Validation, Risks.
- List the ADRs the plan relies on in `adrs:` (they must be accepted before the plan can be
  approved) and prerequisite plans in `depends_on:`.
- Tasks use the heading `### PLAN-NNNN-TNN: <imperative title>`, followed immediately by a
  ```` ```yaml ```` block with `status: todo`, `depends_on: [...]` and `agent: implementer`.
- Keep each task focused on one responsibility (roughly under 400 changed lines), with one or
  more focused commits. Name the files or modules to change and leave no design decisions open.
- Every task ends with a `**Acceptance criteria**` list. Each item must be observable: a command
  and its expected result, or a test that must exist and pass.
- Before setting `status: review`, remove all placeholders (`TBD`, `TODO:`, `FIXME`, `???`,
  `{{...}}`).

## Writing an ADR

- Create it with `make specs-new KIND=adr TITLE="..."`.
- One decision per ADR, phrased as enforceable rules ("We will ...").
- Required sections: Context, Decision, Consequences. Also list alternatives and why they were
  rejected.
- Set `status: proposed` when it's ready for a decision.
