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
  P2 --> P4[Phase 4<br/>Architecture consolidation<br/>PLAN-0004 to PLAN-0011]
  P3 --> P4
  P4 --> P5[Phase 5<br/>Product experience and docs]
  P2 --> P6[Phase 6<br/>Release engineering and governance]
  P5 --> P6
  P4 -.-> L[Later<br/>Task scheduler]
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

## Phase 1: Stabilize the baseline (PLAN-0001, done)

**Goal:** the default install works, declared support is true, failures are reported, the obvious
security and portability bugs are fixed, and the lint gate is green.

**Requires:** ADR-0003.

**Exit criteria:**

- `pip install .` and the published wheel are the same distribution, with three working commands.
- `lcli` works without the `ansible` extra and propagates exit codes.
- CI is blocking on Python 3.11 and 3.12.
- R-01 to R-06, R-07 (proxy arguments), R-08, R-11 to R-13 and R-25 are closed.

## Phase 2: Toolchain and CI/CD (PLAN-0002, done)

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

## Phase 3: Test safety net (PLAN-0003, done)

**Goal:** characterization tests that let agents refactor safely.

**Exit criteria:**

- Total coverage of at least 60%, and at least 80% for the configuration and DSL modules.
- Snapshot tests for Fire mode, and interactive-mode tests.
- A testing guide.
- R-20 is closed.

## Phase 4: Architecture consolidation (PLAN-0004 to PLAN-0011, draft)

**Goal:** one product with a layered core and explicit wiring, built around its two most
important capabilities, while every feature that users rely on keeps working:

1. **Layered local configuration and plugins.** Commands and settings come from files on the
   computer: system, user, shared team directories, nested project directories, directory
   plugins and installed package plugins. They merge into one command tree, and
   `flex-cli config explain` shows where everything comes from.
2. **Interaction and automation.** An interactive mode that is more helpful than the CLIs it
   wraps: completion with descriptions, history, pre-filled parameter forms and a confirmation
   line, contextual shortcuts (aliases) and sequences, and saved shortcuts. Every command also
   runs without a terminal, for scripts, CI and a future scheduler.

Libraries change where it makes the product more modern and extensible: Click, prompt_toolkit
and rich replace Fire, `cmd` and blessings; an explicit composition root replaces pinject; a JSON
cache replaces shelve.

**Requires:** Phase 3 (done), and ADR-0005 to ADR-0012 accepted:

| ADR | Decision |
| --- | --- |
| [ADR-0005](architecture/decisions/ADR-0005-single-product-layered-architecture.md) | One product, five layers, package plugins |
| [ADR-0006](architecture/decisions/ADR-0006-safe-process-execution.md) | Safe process execution |
| [ADR-0007](architecture/decisions/ADR-0007-explicit-composition-root.md) | Explicit composition root, typed settings |
| [ADR-0008](architecture/decisions/ADR-0008-xdg-filesystem-layout.md) | XDG filesystem layout |
| [ADR-0009](architecture/decisions/ADR-0009-functional-baseline-for-the-architecture-consolidation.md) | The functional baseline: 52 features, the deliberate changes and removals, contract tests |
| [ADR-0010](architecture/decisions/ADR-0010-layered-configuration-and-plugins.md) | Configuration layers, includes, directory and package plugins, trust, caching |
| [ADR-0011](architecture/decisions/ADR-0011-command-model-and-configuration-format-version-2.md) | Typed command model, configuration format 2, pre-filling, aliases, sequences, invocations |
| [ADR-0012](architecture/decisions/ADR-0012-terminal-interface-on-click-prompt-toolkit-and-rich.md) | Click, prompt_toolkit and rich; one entry point; interactive mode |

**Plans:**

```mermaid
flowchart LR
  A[PLAN-0004<br/>Contract tests] --> B[PLAN-0005<br/>Core layer]
  B --> C[PLAN-0006<br/>Layered configuration<br/>and command model]
  C --> D[PLAN-0007<br/>Plugin system]
  D --> E[PLAN-0008<br/>Click command line]
  E --> F[PLAN-0009<br/>Interactive mode,<br/>shortcuts, automation]
  E --> G[PLAN-0010<br/>Shell environment]
  F --> H[PLAN-0011<br/>Retire legacy packages]
  G --> H
```

