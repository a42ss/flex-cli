# Roadmap

**Goal:** make flex-cli a reliable, secure, well-documented developer tool, built by AI agents
from human-approved specifications ([ADR-0002](architecture/decisions/ADR-0002-spec-driven-agent-implemented-development.md)).

Each phase below has a goal, exit criteria and the plans that deliver it. Plans live in
[plans/](plans/), and the decisions they rely on in
[architecture/decisions/](architecture/decisions/). The evidence behind the roadmap is the
[baseline review](reviews/2026-11-28-baseline-review.md). Check the live status with
`make specs-list`.

```mermaid
flowchart LR
  P0[Phase 0<br/>AI development foundation] --> P1[Phase 1<br/>Stabilize<br/>PLAN-0001]
  P1 --> P2[Phase 2<br/>Toolchain and CI/CD<br/>PLAN-0002]
  P1 --> P3[Phase 3<br/>Test safety net<br/>PLAN-0003]
  P2 --> P4[Phase 4<br/>Architecture consolidation]
  P3 --> P4
  P4 --> P5[Phase 5<br/>Product experience and docs]
  P2 --> P6[Phase 6<br/>Release engineering and governance]
  P5 --> P6
```

## Phase 0: AI development foundation (delivered)

The spec-driven workflow itself:

- `AGENTS.md`;
- the custom agents (planner, implementer, reviewer) and skills;
- `tools/specctl` and the `make specs-*` targets;
- the `Specs` CI workflow, CODEOWNERS and the pull request template;
- the templates, this roadmap, the baseline review and the architecture overview.

**Exit criteria:** ADR-0001 and ADR-0002 accepted. The owner has run one task end to end:
approve, implement, review, merge.

## Phase 1: Stabilize the baseline (PLAN-0001, ready for review)

**Goal:** the default install works, declared support is true, failures are reported, the obvious
security and portability bugs are fixed, and the lint gate is green.

**Requires:** ADR-0003.

**Exit criteria:**

- `pip install .` and the published wheel are the same distribution, with three working commands.
- `lcli` works without the `ansible` extra and propagates exit codes.
- CI is blocking on Python 3.11 and 3.12.
- R-01 to R-06, R-07 (proxy arguments), R-08, R-11 to R-13 and R-25 are closed.

## Phase 2: Toolchain and CI/CD (PLAN-0002, ready for review)

**Goal:** one modern toolchain behind a stable Makefile interface, and trustworthy CI and
releases, with optional future Jenkins support and self-contained Docker distributions.

**Requires:** ADR-0003 and ADR-0004.

**Exit criteria:**

- PEP 621, hatchling and `uv.lock`; ruff, mypy and bandit with no global skips.
- CI covers Python 3.11–3.15 on Linux plus macOS, with actions pinned to SHAs and kept current by
  Dependabot.
- Tag-driven releases with Trusted Publishing to TestPyPI and PyPI.
- Non-root Docker images containing all runtime dependencies and extras, verified offline for
  Linux amd64/arm64 and delivered as loadable release archives.
- Retained Jenkins pipelines using the same Makefile commands, without a private shared library
  or a second publishing path.
- R-10 and R-21 to R-23 are closed.

## Phase 3: Test safety net (PLAN-0003, draft; can run in parallel with Phase 2)

**Goal:** characterization tests that let agents refactor safely.

**Exit criteria:**

- Total coverage of at least 60%, and at least 80% for the configuration and DSL modules.
- Snapshot tests for Fire mode, and interactive-mode tests.
- A testing guide.
- R-20 is closed.

## Phase 4: Architecture consolidation (plans to be drafted)

**Goal:** one product with a layered core, a plugin boundary, explicit wiring, safe process
execution and a predictable filesystem layout.

**Requires:** ADR-0005, ADR-0006, ADR-0007 and ADR-0008, plus Phase 3 done.

**Candidate plans** (draft them with the `planner` agent when Phase 3 nears completion):

| Plan | Closes |
| --- | --- |
| A `core` layer and the safe process runner. Migrate every `shell=True` call site and stop adding the cwd to `sys.path` (ADR-0006). | R-07 (remainder), R-09 |
| A plugin API with entry-point discovery. Move Ansible into a plugin (ADR-0005). | R-14 |
| A composition root and typed settings. Remove pinject, the singletons and import-time side effects (ADR-0007). | R-15, R-16, R-19 (pinject) |
| A paths module with XDG directories, legacy-location migration and `doctor --migrate` (ADR-0008). | R-17 |
| Merge `lcli` and `flex_framework` into the `flex_cli` layers, with compatibility shims, renaming the misspelled modules (ADR-0005). | R-13 (remainder), R-18 |
| Replace blessings with rich or prompt_toolkit formatting. | R-19 (blessings) |

**Exit criteria:**

- import-linter layer contracts pass in CI.
- No module-level mutable state or import-time I/O.
- pinject and blessings removed.
- Coverage has not dropped.

## Phase 5: Product experience and documentation (plans to be drafted)

- **Documentation site.** MkDocs Material, or Sphinx with MyST. A user guide, tutorials, a command
  DSL reference generated from the JSON schema, and the architecture docs. Remove the lorem-ipsum
  pages (R-24).
- **CLI experience.** Consistent `--help`, `--version`, `--verbose` and `--debug` flags; a
  `flex-cli doctor` command; shell completion for bash, zsh and fish; clear error messages with
  hints.
- **Platform support.** macOS and Linux CI for the shell features (bash 3.2 and 5, zsh). A Windows
  support decision recorded as an ADR.
- **Examples.** Sample projects using container proxies, environments and wrapped tools.

## Phase 6: Release engineering and governance (plans to be drafted)

- Semantic versioning, a changelog generated from merged pull requests, and release notes.
- Supply chain: PyPI attestations, an SBOM, and the OpenSSF Scorecard workflow and badge.
- Community files: `SECURITY.md` (private vulnerability reporting), `CONTRIBUTING.md`,
  `CODE_OF_CONDUCT.md`, issue forms and a support policy.
- Repository settings: branch protection with required checks and code-owner review.
  Housekeeping: close the stale Dependabot pull requests (R-23).

## What "professional" means here

The roadmap is complete when all of these hold:

| Area | Target |
| --- | --- |
| Install | `pip install flex-cli` (and `pipx` or `uv tool install`) works on every supported Python and OS |
| Quality | Blocking CI with lint, types, security, tests (at least 80% on core) and spec validation |
| Security | No shell injection paths, no global scanner skips, CodeQL on, Trusted Publishing, `SECURITY.md` |
| Architecture | One product, documented layers enforced by CI, accepted ADRs for every major decision |
| Documentation | A user guide, reference, architecture overview and contributor guide, published and current |
| Process | Every change traces to an approved plan task; humans review every merge |
| Releases | Reproducible, tag-driven, signed or attested, with a changelog |
