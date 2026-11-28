# Architecture

- [overview.md](overview.md): the system as it is today, and the target architecture.
- [decisions/](decisions/): architecture decision records (ADRs), one decision per file.

## Working with ADRs

| Step | How |
| --- | --- |
| Draft | `make specs-new KIND=adr TITLE="..."`, or ask the `planner` agent (skill `draft-spec`) |
| Validate | `make specs-check` |
| Review | `review-spec` skill, then set `status: proposed` |
| Accept (approvers only) | `make specs-approve ID=ADR-NNNN BY=<github-handle>` |
| Change a decision | Write a new ADR with `supersedes: [ADR-NNNN]`, then mark the old one `superseded` with `superseded_by` |

Accepted ADRs are sealed and immutable. The full process is in
[../development/ai-workflow.md](../development/ai-workflow.md).
