---
name: draft-spec
description: Draft a new plan or ADR under docs/ from an idea, issue or review finding, using the repository templates and the specctl validator. Use when asked to plan, design, specify or propose work or an architecture decision.
argument-hint: "plan|adr <title or idea>"
---

# Draft a plan or ADR

Drafts are proposals for the human architect. You never approve them.

1. **Understand the context.** Read `docs/roadmap.md`, `docs/architecture/overview.md`, the
   existing specs (`make specs-list`), the latest review in `docs/reviews/`, and the code
   involved. Verify every claim about current behavior in the code and cite file paths.
2. **Pick the document type.** A decision about architecture, policy or tooling is an ADR.
   Implementable work is a plan. A plan that depends on an undecided question needs an ADR
   first: draft it as a separate document.
3. **Scaffold** with `make specs-new KIND=plan TITLE="..."` or `make specs-new KIND=adr TITLE="..."`.
   Never choose ids by hand.
4. **Fill every section** and replace every `TBD`:
   - Plan: Context (why now, with evidence), Goals (measurable), Non-goals, Approach (design,
     constraints, ADRs listed in `adrs:`), Tasks, Validation, Risks.
   - Task: one responsibility (roughly under 400 changed lines), one or more focused commits,
     an imperative title, explicit `depends_on`, the files or modules to change, implementation
     hints, and observable acceptance criteria (a command and its expected result, or a test
     that must exist). Include regression tests for bugs.
   - ADR: one decision written as enforceable rules, its consequences, and the alternatives with
     the reasons they were rejected.
5. **Validate** with `make specs-check` until it reports zero errors.
6. **Set the status.** Leave it `draft`. If the user says the spec is ready for a decision, set
   `review` (plan) or `proposed` (ADR). Never go further.
7. **Report** the file paths, a summary, the open questions only the human can answer, and the
   order in which to approve (ADRs before the plans that rely on them).
