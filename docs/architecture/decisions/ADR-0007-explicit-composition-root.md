---
id: ADR-0007
title: Explicit composition root instead of a DI container
status: accepted
owner: georgebabarus
created: 2026-11-28
updated: 2026-11-29
supersedes: []
approval:
  by: georgebabarus
  date: 2026-11-29
  digest: "sha256:9b26964b3e1bda6a27dabd36e4fac3ebe7c81a5ffeec6e4d3836ff50162e65d5"
---

# ADR-0007: Explicit composition root instead of a DI container

## Context

`flex_framework` wires objects with pinject, which hasn't been released since 2019-05-25 (R-19).
The object graph is stored in class attributes, `Input` is a process-wide singleton that rewrites
`sys.argv` (R-15), and loggers open files while the graph is built (R-16). The `params` dictionary
mixes DI wiring (`di.modules`, `binding_specs`) with runtime configuration and class paths given
as strings. The application has only a few dozen services. The DI indirection, annotated
bindings and string class paths make the code hard to follow for both humans and agents.

## Decision

1. **Remove pinject.** Each entry point has exactly one composition root, a plain function such
   as `flex_cli.ui.app.build_app(settings) -> App`. It constructs every object explicitly with
   constructors or factory functions.
2. **Constructor injection.** Classes receive their dependencies through typed `__init__`
   parameters. There is no service locator, no module-level singleton and no mutable
   class-level state. The entry point parses `sys.argv` once and passes the result down as data.
3. **Typed settings.**
   - Configuration is an immutable, typed `Settings` object built from defaults, layered
     configuration files ([ADR-0008](ADR-0008-xdg-filesystem-layout.md)), environment variables
     and command-line flags.
   - Extension points register through plugin entry points
     ([ADR-0005](ADR-0005-single-product-layered-architecture.md)), not through import-path
     strings in a parameter dictionary.
4. **No import-time side effects.** Log files, cache directories and similar resources are
   created lazily on first use.

## Consequences

- Wiring is readable top-down in one place, and tests build objects directly without a
  container. One unmaintained dependency is removed.
- Handler wiring and the bootstrap code must be rewritten, in a plan under Phase 4 of the
  roadmap, after the safety-net tests exist.
- Compliance: reviews reject new globals and singletons, and a test asserts that importing every
  module causes no filesystem writes.

## Alternatives considered

- **Keep pinject.** Unmaintained, depends on old idioms, and creates the global graph problems
  above.
- **A maintained container** (dependency-injector, lagom, punq). Viable, but unnecessary for an
  application of this size, and it keeps the indirection that makes the code hard to follow.
