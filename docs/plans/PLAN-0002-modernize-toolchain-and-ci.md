---
id: PLAN-0002
title: Modernize the toolchain and CI/CD
status: approved
owner: georgebabarus
created: 2026-11-28
updated: 2026-11-29
adrs: [ADR-0003, ADR-0004]
depends_on: [PLAN-0001]
approval:
  by: georgebabarus
  date: 2026-11-29
  digest: "sha256:9e613d44bf61771c3bab7d00af9052c9f473dd386b598ea2b6b49ed56c7d5bee"
---

# PLAN-0002: Modernize the toolchain and CI/CD

## Context

PLAN-0001 must finish before implementation starts. It makes the build and gates reliable, but
does not replace the toolchain criticized by the
[baseline review](../reviews/2026-11-28-baseline-review.md) (R-10, R-21, R-22, R-23):

At the start of this phase:

- The [Makefile](../../Makefile) installs Poetry in `venv/`, creates a second environment and
  exports six requirements files.
- [pyproject.toml](../../pyproject.toml) and `poetry.lock` retain the old quality tools and
  global Bandit skips.
- PLAN-0001 limits CI to Python 3.11 and 3.12; PLAN-0002 extends that matrix.
- [python-publish.yml](../../.github/workflows/python-publish.yml) uses a long-lived PyPI token
  and passes a version variable the Makefile ignores.
- The [Dockerfile](../../Dockerfile) defaults to Python 3.8 on Debian buster, and its final stage
  does not depend on its test stage.
- Both [Jenkinsfiles](../../.jenkins/) depend on the private
  `a42-jenkins-general-library` and GitVersion-specific environment variables.

[ADR-0004](../architecture/decisions/ADR-0004-packaging-and-toolchain.md) defines the target, and
[ADR-0003](../architecture/decisions/ADR-0003-supported-python-versions.md) requires testing
every supported CPython (3.11–3.15).

After T01, [pyproject.toml](../../pyproject.toml) uses PEP 621 and [uv.lock](../../uv.lock)
replaces the Poetry lock. However, the [Makefile](../../Makefile) still invokes Poetry for
`test`, `lint` and formatting, and its installation prerequisites reference the deleted
`poetry.lock`. The canonical gates therefore cannot run against the migrated metadata.
The forced isort setting `--lines-after-imports=2` also conflicts with Black's spacing before
module-level assignments; isort's default spacing with `--profile=black` agrees with Black.

The source baseline still needs Black formatting in 15 files, seven Flake8 E721 repairs and
typing for the singleton attribute in
[Input](../../src/flex_framework/console/input.py). T14 restores the minimal uv-backed
Makefile entry points needed to verify those repairs with the required gates. T02 completes
the remaining Makefile migration and its documentation/workflow call sites, including the
legacy [python-publish.yml](../../.github/workflows/python-publish.yml). Neither task may
disable checks globally or lower the coverage floor.

## Goals

- `make setup` (uv) creates the only development environment. `make check` runs every gate the
  same way locally and in CI.
- One PEP 621 `pyproject.toml` with a hatchling build and a committed `uv.lock`. No Poetry,
  `setup.*` or exported requirements files remain.
- ruff, mypy, bandit (no global skips) and pytest with a coverage floor are blocking in CI on
  Python 3.11–3.15 (Linux) and 3.15 (macOS).
- Releases are tag-driven: prereleases go to TestPyPI, and final releases go to TestPyPI and
  then PyPI, using Trusted Publishing on both.
- Keep Jenkins as an optional future runner of the same Makefile commands, without a private
  shared-library dependency.
- Package the application, all runtime Python dependencies (including the `ansible` extra) and
  required OS libraries in non-root Docker images for `linux/amd64` and `linux/arm64`. After
  loading an image, running the bundled CLIs requires neither network access nor host Python.

## Non-goals

