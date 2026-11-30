# AGENTS.md

Instructions for AI coding agents (GitHub Copilot, Codex, Claude Code, Cursor, …) working in
this repository. Humans: start with [docs/development/ai-workflow.md](docs/development/ai-workflow.md).

## How work happens here

This project is built by AI agents from **human-curated, human-approved specifications**:

1. Humans write and curate **plans** (`docs/plans/PLAN-NNNN-*.md`) and **architecture decision
   records** (`docs/architecture/decisions/ADR-NNNN-*.md`).
2. An approver validates a spec and **seals** it (`make specs-approve`, humans only). The seal is
   a digest of the content: `make specs-check` fails if sealed content changes afterwards.
3. Agents implement the **tasks of approved plans**, one task at a time, in dependency order.
4. Humans review and merge every change.

## Non-negotiable rules

1. **Only implement approved work.** Change product code, packaging or CI only to implement a
   task of an approved plan (find it with `make specs-next`). If the user asks for a change that
   no approved task covers, offer to draft a plan instead (skill `draft-spec`), unless the user
   explicitly tells you to proceed without one.
2. **Never approve.** Never run `make specs-approve` / `specctl approve`, and never write or edit
   `approval:` blocks. Never set a status by hand, with one exception: when the user asks, you
   may move an unsealed document between `draft` and `review` (plans) or between `draft` and
   `proposed` (ADRs). Task statuses change only through `make specs-task`.
3. **Never change sealed content** (plans with status `approved`/`done`, ADRs with status
   `accepted`/`deprecated`/`superseded`). The only allowed edit is a task status transition via
   `make specs-task`. If a spec is wrong, ambiguous, or conflicts with the code or an ADR,
   **block the task with a reason and stop**. Never reinterpret the spec to fit your solution.
4. **Stay in scope.** Do what the task and its acceptance criteria require, nothing more: no
   drive-by refactors, renames, dependency bumps or reformatting of unrelated files. Put follow-up
   ideas in your final summary.
5. **Focused commits.** Tasks may use multiple focused commits. Tests must pass after each
   implementation commit; all required gates must pass before marking the task done. Work on
   the plan branch `plan/<plan-id-lowercase>` (for example `plan/plan-0001`), never on `main`.
   Commit message: `<TASK-ID>: <task title>`.
6. **No external side effects** unless the user explicitly asks: don't push, open pull requests,
   publish packages, create tags or releases, or change GitHub settings.
7. **Protect secrets and gates.** Never read, print or commit secrets (`.env`, tokens). Never
   weaken tests, linters or security checks to make a gate pass.

## The task loop

The full procedure is in [.github/skills/implement-next-task/SKILL.md](.github/skills/implement-next-task/SKILL.md).

1. `make specs-next` shows which plan has a ready task. If it prints `No ready task.` (make
   then reports `Error 3`), report the reasons it lists and stop.
2. Switch to the plan branch `plan/<plan-id-lowercase>`. If it exists, merge `main` into it;
   otherwise create it from `main`. On a merge conflict, abort the merge and ask the user.
3. On the plan branch, which holds the authoritative task statuses: `make specs-check` must
   report no errors, then `make specs-next PLAN=<plan-id>` gives the task to work on.
4. Read the brief, every referenced ADR, and the code and tests involved.
5. `make specs-task ID=<TASK-ID> STATUS=in-progress`
6. Implement the change with tests.
7. Verify each acceptance criterion by running the command it names, then run the quality gates.
8. `make specs-task ID=<TASK-ID> STATUS=done`, then commit the code together with the plan file.
9. Report what changed, the evidence for each acceptance criterion, gate results and follow-ups.

When stuck: discard partial code changes, run
`make specs-task ID=<TASK-ID> STATUS=blocked REASON="<what you need from a human>"`, commit only
the plan file (`<TASK-ID>: blocked`), and stop.

Review feedback on a finished task: fix it in a follow-up commit on the plan branch,
`<TASK-ID>: address review feedback`, without changing statuses. Reopen a task
(`STATUS=in-progress`) only when it must be redone; specctl refuses this once later work
depends on it.

## Repository map

| Path                                        | What it is                                                                                                                                                                                                         |
| ------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `src/lcli/`                                 | `lcli` / `fcli` CLI: Fire mode and interactive (`cmd`) mode over YAML command configs (`src/lcli/config/`, schema `src/lcli/config/schema/commands.json`)                                                          |
| `src/flex_cli/`                             | `flex-cli` entry point and handlers (bash emulator, shell proxy, standalone executable)                                                                                                                            |
| `src/flex_cli/core/`                        | Core layer (ADR-0005): settings and configuration, paths, errors and exit codes, logging, process execution (ADR-0006); no UI libraries                                                                            |
| `src/flex_cli/commands/`                    | Commands layer (ADR-0005): command DSL model and JSON schema, loading, builders and runners                                                                                                                        |
| `src/flex_cli/shell/`                       | Shell layer (ADR-0005): environment emulation (env files, bash session, container and alias proxies)                                                                                                               |
| `src/flex_cli/plugins/`                     | Plugins layer (ADR-0005): the plugin API (a `Plugin` protocol, registration of command builders and handlers)                                                                                                      |
| `src/flex_cli/ui/`                          | UI layer (ADR-0005): entry points and user interaction (argument parsing, command-line and interactive modes, prompts, output)                                                                                     |
| `src/flex_framework/`                       | Framework: pinject DI (`object_manager.py`), config model/merge/readers (`config/`), console input and handler router (`console/`), logging, shell emulation (`shell/`, including `.bashrc` and the proxy scripts) |
| `src/flex_ansible/`                         | Optional Ansible integration (`ansible` extra)                                                                                                                                                                     |
| `src/tests/`                                | Tests (pytest runner)                                                                                                                                                                                              |
| `bin/`                                      | Example and developer entry scripts                                                                                                                                                                                |
| `tools/specctl/`                            | Spec validator and workflow CLI, with tests in `tools/specctl/tests/`                                                                                                                                              |
| `docs/plans/`, `docs/architecture/`         | Plans, architecture overview, ADRs (`decisions/`)                                                                                                                                                                  |
| `docs/templates/`, `docs/specs.config.yaml` | Spec templates and approval policy                                                                                                                                                                                 |
| `docs/roadmap.md`, `docs/reviews/`          | Roadmap and project reviews                                                                                                                                                                                        |
| `docs/source/`                              | Sphinx documentation site                                                                                                                                                                                          |

