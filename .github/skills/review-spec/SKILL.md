---
name: review-spec
description: Critically review a plan or ADR before a human approves it. Checks completeness, ambiguity, task sizing, dependency order, testable acceptance criteria, and consistency with the code and accepted ADRs. Use when asked to review, validate or check a spec.
argument-hint: "<PLAN-NNNN | ADR-NNNN>"
---

# Review a spec before approval

Goal: an implementer agent whose only context is the spec and the code could implement every
task correctly, and the human can approve the spec with confidence.

1. Run `make specs-check` and `make specs-show ID=<id>`. Read the file, the ADRs it references,
   the plans it depends on, and the code it touches.
2. Check, citing line numbers:
   - The problem and goals are clear and measurable, and the non-goals bound the scope.
   - Claims about the current code are true. Verify them in the code.
   - Each task has one responsibility, fits in one focused commit, lists complete `depends_on`,
     names the files or modules to change, and leaves no design decision to the implementer.
   - Acceptance criteria are observable and verifiable by a command, cover error paths and
     regressions, and require tests.
   - The spec is consistent with accepted ADRs, and every ADR it needs exists and is accepted
     (or is approved first).
   - Risks cover rollback, security and backwards compatibility.
   - ADRs only: one decision, enforceable rules, consequences, and real alternatives.
3. Output:
   - A verdict: ready to approve, or needs changes.
   - Blocking findings, then suggestions, each with a line reference and a proposed rewrite.
   - Open questions for the human.
4. Edit the spec only if the user asks, and never if it is sealed. Re-run `make specs-check`
   after any edit.