- Code restructuring (ADR-0005 to ADR-0008) beyond what the new linters require.
- Raising the coverage floor. That is PLAN-0003.
- New product features.
- Provisioning a Jenkins controller, activating Jenkins jobs or configuring registry accounts.
- Publishing images to container registries. The two package registries are PyPI and TestPyPI;
  portable Docker archives are delivered as GitHub release assets.
- Native containers for every OS or CPU, or bundling arbitrary project-specific wrapped tools
  and services. macOS and Windows hosts require a Linux-container runtime such as Docker Desktop.

## Approach

Migrate in this order:

1. metadata and locking (T01);
2. restore the uv-backed setup and quality-gate entry points and repair their baseline (T14);
3. complete the remaining Makefile interface and its call sites (T02);
4. the quality tools and dependencies (T03–T05);
5. CI and dependency automation (T06, T07);
6. self-contained images and portable Docker archives (T10, T13);
7. releases to both package registries (T08);
8. hooks, optional Jenkins pipelines and documentation (T09, T12, T11).

`make test`, `make lint` and `make specs-check` remain mandatory during the transition; T14
restores their usability rather than introducing a temporary gate exception. T02 adds
`make check` over every Python gate. Docker and Jenkins checks have separate targets, so
ordinary development needs neither Docker nor a Jenkins controller, and image builds can run
`make check` without recursively building images. `AGENTS.md`, the `implement-next-task`
skill and directly affected guidance are updated in the same task that changes a command.

T14 has completed the bootstrap transition. T02 and subsequent tasks use `make setup` in
the implementer preflight. Use stable CPython 3.12 for transitional quality-gate validation,
not a local prerelease interpreter. This does not change the supported runtime range or the
full compatibility matrix owned by T05 and T06.

