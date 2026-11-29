---
id: ADR-0004
title: Packaging and developer toolchain
status: accepted
owner: georgebabarus
created: 2026-11-28
updated: 2026-11-29
supersedes: []
approval:
  by: georgebabarus
  date: 2026-11-29
  digest: "sha256:3f1a4d4ba102495b07b146bcee4004f6d3a63cae1947227ab3d794f10742015c"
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
- **A stale Dockerfile** using Python 3.8/buster, with a runtime stage that bypasses tests, and
  [Jenkinsfiles](../../../.jenkins/) that require a private shared library.

Agents and humans need **one** setup command and **one** set of gates that behave the same
locally and in CI. The owner wants to retain Jenkins for future use, distribute self-contained
Docker images and publish packages to both PyPI and TestPyPI.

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
5. **CI.** GitHub Actions is the active CI and publishing provider, not a requirement embedded
   in the quality gates. Remove Azure Pipelines, tox, the conda workflow and duplicate workflows.
   Retain Jenkins build/release pipelines as optional future runners of the same Makefile
   commands, using standard Pipeline steps with no private shared library or GitVersion
   dependency. Test their failure behavior without a live controller. Jenkins prepares and
   archives artifacts; it does not publish or require PyPI credentials. Pin GitHub Actions to
   commit SHAs and let Dependabot update the `github-actions` and `uv` ecosystems.
6. **Versioning and publishing.**
   - The version is defined once, in `[project].version`, and read at runtime with
     `importlib.metadata`.
   - A release tag is `v` followed by a PEP 440 version that must match the project version.
   - Publish prereleases to TestPyPI only. For final releases, publish to TestPyPI, verify an
     installation, then publish the identical wheel and sdist to PyPI.
   - Both registries use Trusted Publishing (OIDC) with attestations and separate GitHub
     environments, `testpypi` and `pypi`. No API tokens or token-based Jenkins publishing.
   - TestPyPI smoke checks download only the project from TestPyPI; dependencies resolve from
     PyPI, without mixing indexes through `--extra-index-url`.
7. **Runtime containers.** Keep a uv-based multi-stage Docker build whose final stage depends
   on the quality gates. Package the built wheel, locked runtime dependencies, all runtime
   extras and required OS libraries, but not development/docs tools. Use matching supported
   Python/OS bases, pinned image digests, a non-root user and a writable home/workspace.
   - Support and test `linux/amd64` and `linux/arm64`. macOS/Windows need a Linux-container
     runtime; arbitrary project-specific executables and services are not bundled.
   - The bundled CLIs must run with networking disabled, without a source checkout, host
     Python or startup dependency installation.
   - Deliver versioned, Docker-loadable archives for each architecture and SHA-256 checksums
     as GitHub release assets. Container-registry publishing is outside PLAN-0002.
   - Keep Docker/Jenkins checks separate from `make check`, avoiding a Docker requirement for
     Python-only development and recursive container builds.

## Consequences

- Setup is `make setup` (that is, `uv sync`). CI gets faster and there are fewer tools to know.
  Agents and humans run identical gates.
- Migration effort: PLAN-0002. Contributors need `uv` installed, and Poetry users must switch.
- The Makefile stays the stable interface, so `AGENTS.md` commands change only once.
- Compliance: CI runs the Makefile targets, and reviewers reject new tooling files that bypass
  them.
- Jenkins remains available without operating a controller now or weakening OIDC publishing.
- Portable images are larger because runtime extras are included. Both architectures must pass;
  unsupported native dependencies are blockers, not reasons to silently trim the image.
- A human must configure both Trusted Publishers and environment protection before publishing.

## Alternatives considered

- **Keep Poetry and upgrade to 2.x**, which supports PEP 621. Viable. uv is preferred for its
  speed, built-in Python version management, simpler CI and current ecosystem momentum.
- **PDM or Hatch environments.** Capable, but less widely used than uv for application
  development today.
- **Keep black, isort and flake8.** Three tools where one would do, slower, and the locked
  flake8 can't parse Python 3.12 f-strings.
- **Build with the `uv_build` backend.** Attractive, but this project has several top-level
  packages under `src/`, which hatchling handles explicitly.
- **Delete Jenkins entirely.** Rejected because the owner wants it available for future use;
  thin, tested pipelines avoid maintaining a second toolchain.
- **Publish directly from Jenkins with PyPI API tokens.** Rejected because GitHub Actions
  supports the chosen OIDC/attestation flow without storing long-lived package credentials.
- **Ship only a wheel or a single-architecture image.** Does not meet the dependency-complete,
  portable Docker distribution requirement.
