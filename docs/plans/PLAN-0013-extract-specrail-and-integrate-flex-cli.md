---
id: PLAN-0013
title: Extract SpecRail and integrate flex-cli
status: approved
owner: georgebabarus
created: 2026-12-01
updated: 2026-12-01
adrs: [ADR-0001, ADR-0004, ADR-0014]
depends_on: []
approval:
  by: georgebabarus
  date: 2026-12-01
  digest: "sha256:d61efaaed7128a9b423b5c082e5adcc1dc3129189c78d8b0be6d7464063d9d12"
---

# PLAN-0013: Extract SpecRail and integrate flex-cli

## Context

The maintainer wants to reuse the existing spec workflow in other projects.
`tools/specctl/cli.py` is only the entry point; `tools/specctl/` contains the parser,
validation, editing, seal and workflow implementation and tests. The local Make targets and
CI depend on it. Its project layout and agent discovery are defined in
`tools/specctl/model.py` and `tools/specctl/parser.py`; templates are in `docs/templates/`.
The seal algorithm in `tools/specctl/seal.py` protects existing approved specs.

## Goals

- An installable standalone package provides `specctl` and `python -m specrail` without
  importing flex-cli or relying on a flex-cli checkout.
- A new project can initialize its own spec configuration and templates without overwriting
  existing files.
- The package validates existing seals and preserves CLI exit codes, JSON shapes, task
  transitions and argument handling.
- After a human makes an exact version available on PyPI, flex-cli uses that locked
  development dependency while retaining its Make targets and module invocation.

## Non-goals

- Publishing a package, creating or pushing a remote, and changing GitHub settings.
- Exporting flex-cli's agent profiles, skills, Makefile, CI or approver policy to other projects.
- Changing the existing spec format, approval rules, seal algorithm or sealed documents.
- Maintaining compatibility for Python imports of internal `tools.specctl` modules.

## Approach

Follow ADR-0001, ADR-0004 and ADR-0014. Work in flex-cli on `plan/plan-0013` after the human
accepts ADR-0014 and approves this plan. The new local repository is
`~/personal-projects/SpecRail`. Do not replace the local implementation until a human provides
an available PyPI version of `specrail` and confirms that clean CI environments can install it.
If the distribution name is unavailable, stop for a human naming decision.

Tasks that modify the new repository use its `plan/plan-0013` branch and focused commits titled
with the task ID. Record the new repository commit hash in the corresponding flex-cli task
completion commit; the two repositories cannot share a single atomic commit. Run the required
checks in both repositories before completing each task. Preserve unrelated work and never
modify or reapprove existing sealed specs.

## Tasks

### PLAN-0013-T01: Extract the standalone package

```yaml
status: todo
depends_on: []
agent: implementer
```

Create the local git repository and port all modules in `tools/specctl/` to the `specrail`
package, including their tests, except the flex-cli Make-target regression, which stays with
flex-cli. Supply PEP 621 metadata, a wheel and sdist build, `PyYAML`, Python 3.11 or newer,
the `specctl` console script and `python -m specrail`. Include the existing MIT license and
attribution. Relocate test fixtures and generic copies of the templates so the test suite
does not depend on the flex-cli tree. Preserve command options, error and exit codes, JSON,
strict YAML parsing, status transitions, rollback and seal computation.

The source move exceeds the usual task-size guideline because it is a behavior-preserving
transfer of an existing cohesive tool. Keep changes to the transferred logic minimal and
use focused commits as needed; test after each implementation commit.

**Acceptance criteria**

- [ ] In `SpecRail`, `uv run pytest -q` passes the ported parser, validation, seal and
  workflow tests without a flex-cli checkout on `PYTHONPATH`.
- [ ] `uv build` produces a wheel and source distribution; installing each in a clean
  temporary environment permits `specctl --version` and `python -m specrail --version`.
- [ ] Tests verify the existing 0, 1 and 3 exit codes, `next --json` fields and seal behavior.
- [ ] In flex-cli, `make test`, `make lint` and `make specs-check` pass with no new failures.

### PLAN-0013-T02: Initialize independent projects

```yaml
status: todo
depends_on: [PLAN-0013-T01]
agent: implementer
```