Workflow validation throughout this plan uses the official
[actionlint 1.7.12 release](https://github.com/rhysd/actionlint/releases/tag/v1.7.12).
It is a Go CLI, not a Python package runnable through uvx. Install the prebuilt binary for
the host platform, verify its published checksum or GitHub artifact attestation, and put it
on `PATH`. An existing installation, including Homebrew, is usable if `actionlint -version`
reports 1.7.12. Keep the validator's checks enabled; do not ignore deprecated-action findings.
The minimum checkout/setup-python runtime upgrades required to pass T02 validation belong
to T02, while T06 retains workflow consolidation and SHA pinning.

After a human re-approves this amendment, reset only T02 through specctl;
approval alone does not change its blocked status:

```bash
make specs-task ID=PLAN-0002-T02 STATUS=todo
make specs-next PLAN=PLAN-0002
```

The next task must be T02. T01, T05 and T14 stay done; do not reopen T14.

## Tasks

### PLAN-0002-T01: Migrate project metadata to PEP 621 with hatchling and uv

```yaml
status: done
depends_on: []
agent: implementer
```

- Convert `[tool.poetry]` into:
  - `[project]`: name, version, description, readme, license, authors, `requires-python >=3.11,<4`,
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

### PLAN-0002-T14: Repair existing quality-gate failures

```yaml
status: done
depends_on: [PLAN-0002-T01]
agent: implementer
```

- In `Makefile`, add `setup` (`uv sync --all-groups`) and migrate only the existing `test`,
  `lint`, `format` and `lint_fix` targets to `uv run`.
  - Make those four targets depend on `setup`, not the legacy environment, Poetry executable
    or installation stamp. Do not recreate deleted Poetry files.
  - Preserve the test coverage sources, HTML/XML/terminal reports, subprocess coverage
    configuration and 63% coverage floor.
  - Keep all five existing lint checks: isort, Black, Flake8, mypy and Bandit, with their
    current scopes and options except the conflicting isort overrides below.
  - Run isort before Black in both formatting targets; retain the post-format Flake8, mypy
    and Bandit checks in `lint_fix`. Propagate every failing command's exit status.
- Use `--profile=black` with isort's default import spacing in `lint`, `format` and `lint_fix`.
  Remove `--lines-after-imports=2` and the legacy `--virtual-env=$(VENV)` override from those
  invocations. Black keeps its existing 88-column setting.
- Update bootstrap and gate/formatter guidance in `AGENTS.md`,
  `.github/instructions/python.instructions.md`, `.github/skills/implement-next-task/SKILL.md`
  and `docs/development/ai-workflow.md` to use the restored targets and uv tooling. Remove the
  forced import-spacing rule; keep approval rules and all required completion gates intact.
  The implementer preflight must use `make setup`, not a Poetry executable check or
  `make install_all`. T02 owns the remaining Makefile targets and workflow migration.
- Bring the Black and isort formatting gates to green for the 15 files reported by
  `uv run black --check src --diff`:
  `src/flex_cli/__init__.py`, `src/flex_cli/etc/config.py`, `src/flex_cli/etc/env.py`,
  `src/flex_framework/api/application.py`, `src/flex_framework/api/proxy.py`,
  `src/flex_framework/config/__init__.py`, `src/flex_framework/api/factory.py`,
  `src/flex_framework/console/input.py`, `src/lcli/command/__init__.py`,
  `src/tests/integration/test_cli_smoke.py`, `src/tests/unit/test_flex_cli_version.py`,
  `src/lcli/input/prompt_toolkit.py`,
  `src/tests/unit/test_lcli_command_registration.py`,
  `src/tests/unit/test_lcli_exit_codes.py` and `src/tests/unit/test_shell_scripts.py`.
- Fix the seven Flake8 E721 findings in `src/flex_framework/config/model.py`,
  `src/lcli/app.py`, `src/lcli/command/builders.py`, `src/lcli/config.py` and
  `src/lcli/input/prompt.py`, preserving exact-type behavior.
- Resolve the two mypy errors for the singleton attribute in
  `src/flex_framework/console/input.py` without changing `Input` singleton behavior.
- Add `src/tests/unit/test_input_singleton.py` to reset the singleton, construct `Input` twice
  and verify both calls return the same instance.
- Do not lower the coverage threshold or disable checks globally. T03 owns the Ruff migration
  and its formatting-only commit.

**Acceptance criteria**

- [ ] In an isolated clone without `venv/` or the deleted Poetry files, with a temporary `HOME`,
      `uv sync --all-groups --python 3.12 && make setup && make test && make lint && make specs-check`
      exits 0. Lint output shows all five existing checks ran; pytest retains the 63% floor
      and all three coverage reports.
- [ ] `uv run black --check src --diff`, `uv run isort --check-only --profile=black src`,
      `uv run flake8 --ignore=W503,E501,E203 src` and
      `uv run mypy src --ignore-missing-imports`, followed by
      `uv run bandit -r src -c pyproject.toml`, all exit 0.
- [ ] `make format && make lint_fix && make lint` exits 0 with the same compatible formatter
      settings throughout.
- [ ] `git grep -n -e '--lines-after-imports' -e '--virtual-env' -- Makefile AGENTS.md .github/instructions/python.instructions.md`
      returns no matches (exit 1).
- [ ] `uv run pytest --cov=src/flex_cli --cov=src/flex_framework --cov=src/lcli --cov-fail-under=63`
      passes, including the singleton regression test.

### PLAN-0002-T02: Rewrite the Makefile on top of uv

```yaml
status: done
depends_on: [PLAN-0002-T01, PLAN-0002-T14]
agent: implementer
```

- Provide the targets `help`, `setup` (`uv sync --all-groups`), `test`, `lint`, `format`,
  `typecheck`, `security`, `check` (every gate plus `specs-check`), `build`, `docs`, `clean` and
  the existing `specs-*` targets.
- Reuse the uv-backed setup/gate entry points and compatible Black/isort settings from T14;
  complete the remaining targets without reintroducing Poetry prerequisites or forced
  import spacing.
- Compute `VERSION` lazily, only for targets that use it.
- Remove every reference to `venv/` and Poetry, and run `SPECCTL` with `uv run`.
- Retire the legacy `install_all` and `lint_fix` targets after migrating their callers to
  `make setup` and `make format`.
- Retire the token-based `create_version`, `publish`, `upload` and `upload_test` targets and
  their declarations/references in the Makefile; do not replace them with local uv publishing
  commands. T02 owns this retirement. T08 owns the release-workflow redesign and remaining
  token-configuration cleanup; the existing GitHub publishing workflow remains until then.
- Complete the remaining command updates in `AGENTS.md`,
  `.github/instructions/python.instructions.md`, `.github/skills/implement-next-task/SKILL.md`
  and `docs/development/ai-workflow.md`, preserving T14's bootstrap and formatter corrections.
  Update the affected bootstrap snippets in `README.md`, `docs/source/installing.rst` and
  `docs/source/contributing.rst` as well; T11 owns their broader documentation update.
  Document the official actionlint installation and version verification from the Approach
  in `docs/development/ai-workflow.md`, and list it as a workflow-validation prerequisite in
  `AGENTS.md`. Do not add an actionlint dependency to the Python dependency groups.
- Update `.github/workflows/python-package.yml` to install uv, set `UV_PYTHON` to the existing
  `matrix.python-version` value for the build job, and run `make setup` instead of
  `make install_all`. Preserve the triggers, Python 3.11/3.12 matrix and `make lint`/`make test`
  steps. T06 owns workflow consolidation and action pinning.
- Replace Poetry setup/build commands in `.github/workflows/python-publish.yml` with uv
  equivalents. Keep its existing release trigger and publishing behavior; T08 owns the release
  workflow redesign.
- In that publishing workflow, upgrade `actions/checkout@v3` to `actions/checkout@v7` and
  `actions/setup-python@v3` to `actions/setup-python@v7` to repair the deprecated runtimes
  rejected by actionlint. These two major-version upgrades are explicitly in T02's scope;
  preserve the release trigger, permissions, Python selection and publishing step. T06
  still owns SHA pinning, not these prerequisite runtime repairs.

**Acceptance criteria**

- [ ] From a clean clone, `make setup && make check` passes, including the existing Black,
      isort, Flake8, mypy and Bandit gates, spec validation, and pytest at the 63% coverage floor.
- [ ] `make help` lists every target, and prints no errors when no environment exists yet.
- [ ] `git grep -niE "venv/bin|poetry|install_all|lint_fix" -- Makefile AGENTS.md .github docs/development`
      returns no matches (exit 1).
- [ ] `git grep -nE "install_all|lint_fix" -- README.md docs/source` returns no matches (exit 1).
- [ ] `git grep -nE "^(create_version|publish|upload|upload_test):" -- Makefile` returns no
      matches (exit 1).
- [ ] `actionlint -version` reports 1.7.12. `uv build` and
      `actionlint .github/workflows/python-package.yml .github/workflows/python-publish.yml`
      exit 0 without ignore filters or disabled checks. The build workflow retains its
      triggers and Python 3.11/3.12 matrix, with
      `UV_PYTHON` selecting that matrix version for setup and the gates. The publishing
      workflow uses checkout/setup-python v7 and retains its current release trigger,
      permissions, Python selection and publishing step; its redesign remains in T08.

### PLAN-0002-T03: Replace black, isort and flake8 with ruff

```yaml
status: blocked
depends_on: [PLAN-0002-T02]
agent: implementer
blocked_reason: The T03 acceptance requires a formatting-only commit separate from its implementation commit, but AGENTS.md mandates one commit per task. Please amend the acceptance criteria or authorize a two-commit task workflow.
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
status: done
depends_on: [PLAN-0002-T01]
agent: implementer
```

- Upgrade pyfiglet to 1.x and remove the `setuptools` runtime dependency (R-04, R-19).
- Upgrade fire to 0.7, plus prompt-toolkit, jsonschema, PyYAML and python-dotenv to their latest
  compatible releases.
- pinject and blessings stay until Phase 4, but must work on Python 3.11–3.15.
- Include the `ansible` extra in compatibility checks; update its constraints if required to
  support the declared Python versions without dropping the extra.

**Acceptance criteria**

- [ ] `uv tree --no-dev` shows no `setuptools` dependency.
- [ ] The smoke tests from PLAN-0001-T14 pass on 3.11, 3.12, 3.13, 3.14 and 3.15
      (`uv run --all-extras --python 3.X pytest`), including tests that build the `flex-cli`
      object graph and import the Ansible integration.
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
- Preserve T02's required checkout/setup-python runtime upgrades when applying SHA pins;
  those upgrades must not be deferred until this task.

**Acceptance criteria**

- [ ] `ci.yml` is the only workflow that runs tests, and it covers the full matrix.
- [ ] Every `uses:` reference is pinned to a 40-character SHA.
- [ ] `actionlint .github/workflows/ci.yml`, using the official version from the Approach,
      exits 0 without ignored findings or disabled checks.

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

### PLAN-0002-T08: Publish tagged releases to TestPyPI and PyPI with Trusted Publishing

```yaml
status: todo
depends_on: [PLAN-0002-T06, PLAN-0002-T13]
agent: implementer
```

- Replace `python-publish.yml` with `release.yml`. On a `v*` tag it:
  - checks that the PEP 440 version after `v` matches `[project].version`, through a reusable
    `make release-check TAG=<tag>` target;
  - runs `make check`;
  - builds the wheel and sdist once with `uv build`, and builds and tests the Docker archives
    with `make docker-package`;
  - publishes the wheel and sdist to TestPyPI with `pypa/gh-action-pypi-publish`, OIDC,
    attestations, `repository-url: https://test.pypi.org/legacy/` and environment `testpypi`;
  - downloads the project wheel from TestPyPI with `--no-deps`, installs it in an isolated
    environment with dependencies resolved only from PyPI, and runs `flex-cli --version` and
    the packaged CLI smoke tests;
  - for a final release only, publishes the identical wheel and sdist to PyPI through a
    separate OIDC job and environment `pypi`, dependent on the successful TestPyPI smoke check;
  - creates a GitHub release, marked prerelease when appropriate, attaching the Python
    distributions, both Docker archives and their SHA-256 checksums.
- Restrict `id-token: write` to publishing jobs and `contents: write` to the GitHub release job.
  Pin all actions to commit SHAs.
- Remove the remaining token-based PyPI configuration, including the PyPI variables in
  `.env.sample`, when replacing the publishing workflow. T02 has already retired the local
  publishing targets; do not reintroduce them or add fallback API-token publishing.
- Document the human setup prerequisite: configure Trusted Publishers for `a42ss/flex-cli`,
  workflow `release.yml`, on both registries with their respective `pypi` and `testpypi`
  environments. Do not configure accounts or store fallback API tokens in this task.

**Acceptance criteria**

- [ ] `uv run pytest src/tests/unit/test_release.py -q` passes tests for matching and mismatched
      versions, malformed tags and PEP 440 prerelease detection. Invalid tags fail before
      artifact building or publishing.
- [ ] `release.yml` publishes prereleases only to TestPyPI; final releases publish the same
      artifact checksums to TestPyPI and PyPI, with production publishing gated on the TestPyPI
      install-and-smoke job.
- [ ] No PyPI token is referenced anywhere in the repository.
- [ ] `actionlint` reports no errors in `release.yml`.
- [ ] `docs/development/releasing.md` documents both Trusted Publishers, environment protection,
      prerelease versus final routing, failure recovery and downloading/loading Docker assets.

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

### PLAN-0002-T10: Build a self-contained non-root Docker runtime

```yaml
status: todo
depends_on: [PLAN-0002-T06]
agent: implementer
```

- Keep and rewrite `Dockerfile` as a uv-based multi-stage build, using supported Python 3.15
  slim Debian images and pinned base/uv image digests. Builder and runtime use matching Python,
  OS and architecture.
- Run `make check` in a `checks` stage that the final `runtime` stage depends on; the default
  build must not bypass the gates.
- Install the built wheel and the frozen runtime dependency graph from `uv.lock`, including
  every runtime extra (`ansible` today), Bash and required OS libraries. Do not copy editable
  installs, development/docs dependencies, compilers or package caches into the runtime.
- Run as a non-root user with a writable `HOME` and workspace. Use an overridable default
  command `flex-cli --help`, not an automatic interactive shell. All three installed entry
  points must remain directly callable.
- Update `.dockerignore` to exclude secrets, local environments, caches and VCS data. Project
  workspaces/configuration are mounted explicitly; do not mount the Docker socket by default.
- Add thin `make docker-build` and `make docker-test IMAGE=<image>` targets. The native build
  defaults to `flex-cli:local`; runtime smoke tests use `--network none` and no source checkout.
- Update the container usage section in `README.md`.

**Acceptance criteria**

- [ ] `docker build -t flex-cli:local .` succeeds and runs the checks stage; making a Python
      quality gate fail in an isolated fixture causes the build to fail.
- [ ] `make docker-test IMAGE=flex-cli:local` passes: UID is nonzero, `HOME` is writable,
      `flex-cli --version`, `lcli -- --help`, `fcli -- --help` and `ansible-playbook --version`
      succeed with networking disabled.
- [ ] `docker run --rm --network none flex-cli:local` prints help and exits 0 without prompting.
- [ ] An isolated build-context fixture containing a fake `.env` and `.venv` confirms neither
      is copied into the runtime; no developer home or real secret files are inspected.

### PLAN-0002-T12: Retain portable Jenkins pipelines for future use

```yaml
status: todo
depends_on: [PLAN-0002-T08, PLAN-0002-T10, PLAN-0002-T13]
agent: implementer
```

- Keep `.jenkins/build/Jenkinsfile` and `.jenkins/release/Jenkinsfile`. Rewrite them as thin
  Declarative Pipelines using standard Pipeline steps, without `@Library`, GitVersion or
  organization-specific agent images and environment variables.
- The build pipeline runs `make setup`, `make check`, `make build`, `make docker-build` and
  `make docker-test`, then archives artifacts only after successful gates.
- The release pipeline validates `TAG_NAME` with `make release-check`, runs the same gates and
  prepares Python distributions and `make docker-package` assets. It does not create tags,
  push, publish or create GitHub releases: GitHub Actions remains the OIDC publisher.
- Add focused tests under `.jenkins/tests/` using JenkinsPipelineUnit with mocked Pipeline
  steps. Expose `make jenkins-check` through a pinned JVM/Groovy test container and run it in
  `ci.yml`; tests need no live Jenkins controller or registry access.
- Document agent prerequisites, required standard plugins, tag-job configuration and the
  commands in `docs/development/jenkins.md`. Do not provision or activate Jenkins.

**Acceptance criteria**

- [ ] `make jenkins-check` passes tests showing a failed check or mismatched release tag prevents
      later build/archival stages, and neither pipeline attempts publishing or pushing.
- [ ] `git grep -nE "@Library|a42-jenkins-general-library|gitversion|FullSemVer|poetry" -- .jenkins`
      returns no matches.
- [ ] `actionlint` reports no errors after adding the Jenkins contract-test job to `ci.yml`.

### PLAN-0002-T13: Package and verify Docker images for both supported architectures

```yaml
status: todo
depends_on: [PLAN-0002-T06, PLAN-0002-T10]
agent: implementer
```

- Add `make docker-package` using Docker Buildx to build the `runtime` target separately for
  `linux/amd64` and `linux/arm64`, test each image with `make docker-test`, and export one
  Docker-loadable archive per architecture under `dist/`, with versioned names and tags.
- Generate a SHA-256 checksum manifest. Use Docker-format archives rather than relying on a
  multi-platform OCI archive being loadable by every supported Docker installation.
- Add a blocking `containers` job to `ci.yml`, using SHA-pinned Buildx/QEMU actions when
  emulation is needed. Build and smoke-test both architectures on pull requests and upload
  the verified archives/checksums as workflow artifacts.
- Document Docker/Buildx prerequisites, architecture selection, save/load usage, workspace
  mounts and Linux-container runtime requirements in `docs/development/containers.md`.

**Acceptance criteria**

- [ ] `make docker-package` succeeds, produces archives for both platforms and verifies their
      checksums. Both architecture-specific runtime smoke tests pass without networking.
- [ ] After `docker load -i <archive>` into an isolated Docker daemon without the source tree,
      `make docker-test IMAGE=<loaded-tag>` passes for each architecture, using emulation where
      necessary. No Python/package installation on the host or at container startup is needed.
- [ ] `actionlint` reports no errors in `ci.yml`; both architecture checks are blocking.

### PLAN-0002-T11: Update contributor and agent documentation for the new toolchain

```yaml
status: todo
depends_on:
  [
    PLAN-0002-T02,
    PLAN-0002-T06,
    PLAN-0002-T08,
    PLAN-0002-T09,
    PLAN-0002-T10,
    PLAN-0002-T12,
    PLAN-0002-T13,
  ]
agent: implementer
```

- Update `AGENTS.md` (environment, commands, known baseline issues), the README build and test
  sections, `docs/source/installing.rst` and `docs/source/contributing.rst`.
- Link the release, container and optional Jenkins guides; distinguish Python-only gates from
  the opt-in Docker/Jenkins checks and describe both PyPI and TestPyPI.

**Acceptance criteria**

- [ ] Every command in `AGENTS.md` works from a clean clone. Verify each one.
- [ ] `git grep -nE "poetry|install_all|lint_fix" -- AGENTS.md README.md docs/source .github`
      finds nothing.

## Validation

1. From a clean clone on macOS and on Linux, `make setup && make check` passes.
2. In GitHub Actions, `ci.yml` is green on the full matrix.
3. After a human configures the Trusted Publishers and deliberately triggers a release, a
   release candidate (for example `v0.4.0rc1`) installs from TestPyPI and passes CLI smoke tests.
   A final tag publishes identical Python artifacts to TestPyPI and PyPI; failed rehearsal
   gates prevent production publishing. Use isolated environments and temporary `HOME` values.
4. `make docker-package` produces verified Docker archives for amd64 and arm64. Load them into
   an isolated daemon and run the bundled CLIs offline without a checkout or host Python.
5. `make jenkins-check` verifies the retained pipelines without a controller or credentials.
   Activating them on a real Jenkins installation is a later human operation.

## Risks

- **Formatter churn hides real changes.** Keep the formatting commit separate and mechanical.
- **Formatter overrides recreate an impossible gate.** Use isort's Black profile with default
  import spacing consistently in the Makefile and agent guidance; verify formatting followed
  by the full lint gate.
- **A partial rollback mismatches tooling and metadata.** Restore a matching Makefile and
  metadata/lock state together, rather than reviving Poetry gates against PEP 621 or skipping
  failed checks.
- **New lint rules flag many lines.** Phase rule sets in; ignore inline with a reason rather than
  globally.
- **Trusted publishing misconfiguration blocks releases.** Rehearse on TestPyPI first.
- **A final release reaches only TestPyPI if promotion fails.** Report partial publication
  explicitly; document recovery without rebuilding or substituting artifacts.
- **Native dependencies or extras may not support both architectures.** Verify both image
  builds and offline smoke tests; block rather than silently omit a dependency or platform.
- **"Anywhere" has platform limits.** Guarantee the two documented Linux architectures, with
  virtualization/emulation where required, not arbitrary hosts or external wrapped tools.
- **Jenkins can drift before adoption.** Keep the pipelines thin and their offline contract
  tests blocking; GitHub Actions remains the active publisher.
- **Contributors without uv.** Document the one-line installation in the README.
