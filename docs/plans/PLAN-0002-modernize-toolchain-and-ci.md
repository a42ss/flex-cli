---
id: PLAN-0002
title: Modernize the toolchain and CI/CD
status: draft
owner: georgebabarus
created: 2026-11-28
updated: 2026-11-28
adrs: [ADR-0003, ADR-0004]
depends_on: [PLAN-0001]
---

# PLAN-0002: Modernize the toolchain and CI/CD

## Context

After PLAN-0001 the project builds and its gates are green, but the toolchain is still the one
the review criticized (R-10, R-21, R-22, R-23):

- Poetry 1.6.1 runs in a separate `venv/` and creates a second environment.
- Six exported requirements files have to be kept in sync by hand.
- The black, isort and flake8 versions predate Python 3.12 f-strings.
- Bandit has global skips.
- CI only tests Python 3.11 and 3.12.
- Releases publish with a long-lived token and ignore the tag.

[ADR-0004](../architecture/decisions/ADR-0004-packaging-and-toolchain.md) defines the target, and
[ADR-0003](../architecture/decisions/ADR-0003-supported-python-versions.md) requires testing
every supported CPython (3.11–3.15).

## Goals

- `make setup` (uv) creates the only development environment. `make check` runs every gate the
  same way locally and in CI.
- One PEP 621 `pyproject.toml` with a hatchling build and a committed `uv.lock`. No Poetry,
  `setup.*` or exported requirements files remain.
- ruff, mypy, bandit (no global skips) and pytest with a coverage floor are blocking in CI on
  Python 3.11–3.15 (Linux) and 3.15 (macOS).
- Releases are tag-driven and published with PyPI Trusted Publishing.

## Non-goals

- Code restructuring (ADR-0005 to ADR-0008) beyond what the new linters require.
- Raising the coverage floor. That is PLAN-0003.
- New product features.

## Approach

Migrate in this order:

1. metadata and locking (T01);
2. the Makefile interface (T02), so the agent and developer commands change only once;
3. the quality tools (T03, T04);
4. dependencies (T05);
5. CI and release (T06–T08);
6. developer experience and docs (T09–T11).

Each step keeps `make check` green. `AGENTS.md` and the `implement-next-task` skill are updated in
the same task that changes a command.

## Tasks

### PLAN-0002-T01: Migrate project metadata to PEP 621 with hatchling and uv

```yaml
status: todo
depends_on: []
agent: implementer
```

- Convert `[tool.poetry]` into:
  - `[project]`: name, version, description, readme, license, authors, `requires-python >=3.11`,
    dependencies, `optional-dependencies.ansible`, scripts and urls;
  - `[dependency-groups]`: `dev` and `docs`.
- Build with hatchling and list the packages under `src/` explicitly
  (`[tool.hatch.build.targets.wheel]`).
- Generate `uv.lock`.
- Delete `poetry.lock`, `poetry.config.toml`, `requirements.txt` and `requirements/`, and remove
  the ignored `[virtualenvs]` table.

**Acceptance criteria**

- [ ] `uv lock --check` exits 0.
- [ ] `uv build` produces a wheel and an sdist. The wheel has the same entry points and package
      data as the PLAN-0001 wheel; compare the file lists, including the executable bits of the
      proxy scripts.
- [ ] `uv sync --all-groups` followed by `uv run pytest` passes.
- [ ] No Poetry or requirements files remain.

### PLAN-0002-T02: Rewrite the Makefile on top of uv

```yaml
status: todo
depends_on: [PLAN-0002-T01]
agent: implementer
```

- Provide the targets `help`, `setup` (`uv sync --all-groups`), `test`, `lint`, `format`,
  `typecheck`, `security`, `check` (every gate plus `specs-check`), `build`, `docs`, `clean` and
  the existing `specs-*` targets.