Architecture overview: [docs/architecture/overview.md](docs/architecture/overview.md).

## Environment and commands (verified)

- The code needs **Python 3.11 or newer** (see ADR-0003) and `uv`.
- Setup: `make setup` synchronizes all locked dependency groups.
- Python-only gates: `make check` runs `make test`, `make lint` and `make specs-check`.
  Tests use pytest with an 80% coverage floor. For a single test file, run
  `uv run pytest src/tests/unit/test_lcli.py -q`. The [testing guide](docs/development/testing.md)
  covers the test layout, shared fixtures, markers, snapshots and testing CLIs safely.
- Lint, types and security: `make lint` runs Ruff, mypy and Bandit on `src/` and `tools/`,
  and import-linter with the layer contracts in `pyproject.toml`.
- Formatting: `make format`. Build Python distributions with `make build`.
- Optional Docker checks require Docker Engine and Buildx: `make docker-build`,
  `make docker-test IMAGE=flex-cli:local` and `make docker-package`.
- Optional Jenkins contract tests: `make jenkins-check` (Docker required; no Jenkins controller).
- See the [container guide](docs/development/containers.md), [Jenkins
  guide](docs/development/jenkins.md) and [release guide](docs/development/releasing.md) for
  packaging and publishing details.
- Workflow validation: install the official actionlint 1.7.12 binary for your platform,
  verify its published checksum or GitHub artifact attestation, and confirm
  `actionlint -version` reports `1.7.12`; run `actionlint` to check the workflows.
- Specs: `make specs-check`, `make specs-list`, `make specs-next [PLAN=PLAN-NNNN]`,
  `make specs-show ID=<id>`, `make specs-task ID=<TASK-ID> STATUS=<status> [REASON="..."]`.
- Run the CLIs from source with `uv run lcli ...` or `uv run flex-cli ...`.
  **Running `flex-cli` without `--help` or `-handler` starts an interactive bash session**, so
  don't run it in non-interactive agent shells.
- The CLIs write to the home directory (`~/.config/.lcli/`, `~/.flex-cli/log/`). In tests and
  manual checks, point `HOME` at a temporary directory.

## Known baseline issues

The [initial baseline review](docs/reviews/2026-11-28-baseline-review.md) is historical. Its
optional Ansible startup finding was fixed in PLAN-0001-T02; use current approved task statuses
to determine whether any historical finding remains open.

## Coding conventions

- Format with `make format` (Black at 88 columns and isort with `--profile=black` default spacing).
- Type-hint new and changed functions and keep mypy clean.
- In the layers (`flex_cli.core`, `commands`, `plugins`, `shell` and `ui`), import other
  `flex_cli` modules relatively (`from .paths import ensure_dir`). mypy names the files
  below `src/` `src.flex_cli...`, so it types the names of an absolute `flex_cli` import
  as `Any`, out of reach of its strict checks. `src/tests/unit/core/test_layer_rules.py`
  enforces this; tests keep their absolute imports.
- In the legacy packages (`lcli`, `flex_framework`, `flex_ansible` and the `flex_cli`
  application, `etc` and `handler` packages), framework errors derive from
  `flex_framework.exceptions.FlexException` (with `error_code` and `exit_code`), `lcli` errors
  derive from `lcli.exceptions.LcliException`, and dependency injection uses pinject
  constructor injection with `@pinject.annotate_arg(...)` bindings (for example
  `flex_framework.config.deployment`).
- In the layers, errors derive from `flex_cli.core.errors.FlexCliError`, each class with its
  exit code; objects are wired explicitly, without pinject
  ([ADR-0007](docs/architecture/decisions/ADR-0007-explicit-composition-root.md)); processes
  start only through `flex_cli.core.process` (`run`, `run_shell` and `quote`); and nothing
  imports the legacy packages (the import-linter contracts in `pyproject.toml`).
- Pass argument lists to subprocesses. If a shell is unavoidable, quote every interpolated value
  with `shlex.quote`. Never use `os.system`. Propagate exit codes.
- Write new tests in pytest style, following the [testing guide](docs/development/testing.md).
  Isolate `HOME`, cwd, environment and `sys.argv` with the shared fixtures in
  `src/tests/conftest.py` (`isolated_home`, `argv`) or `tmp_path` and `monkeypatch`. No network
  access. Every bug fix needs a regression test that fails without the fix.
- Comment only where the code needs clarification.

## Definition of Done (every task)

- [ ] Every acceptance criterion is met and was verified by running the command it names.
- [ ] New or changed behavior is covered by tests that fail without the change.
- [ ] `make test` and `make specs-check` pass, and `make lint` passes (before PLAN-0001-T01 is
      done: no new lint failures).
- [ ] User-facing changes are documented (README.md or docs).
- [ ] The task is marked done via `make specs-task`, with focused commits titled
      `<TASK-ID>: <title>` on `plan/<plan-id>`. Tests passed after each implementation commit.
- [ ] The summary lists the verification evidence and any follow-ups.
