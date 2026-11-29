---
id: ADR-0003
title: Supported Python versions
status: accepted
owner: georgebabarus
created: 2026-11-28
updated: 2026-11-29
supersedes: []
approval:
  by: georgebabarus
  date: 2026-11-29
  digest: "sha256:efccc56342a2e6489b90135a858a9a0af3790944b93d9f8cc1bfb172dee6cfc6"
---

# ADR-0003: Supported Python versions

## Context

`pyproject.toml` declares `python = "^3.8"`, but the code needs Python 3.10 or newer: PEP 604
unions are evaluated at runtime, and `glob(root_dir=)` is used. CI tests 3.8–3.10 without
importing the affected modules, so it stays green while `flex-cli` fails on 3.8 and 3.9 (review
finding R-02).

As of 2026-11-28 (endoflife.date):

| Version | Status |
| --- | --- |
| 3.8, 3.9, 3.10 | End of life (3.10 on 2026-10-01) |
| 3.11 | Oldest supported release, end of life 2027-10-31 |
| 3.15 | Newest release, 2026-10-09 |

## Decision

1. We support every CPython release that has not reached end of life, starting at **3.11**. The
   package metadata declares `>=3.11,<4`.
2. CI runs the full test suite on every supported minor version (3.11, 3.12, 3.13, 3.14 and 3.15
   today) on Linux, and on the newest version on macOS.
3. A version that reaches end of life is dropped in the next minor release, through a plan. A
   new CPython release is added to CI within three months of its final release.
4. Code may use any language or standard-library feature available in the minimum version, such
   as `tomllib`, PEP 604 unions, `match` and `ExceptionGroup`.

## Consequences

- The declared support matches what is tested, and modern syntax and `tomllib` become available.
- Users on Python 3.10 or older must stay on flex-cli 0.3.x.
- Rollout:
  - PLAN-0001 declares `>=3.11` and tests 3.11 and 3.12. The existing lock file and Poetry 1.6
    toolchain are known to work there.
  - PLAN-0002 extends CI to 3.13–3.15 after the toolchain and dependencies are refreshed
    ([ADR-0004](ADR-0004-packaging-and-toolchain.md)).
- Compliance: the CI matrix and `requires-python` must stay in sync, which reviewers check.

## Alternatives considered

- **Keep a 3.10 floor.** It reached end of life on 2026-10-01, so this would add test cost for no
  supported users.
- **Raise the floor to 3.12.** Drops supported 3.11 users without a technical need.
- **Keep declaring 3.8+.** Factually wrong today: imports fail on 3.8 and 3.9.