In `SpecRail`, add `specctl init --approver HANDLE`, with the existing global `--root PATH`
before the command as an optional destination; without it, use the current directory before
trying existing-config discovery. Require a nonempty explicit approver. Package generic plan
and ADR templates, and create `docs/specs.config.yaml`, `docs/plans/`,
`docs/architecture/decisions/` and `docs/templates/`. Preflight all target files and
conflicting paths: reuse existing directories, but fail with an actionable error before any
write if a target file exists or a path conflicts. Do not copy agent profiles or automation.

Document installation, initialization, layout, direct CLI usage, exit codes, the human-only
approval boundary and the need for a project-owned agent profile before validating a generated
plan. Generic templates and help must not assume a Makefile.

**Acceptance criteria**

- [ ] In `SpecRail`, `uv run pytest -q` includes passing isolated tests for default and
  explicit roots, empty approvers, conflicts and refusal to overwrite without partial writes.
- [ ] An installed wheel can initialize a temporary unrelated project, generate a draft plan
  and ADR, and validate them after the test creates an `implementer` agent profile.
- [ ] `uv build` includes the initializer's templates in both the wheel and sdist; tests
  exercise each installed artifact outside the source checkout.
- [ ] In flex-cli, `make test`, `make lint` and `make specs-check` pass with no new failures.

### PLAN-0013-T03: Verify compatibility with existing specs

```yaml
status: todo
depends_on: [PLAN-0013-T02]
agent: implementer
```

Add focused compatibility tests and any test fixtures needed in `SpecRail`. Compare the
extracted tool with the original on copies of flex-cli's current plans and ADRs; use isolated
fixtures for mutations. Check digest equality and validation, CLI exit codes, `next --json`,
status changes and failure rollback. Check discovery from a nested directory and an explicit
root. Do not invoke approval against real documents or modify them.

**Acceptance criteria**

- [ ] In `SpecRail`, `uv run pytest -q` passes the compatibility tests and reports no seal
  mismatches against copies of flex-cli's sealed documents.
- [ ] Tests exercise both installed artifacts outside the source trees and compare validation
  errors and machine-readable outputs with the original implementation.
- [ ] In flex-cli, `make test`, `make lint` and `make specs-check` pass with no new failures.

### PLAN-0013-T04: Integrate the published package

```yaml
status: todo
depends_on: [PLAN-0013-T03]
agent: implementer
```

Before changing flex-cli, require a human-supplied exact PyPI version of `specrail` that is
available to clean CI environments. If unavailable, block this task with the missing release
as its reason and stop; keep the local implementation and CI working.

Add the exact version as a development-only dependency in `pyproject.toml` and update
`uv.lock`. Change `Makefile` to invoke the installed tool using the locked project environment.
Replace the local implementation with a thin `tools.specctl` module-entry shim forwarding to
`specrail`, preserving `python -m tools.specctl`, Make target behavior and literal argument
handling. Retain the Make argument regression as a flex-cli integration test. Update current
unsealed documentation, test and lint configuration, and CODEOWNERS where needed. Do not
change sealed documents or `docs/specs.config.yaml`.

**Acceptance criteria**

- [ ] In a clean environment, `uv sync --locked --all-groups` installs the exact published
  development dependency and `uv run --locked specctl --version` succeeds.
- [ ] `make specs-check`, `make specs-list`, `make specs-next`, `make specs-show` and
  `python -m tools.specctl --version` preserve their documented behavior; tests exercise
  mutation targets only against temporary projects.
- [ ] The flex-cli integration test proves Make passes quotes, dollar signs and backticks
  literally. The package validates copies of existing sealed documents without digest changes.
- [ ] `make test`, `make lint` and `make specs-check` pass; CI's existing checks use the same
  locked package and do not require a sibling checkout.

## Validation

Run every task's acceptance commands, package tests and clean wheel/sdist checks, followed by
flex-cli's `make test`, `make lint` and `make specs-check`. Compare seal digests and CLI
contracts against the original before removing it. Record the commands, results and both
repositories' commit hashes in the task reports.

## Risks

- **Seal or CLI drift:** compare copied real sealed specs and machine outputs before migration.
- **Missing package data:** test both installed artifact types outside the source tree.
- **Unavailable or unowned PyPI name:** require human confirmation and stop rather than guessing.
- **CI loses access to the tool:** retain the local implementation until the exact published
  version is available in clean CI; pin and lock it during integration.
- **Initializer damages a project:** preflight all paths and test that conflicts leave targets
  unchanged.
