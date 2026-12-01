---
id: ADR-0014
title: Extract specctl into a reusable package
status: accepted
owner: georgebabarus
created: 2026-12-01
updated: 2026-12-01
supersedes: []
approval:
  by: georgebabarus
  date: 2026-12-01
  digest: "sha256:bcf6bf772eb2793f39c170445c7d8cf11afd722f9540f2a8b17c2da5ae08e9ce"
---

# ADR-0014: Extract specctl into a reusable package

## Context

The maintainer wants the spec workflow available to other projects. The current CLI in
`tools/specctl/cli.py` depends on the other modules in `tools/specctl/`; it expects the
project-owned configuration, templates, spec directories and agent profiles described in
`docs/development/ai-workflow.md`. `Makefile` and CI currently run this local implementation.
Approved documents use the digest algorithm in `tools/specctl/seal.py`.

The reusable tool must not invalidate existing seals or depend on a sibling checkout in CI.
The maintainer chose a Python package, a safe initializer and an eventual PyPI dependency;
publishing and configuring a registry are human actions.

## Decision

1. **Distribution.** We will maintain the tool in a separate repository named `SpecRail`,
   as the Python distribution and module `specrail` with the executable `specctl`. Its
   dependencies, tests, wheel and source distribution will be self-contained. Its first
   version will preserve the existing spec format, seal algorithm, CLI operations and
   machine-readable contracts.
2. **Project ownership.** We will keep approvers, generated specs, templates and agent
   profiles in each consuming project. An explicit, non-overwriting initializer will install
   minimal starter configuration and templates. We will not require or distribute this
   repository's agent profiles, skills, Makefile or CI configuration.
3. **Integration.** We will retain flex-cli's `make specs-*` interface and
   `python -m tools.specctl` entry point using a thin compatibility shim. The package will be
   an exact-version, locked development dependency, not a flex-cli runtime dependency.
4. **Release boundary.** We will switch flex-cli and CI only after a human has made the
   selected version available on PyPI and confirmed that CI can install it. An agent will
   neither publish nor create a remote as part of this decision.
5. **Integrity.** We will verify existing sealed documents using the extracted implementation
   before removing the original. We will not alter existing sealed documents to make the
   migration pass.

## Consequences

- Other projects can install the package and initialize their own spec files without copying
  the implementation. They must provide agent profiles and integration for their workflow.
- flex-cli gains an external development dependency and a release coordination step. Until
  the selected package version is available, the existing implementation remains in place.
- The package name and PyPI availability must be checked by the human publisher. If unavailable
  or owned by someone else, a human must choose another name before integration.
- Package tests, installed-artifact checks, existing-seal comparisons and flex-cli's quality
  gates check compatibility. The compatibility shim covers the documented module entry point,
  not imports of the old internal modules.

## Alternatives considered

- **Keep a separate copy in every project.** No release dependency, but fixes and integrity
  behavior can drift across copies.
- **Use a sibling path dependency.** Convenient locally, but a clean CI checkout and other
  contributors cannot rely on that filesystem layout.
- **Package the entire flex-cli agent and CI workflow.** More turnkey, but it couples other
  projects to flex-cli-specific policy and automation instead of letting them own it.