- Compute `VERSION` lazily, only for targets that use it.
- Remove every reference to `venv/` and Poetry, and run `SPECCTL` with `uv run`.
- Update the commands in `AGENTS.md`, `.github/skills/implement-next-task/SKILL.md` and
  `docs/development/ai-workflow.md`.

**Acceptance criteria**

- [ ] From a clean clone, `make setup && make check` passes.
- [ ] `make help` lists every target, and prints no errors when no environment exists yet.
- [ ] `git grep -nE "venv/bin|poetry" -- Makefile AGENTS.md .github docs/development` finds
      nothing.

### PLAN-0002-T03: Replace black, isort and flake8 with ruff

```yaml
status: todo
depends_on: [PLAN-0002-T02]
agent: implementer
```

- Configure `[tool.ruff]`: target `py311`, line length 88, sources `src` and `tools`; lint rules
  `E,F,W,I,B,UP,S,SIM`, with `S101` ignored in tests.
- Reformat the code base with `ruff format` in a separate commit.
- Fix each remaining finding, or ignore it inline with a reason.
- Remove black, isort and flake8 from the dependencies and configuration.

**Acceptance criteria**

- [ ] `make lint` (`ruff check` and `ruff format --check` over `src` and `tools`) passes.
- [ ] `git grep -nwE "black|isort|flake8" -- Makefile pyproject.toml .github` finds nothing.
- [ ] The formatting commit contains formatting changes only, and `make test` passes after each
      commit.

### PLAN-0002-T04: Enforce security and type checks without global skips

```yaml
status: todo
depends_on: [PLAN-0002-T03]
agent: implementer
```

- Remove the global `skips` from `[tool.bandit]` and fix `exclude` to point at the real test
  directories.
- For each justified finding, add `# nosec <rule> <reason>`.
- Move the mypy settings into `pyproject.toml`, and check `src` and `tools`, strictly for
  `tools.specctl`.

**Acceptance criteria**

- [ ] `make security` and `make typecheck` pass.
- [ ] `[tool.bandit]` has no `skips`, and every `# nosec` comment names a rule and a reason.

### PLAN-0002-T05: Upgrade outdated dependencies

```yaml
status: todo
depends_on: [PLAN-0002-T01]
agent: implementer
```

- Upgrade pyfiglet to 1.x and remove the `setuptools` runtime dependency (R-04, R-19).
- Upgrade fire to 0.7, plus prompt-toolkit, jsonschema, PyYAML and python-dotenv to their latest
  compatible releases.
- pinject and blessings stay until Phase 4, but must work on Python 3.11–3.15.

**Acceptance criteria**

- [ ] `uv tree --no-dev` shows no `setuptools` dependency.
- [ ] The smoke tests from PLAN-0001-T14 pass on 3.11, 3.12, 3.13, 3.14 and 3.15
      (`uv run --python 3.X pytest`), including a test that builds the `flex-cli` object graph.
- [ ] A test renders the interactive-mode banner with pyfiglet.

### PLAN-0002-T06: Consolidate CI into one workflow with a full Python matrix

```yaml
status: todo
depends_on: [PLAN-0002-T04, PLAN-0002-T05]
agent: implementer
```

- Replace `python-package.yml`, `coverage.yml` and `specs.yml` with one `ci.yml` containing:
  - a `checks` job: `make lint typecheck security specs-check`;
  - a `test` job: `make test` on 3.11–3.15 (ubuntu) and 3.15 (macos), uploading the coverage
    report as an artifact and writing a job summary.
- Use least-privilege `permissions`, a `concurrency` group, and actions pinned to commit SHAs
  with version comments.

**Acceptance criteria**

- [ ] `ci.yml` is the only workflow that runs tests, and it covers the full matrix.
- [ ] Every `uses:` reference is pinned to a 40-character SHA.
- [ ] `actionlint` (run via `uvx` or Docker) reports no errors.

### PLAN-0002-T07: Keep dependencies and actions updated automatically

```yaml
status: todo
depends_on: [PLAN-0002-T06]
agent: implementer
```