| Plan | Delivers | Addresses |
| --- | --- | --- |
| [PLAN-0004](plans/PLAN-0004-lock-the-functional-baseline-with-contract-tests.md) | A contract test for every kept or changed feature of ADR-0009, golden cases that both implementations must pass | None: it pins behavior |
| [PLAN-0005](plans/PLAN-0005-build-the-core-layer.md) | The layer packages with import-linter contracts; paths, errors, lazy logging and the process runner | R-16, R-17 |
| [PLAN-0006](plans/PLAN-0006-load-layered-configuration-into-a-typed-command-model.md) | Configuration layers, includes, merging with provenance, the JSON cache, format 1 and 2 readers, the command tree, templates, typed settings | R-10 (shelve), R-26 to R-29, R-32, R-33 |
| [PLAN-0007](plans/PLAN-0007-add-the-plugin-system-and-move-ansible-into-a-plugin.md) | The plugin API, package and directory plugins, trust, the basic command kinds, Ansible as a plugin | R-09, R-14 |
| [PLAN-0008](plans/PLAN-0008-replace-fire-with-a-click-command-line-interface.md) | The Click command line, Python objects without Fire, pre-filled prompts, legacy argument forms, the management commands, shell completion | R-07 (remainder), R-30, R-31 |
| [PLAN-0009](plans/PLAN-0009-rebuild-interactive-mode-with-prefill-shortcuts-and-automati.md) | Interactive mode on prompt_toolkit, pre-filled forms, history, aliases, sequences, saved shortcuts, automation; `lcli` and `fcli` switch | R-37 |
| [PLAN-0010](plans/PLAN-0010-move-the-shell-environment-into-flex-cli-shell.md) | `flex-cli shell` and `flex-cli proxy` without `shell=True`, the proxy exit-status fix; `flex-cli` switches | R-34 to R-36, R-39 |
| [PLAN-0011](plans/PLAN-0011-retire-the-legacy-packages.md) | Deprecation shims, removal of the legacy code and of fire, pinject and blessings, `doctor --migrate`, strict checks, documentation | R-13 (remainder), R-15, R-18, R-19, R-38 |

Findings R-26 to R-39 are listed in ADR-0009. Users get the fixes when the programs switch to
the new code: `lcli` and `fcli` in PLAN-0009, `flex-cli` in PLAN-0010. PLAN-0009 and PLAN-0010
can run in parallel.

**Exit criteria:**

- Every feature of ADR-0009 is kept, changed as listed, or removed as listed; the contract suite
  passes with no expected failure left.
- import-linter layer contracts pass in CI for every package under `src/`.
- No module-level mutable state or import-time I/O, and no `shell=True` in `src/`.
- fire, pinject and blessings removed.
- Coverage has not dropped below the floor in the `Makefile`.

## Phase 5: Product experience and documentation (plans to be drafted)

- **Documentation site.** MkDocs Material, or Sphinx with MyST. A user guide, tutorials, a command
  DSL reference generated from the format-1 and format-2 JSON schemas, the plugin author guide,
  and the architecture docs. Remove the lorem-ipsum pages (R-24).
- **CLI experience.** Phase 4 delivers the command line, shell completion for bash, zsh and fish,
  `flex-cli doctor` and consistent global options. Phase 5 polishes them: error messages with
  hints and examples, help texts, and `doctor` checks for common project setups.
- **Platform support.** macOS and Linux CI for the shell features (bash 3.2 and 5, zsh). A Windows
  support decision recorded as an ADR.
- **Examples.** Sample projects using container proxies, environments, wrapped tools, directory
  plugins and shared team command sets.
- **Plugin distribution.** Possibly `flex-cli plugins install <git URL>` and a plugin index
  (ADR-0010, Consequences).

## Phase 6: Release engineering and governance (plans to be drafted)

- Semantic versioning, a changelog generated from merged pull requests, and release notes.
- Supply chain: PyPI attestations, an SBOM, and the OpenSSF Scorecard workflow and badge.
- Community files: `SECURITY.md` (private vulnerability reporting), `CONTRIBUTING.md`,
  `CODE_OF_CONDUCT.md`, issue forms and a support policy.
- Repository settings: branch protection with required checks and code-owner review.
  Housekeeping: close the stale Dependabot pull requests (R-23).

## Later: task scheduler (not planned yet)

Run saved commands on a schedule, for example nightly database dumps or a periodic
`git fetch` across projects. Phase 4 prepares it: every command can run without a terminal from
a serializable invocation, exit codes propagate, and logs live in the XDG state directory
(ADR-0011, rule 11). Before any plan, an ADR has to decide:

- whether schedules use the operating system's scheduler (cron, launchd, systemd timers) or a
  flex-cli runner;
- where schedules are defined (probably a configuration layer, so that projects and users can
  each have their own), and how they are listed, paused and removed;
- how results, output and failures are recorded and reported.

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
