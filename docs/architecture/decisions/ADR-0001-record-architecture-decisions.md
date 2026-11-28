---
id: ADR-0001
title: Record architecture decisions as sealed ADRs
status: accepted
owner: georgebabarus
created: 2026-11-28
updated: 2026-11-28
supersedes: []
approval:
  by: georgebabarus
  date: 2026-11-28
  digest: "sha256:847f2038a36aa0307ad8f3cd228f7320066f7ec7107649981e329945749d09d5"
---

# ADR-0001: Record architecture decisions as sealed ADRs

## Context

Architecture knowledge exists only in the code and in a partial Sphinx page
(`docs/source/architecture/`). AI agents implement this project from plans
([ADR-0002](ADR-0002-spec-driven-agent-implemented-development.md)), so they need durable,
unambiguous rules they can cite. Humans need to see why a decision was made. Neither group should
be able to change a decision silently.

## Decision

We will record every significant architecture, technology or policy decision as an ADR in
`docs/architecture/decisions/ADR-NNNN-<slug>.md`:

1. **Format.** Use `docs/templates/adr.md`: front matter (`id`, `title`, `status`, `owner`,
   `created`, `updated`, `supersedes`) and the sections Context, Decision, Consequences and
   Alternatives considered. Create new ADRs with `make specs-new KIND=adr TITLE="..."`.
2. **Lifecycle.** `draft` → `proposed` → `accepted` or `rejected`. An accepted ADR can later
   become `deprecated` or `superseded`.
3. **Acceptance is a human act.** An approver listed in `docs/specs.config.yaml` runs
   `make specs-approve ID=ADR-NNNN BY=<handle>`. This seals the content with a digest.
4. **Accepted ADRs are immutable.** To change a decision, write a new ADR that lists the old one in
   `supersedes:`. The old ADR then gets `status: superseded` and `superseded_by: ADR-NNNN`.
5. **Decisions are rules.** The Decision section is written as rules that implementers can
   follow and reviewers can check. Plans list the ADRs they rely on in `adrs:`, and a plan can
   only be approved once those ADRs are accepted.
6. **Enforcement.** `make specs-check`, run locally and by the `Specs` CI workflow, checks the
   structure, references and seals.

## Consequences

- Agents and reviewers share a stable, citable source of truth, and the decision history is kept.
- Each decision costs a small amount of writing. Even a typo fix in an accepted ADR needs
  re-approval.
- `docs/architecture/overview.md` links every ADR and is updated when one is accepted.

## Alternatives considered

- **A wiki or external documentation tool.** Not versioned with the code, and invisible to
  agents working in the repository.
- **Free-form Markdown without lifecycle or seal.** Decisions drift, and an agent can rewrite a
  decision to match its implementation without anyone noticing.
- **Plain MADR.** Compatible in spirit. We use a reduced MADR-style template plus
  machine-checked front matter so tooling can enforce the lifecycle.
