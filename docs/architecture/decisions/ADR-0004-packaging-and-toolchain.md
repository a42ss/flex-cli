---
id: ADR-0004
title: Packaging and developer toolchain
status: accepted
owner: georgebabarus
created: 2026-11-28
updated: 2026-11-28
supersedes: []
approval:
  by: georgebabarus
  date: 2026-11-28
  digest: "sha256:53a1448602d6c99b3e8226f15bf70636eb9be7fd725c96a74b5895a58d806132"
---

# ADR-0004: Packaging and developer toolchain

## Context

The review (R-04, R-10, R-21, R-22, R-23) found tooling sprawl and drift:

- **Two builds.** `setup.py` produces a distribution named `lcli`, while the Poetry build
  publishes `flex-cli`.
- **Mixed Poetry versions.** 1.6.1 locally, 1.6 in CI, 1.2 in the publish job.
- **Stale or duplicated tooling.** Six exported requirements files, plus `tox.ini`, Azure
  Pipelines, a conda workflow, invoke tasks and a duplicate CI workflow.
- **Linters too old for Python 3.12 f-strings** (flake8 5.0.4), and CI lint that never fails.
- **Two virtualenvs** created by `make install`.
- **A release job** that ignores the tag version and publishes with a long-lived token.

Agents and humans need **one** setup command and **one** set of gates that behave the same
locally and in CI.

## Decision

1. **Project metadata.** A single PEP 621 `[project]` table in `pyproject.toml`, built with the
   `hatchling` backend. Remove `setup.py`, `setup.cfg`, `MANIFEST.in` and the exported
   `requirements*.txt` files.
2. **Environments and locking.** `uv` manages Python versions, the project virtualenv (`.venv/`)
   and the committed lock file `uv.lock`. Development tools go in PEP 735 dependency groups
   (`dev`, `docs`). Optional integrations are extras, for example `flex-cli[ansible]`.
3. **One task runner.** The Makefile has thin targets over `uv`: `setup`, `test`, `lint`,
   `format`, `typecheck`, `security`, `docs`, `build` and `specs-*`. CI calls the same targets.
4. **Quality tools.**
   - ruff for linting and formatting, replacing black, isort and flake8.
   - mypy, strict for new and changed modules and gradual elsewhere.
   - bandit without global skips. Exceptions are inline `# nosec <rule>` comments with a reason.
   - pytest with coverage and a `fail-under` threshold that only goes up.
   - pre-commit hooks that mirror the Makefile targets.
5. **CI.** GitHub Actions only: remove Azure Pipelines, tox, the conda workflow and the
   duplicate workflow (PLAN-0002 records the owner's decision on the Jenkinsfiles). Pin actions to
   commit SHAs and let Dependabot update them, for both the `github-actions` and `uv` ecosystems.
6. **Versioning and publishing.**
   - The version is defined once, in `[project].version`, and read at runtime with
     `importlib.metadata`.
   - A release is a tag `vX.Y.Z` that must match that version.
   - Publishing uses PyPI Trusted Publishing (OIDC) with attestations. No API tokens are stored.

## Consequences

- Setup is `make setup` (that is, `uv sync`). CI gets faster and there are fewer tools to know.
  Agents and humans run identical gates.
- Migration effort: PLAN-0002. Contributors need `uv` installed, and Poetry users must switch.
- The Makefile stays the stable interface, so `AGENTS.md` commands change only once.
- Compliance: CI runs the Makefile targets, and reviewers reject new tooling files that bypass
  them.

## Alternatives considered

- **Keep Poetry and upgrade to 2.x**, which supports PEP 621. Viable. uv is preferred for its
  speed, built-in Python version management, simpler CI and current ecosystem momentum.
- **PDM or Hatch environments.** Capable, but less widely used than uv for application
  development today.
- **Keep black, isort and flake8.** Three tools where one would do, slower, and the locked
  flake8 can't parse Python 3.12 f-strings.
- **Build with the `uv_build` backend.** Attractive, but this project has several top-level
  packages under `src/`, which hatchling handles explicitly.
