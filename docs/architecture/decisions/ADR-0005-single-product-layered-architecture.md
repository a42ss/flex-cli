---
id: ADR-0005
title: Single product with a layered architecture and plugin boundary
status: accepted
owner: georgebabarus
created: 2026-11-28
updated: 2026-11-29
supersedes: []
approval:
  by: georgebabarus
  date: 2026-11-29
  digest: "sha256:9c5117cef019f376eddeddcf4a1853fc57e64c8f34a1747163ce64328a42d404"
---

# ADR-0005: Single product with a layered architecture and plugin boundary

## Context

The repository ships two partially merged applications:

- the legacy `lcli` (Fire mode, interactive mode, YAML command DSL);
- the newer `flex_cli` and `flex_framework` (DI, handler router, shell emulation).

They depend on each other in both directions (R-14). The optional Ansible integration is imported
by the core, which crashes the default install (R-01, R-25). Dead and shadowed modules (R-13) and
misspelled module names (R-18) make the structure hard to navigate for humans and agents. There
are three console scripts (`flex-cli`, `lcli`, `fcli`) and three top-level packages besides the
integration.

## Decision

1. **One product.** flex-cli is one distribution with one import package, `flex_cli`
   (`src/flex_cli/`). `flex-cli` is the primary command. `lcli` and `fcli` stay as console-script
   aliases of the same entry point.
2. **Layers.** The code inside `flex_cli` is organized in five layers:

   | Layer | Responsibility |
   | --- | --- |
   | `flex_cli.core` | Settings and configuration loading/merging/validation, paths, errors and exit codes, logging, process execution ([ADR-0006](ADR-0006-safe-process-execution.md)). No UI libraries. |
   | `flex_cli.commands` | Command DSL model and JSON schema, loading, builders and runners |
   | `flex_cli.shell` | Environment emulation: env files, bash session, container and alias proxies |
   | `flex_cli.plugins` | The plugin API: a `Plugin` protocol, and registration of command builders and handlers |
   | `flex_cli.ui` | Entry points and user interaction: argument parsing, Fire mode, interactive mode, prompts, output |

3. **Dependency direction.**

   | Layer | May import |
   | --- | --- |
   | `ui` | `commands`, `shell`, `plugins`, `core` |
   | `commands` | `plugins`, `core` |
   | `shell` | `core` |
   | `plugins` | `core` |
   | `core` | Nothing inside `flex_cli` |

   Cycles are forbidden. CI enforces this with import-linter contracts.
4. **Plugin boundary.**
   - Optional integrations (Ansible today) are plugins discovered through the `flex_cli.plugins`
     entry-point group and installed as extras (`flex-cli[ansible]`).
   - Core and built-in commands never import an optional dependency at module import time.
   - A missing plugin dependency produces a clear message for that plugin's commands only.
5. **Incremental migration.** Behind characterization tests (PLAN-0003), modules move one area at
   a time. Misspelled names are fixed in the same move. The old import paths `lcli.*` and
   `flex_framework.*` keep working through re-export shims for one minor release, then are
   removed.

## Consequences

- Clear boundaries make each area testable on its own and give third parties an extension point.
- The import-time crash class (R-01) disappears structurally.
- This is a large refactor. It must be split into small plans, each preceded by tests, and the
  compatibility shims add temporary clutter.
- Compliance: import-linter contracts in CI and review against this ADR.

## Alternatives considered

- **Keep `lcli` and `flex-cli` as separate products.** Doubles maintenance, documentation and
  release work for one user base.
- **Publish `flex_framework` as a separate library.** It has no external consumers, so this is
  premature. It can be extracted later if the plugin API attracts them.
- **A big-bang rewrite.** Too risky without a test safety net, and hard to review.