- Configure Dependabot for the `uv` and `github-actions` ecosystems: weekly, with minor and patch
  updates grouped.
- List the six stale Dependabot pull requests in the plan's final report so the owner can close
  them.

**Acceptance criteria**

- [ ] `.github/dependabot.yml` defines the `uv` and `github-actions` ecosystems, and no `pip`
      entry.
- [ ] The final report lists pull requests #61, #62, #64, #66, #67 and #68 for the owner to close.

### PLAN-0002-T08: Publish releases from tags with PyPI Trusted Publishing

```yaml
status: todo
depends_on: [PLAN-0002-T06]
agent: implementer
```

- Replace `python-publish.yml` with `release.yml`. On a `v*` tag it:
  - checks that the tag matches `[project].version`;
  - runs `make check`;
  - builds with `uv build`;
  - publishes with `pypa/gh-action-pypi-publish` using `id-token: write` and attestations;
  - creates a GitHub release.
- Remove the token-based `create_version`, `publish`, `upload` and `upload_test` targets and the
  PyPI variables in `.env.sample`.
- TBD (owner decision): confirm PyPI and TestPyPI trusted publishers are configured for
  `a42ss/flex-cli` with the workflow `release.yml` and the environment `pypi`.

**Acceptance criteria**

- [ ] A tag that doesn't match the version fails the workflow before publishing.
- [ ] No PyPI token is referenced anywhere in the repository.
- [ ] `docs/development/releasing.md` documents the release steps.

### PLAN-0002-T09: Add pre-commit hooks mirroring the Makefile

```yaml
status: todo
depends_on: [PLAN-0002-T04]
agent: implementer
```

- Add `.pre-commit-config.yaml` with ruff (check and format), mypy (local hook through `uv run`),
  `make specs-check` (when `docs/` or `tools/` change) and basic hygiene hooks (end of file,
  trailing whitespace, YAML validity).

**Acceptance criteria**

- [ ] `uvx pre-commit run --all-files` passes.
- [ ] The README contributing section explains `uvx pre-commit install`.

### PLAN-0002-T10: Decide the fate of the Dockerfile and Jenkins pipelines

```yaml
status: todo
depends_on: [PLAN-0002-T06]
agent: implementer
```

- TBD (owner decision): keep the Dockerfile (rewritten as a uv-based multi-stage, non-root image
  that runs `make check` in its build stage) or delete it.
- TBD (owner decision): keep or delete `.jenkins/`, which uses the private library
  `a42-jenkins-general-library`.

**Acceptance criteria**

- [ ] The repository contains only the container and CI definitions the owner decided to keep,
      and they work: `docker build .` succeeds if the Dockerfile is kept.

### PLAN-0002-T11: Update contributor and agent documentation for the new toolchain

```yaml
status: todo
depends_on: [PLAN-0002-T02, PLAN-0002-T06, PLAN-0002-T08, PLAN-0002-T09]
agent: implementer
```

- Update `AGENTS.md` (environment, commands, known baseline issues), the README build and test
  sections, `docs/source/installing.rst` and `docs/source/contributing.rst`.

**Acceptance criteria**

- [ ] Every command in `AGENTS.md` works from a clean clone. Verify each one.
- [ ] `git grep -nE "poetry|install_all|lint_fix" -- AGENTS.md README.md docs/source .github`
      finds nothing.

## Validation

1. From a clean clone on macOS and on Linux, `make setup && make check` passes.
2. In GitHub Actions, `ci.yml` is green on the full matrix.
3. A release candidate tag (for example `v0.4.0rc1`) published to TestPyPI installs with
   `pip install` and runs `flex-cli --version`.

## Risks

- **Formatter churn hides real changes.** Keep the formatting commit separate and mechanical.
- **New lint rules flag many lines.** Phase rule sets in; ignore inline with a reason rather than
  globally.
- **Trusted publishing misconfiguration blocks releases.** Rehearse on TestPyPI first.
- **Contributors without uv.** Document the one-line installation in the README.
