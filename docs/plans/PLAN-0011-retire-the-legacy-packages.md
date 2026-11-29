---
id: PLAN-0011
title: Retire the legacy packages
status: approved
owner: georgebabarus
created: 2026-11-29
updated: 2026-11-29
adrs: [ADR-0005, ADR-0006, ADR-0007, ADR-0008, ADR-0009, ADR-0010]
depends_on: [PLAN-0009, PLAN-0010]
approval:
  by: georgebabarus
  date: 2026-11-29
  digest: "sha256:79a3c67bd1df1ac4e18b08b15201bdbd9998658eb8e1ed360cef94c848ca0fab"
---

# PLAN-0011: Retire the legacy packages

## Context

After PLAN-0009 and PLAN-0010, `flex-cli`, `lcli` and `fcli` all run the new layers. The legacy
implementation is no longer reached by the programs: the Fire and `cmd` modes, builders,
configuration, cache and input in `src/lcli/`, the pinject framework in `src/flex_framework/`,
the handlers and bootstrap in `src/flex_cli/application/`, `etc/` and `handler/`, and the old
Ansible wrapper. It still matters in two ways:

- users' Python code may import it: tools that subclass `lcli.tools.BaseTool` (F-16), and
  executables built like the examples in `bin/stack/` and `bin/debug/` (F-37 and F-38, dropped
  by D-02 in
  [ADR-0009](../architecture/decisions/ADR-0009-functional-baseline-for-the-architecture-consolidation.md));
- its dependencies fire, pinject and blessings are still installed (R-19), and its misspelled
  module names still exist (R-18).

[ADR-0005](../architecture/decisions/ADR-0005-single-product-layered-architecture.md) rule 5
keeps old import paths working through shims for one minor release, and
[ADR-0008](../architecture/decisions/ADR-0008-xdg-filesystem-layout.md) rule 4 asks for
`flex-cli doctor --migrate`.

## Goals

- fire, pinject and blessings are no longer dependencies.
- Only the shim modules listed in T01 remain in `lcli`, `flex_framework` and
  `flex_cli.application`, `flex_cli.etc` and `flex_cli.handler`; each emits a
  `DeprecationWarning` that names its replacement.
- import-linter contracts and the import side-effect check cover every module under `src/`.
- `src/` contains no `shell=True`, `os.system`, `os.popen` or `pydoc.locate`.
- `flex-cli doctor --migrate` moves the legacy locations without changing behavior.
- Coverage stays at or above the floor in the `Makefile`.
- The architecture overview, the README and the migration guide describe the new structure.

## Non-goals

- Removing the shims, which happens in the following minor release through its own plan.
- The documentation site of Phase 5.
- New features.

## Approach

Shims are thin: they translate the old API to the new modules and contain no logic of their
own beyond that translation. Deleting the legacy implementation also deletes the PLAN-0003
tests that exercise its internals; each deleted test file is checked first against the contract
suite and the new unit tests, and the commit message lists where each behavior is now covered.

## Tasks

### PLAN-0011-T01: Keep the public Python entry points as deprecation shims

```yaml
status: todo
depends_on: []
agent: implementer
```

Turn these modules into shims that emit a `DeprecationWarning` once, naming the replacement and
saying that the module will be removed in the next minor release:

| Module | Keeps working |
| --- | --- |
| `lcli` | `__version__` (from `flex_cli.__version__`) and `EXECUTABLE_NAME` |
| `lcli.__main__` | `main()`, through `flex_cli.ui.cli.main` |
| `lcli.tools`, `lcli.tools.base` | `BaseTool` and `ToolsException`, from `flex_cli.commands.tools.base` |
| `lcli.tools.git`, `lcli.tools.helper` | `Git`, `Helper` and `version`, from `flex_cli.commands.tools` |
| `flex_cli.application` | `ApplicationBootstrap.create_with_file_name(file, params)`, `create_application(...)` and `run(...)`, and `SimpleApplicationRuner(file, handler, params).run()`, for the built-in handlers: `ShellProxy` runs `run_proxy` with the script's file name as the executable, `StandaloneExecutable` re-runs `$FLEX_CLI_EXE` as F-37 describes and returns the child's exit code (C-14), and `BashEmulator` runs `run_session` |
| `flex_cli.etc`, `flex_cli.etc.config` | `extend_env_variables` and `params` |
| `flex_cli.handler.bash`, `.shell_proxy`, `.standalone_executable` | The handler classes, as markers for the shims above |
| `flex_framework.shell.proxy` | `SimpleShellProxy`, subclassable: `env`, `get_global_command_arguments()`, `get_arguments()` and `execute(command, cwd=None, append_arguments=True)`, which runs `run_shell(command + ' "$@"', args=[*global arguments, *arguments])` |
| `flex_framework.application` | `ApplicationBootstrap.create(name, params)`, `create_application(cls)` (instantiates the class without dependency injection) and `run(application)` (calls `launch()` and exits with the response's code) |
| `flex_framework.api.application` | `ApplicationInterface` |
| `flex_framework.console.otput` | `CliResponse` |

A custom handler class passed to these shims exits 2 with the D-02 hint. Tests in
`src/tests/integration/test_legacy_shims.py` run copies of `bin/stack/bash`, `bin/stack/php`,
`bin/stack/git` and `bin/stack/docker-compose` against fake executables, and a format-1 `lcli`
tool that subclasses `lcli.tools.BaseTool`.

**Acceptance criteria**

- [ ] `uv run pytest src/tests/integration/test_legacy_shims.py -q` passes, and each shim
      emits exactly one `DeprecationWarning` (checked with `pytest.warns`).
- [ ] The D-02 section of `docs/user/migrating-from-0.3.md` lists every shim with its
      replacement.

### PLAN-0011-T02: Remove the legacy implementation and its dependencies

```yaml
status: todo
depends_on: [PLAN-0011-T01]
agent: implementer
```

- Delete everything in `src/lcli/`, `src/flex_framework/`, `src/flex_cli/application/`,
  `src/flex_cli/etc/`, `src/flex_cli/handler/` and `src/flex_ansible/command/` that isn't a T01
  shim. Move `src/lcli/config/samples/` to `docs/examples/` (D-05). Delete `bin/`: the
  `debug/` and `stack/` examples, whose patterns the shim tests cover, and the unreferenced
  `print_version.py`.
- Delete the tests that only exercise deleted internals, after checking each one against the
  contract suite and the new unit tests, and remove `src/tests/contract/adapters/legacy.py`.
  List in the commit message where each deleted test's behavior is covered now.
- Remove `fire`, `pinject` and `blessings` from `pyproject.toml` and update `uv.lock`.
- This task is mostly deletions; the changed lines that aren't deletions stay under 400.

**Acceptance criteria**

- [ ] `grep -E '^name = "(fire|pinject|blessings)"' uv.lock` prints nothing.
- [ ] `git grep -nE "shell=True|os\.system|os\.popen|pydoc" -- src ':!src/tests'` prints
      nothing.
- [ ] `make test` passes with the coverage floor of the `Makefile`.

### PLAN-0011-T03: Migrate the legacy locations

```yaml
status: todo
depends_on: [PLAN-0011-T02]
agent: implementer
```

`flex-cli doctor --migrate [--dry-run]` in `src/flex_cli/ui/builtins/doctor.py`, with the moves
in `src/flex_cli/core/migrate.py`:

- `~/.config/.lcli/` moves to `$XDG_CONFIG_HOME/flex-cli/legacy-lcli/`, and `legacy-lcli` is
  added to `include:` of the user's `config.yaml` (created with `version: 2` when missing).
  Includes merge right before the including directory, so the old order is kept. Its `cache/`
  is deleted, and its `log/` moves to `$XDG_STATE_HOME/flex-cli/log/legacy/`.
- `./.lcli/` moves to `./.flex-cli/config/legacy-lcli/`, included the same way, and the command
  prints the `flex-cli trust` hint when the directory contains Python code.
- `~/.flex-cli/log/` moves to `$XDG_STATE_HOME/flex-cli/log/legacy/`.
- Every action is printed; `--dry-run` only prints. A target that already exists stops the
  migration with a message. Running it twice is safe.

**Acceptance criteria**

- [ ] `uv run pytest src/tests/integration/test_migrate.py -q` passes, including a test that
      loads the same configuration before and after the migration and gets the same command
      tree and settings.
- [ ] After the migration, no deprecation warning about locations is printed.

### PLAN-0011-T04: Enforce the architecture on every module

```yaml
status: todo
depends_on: [PLAN-0011-T02]
agent: implementer
```

- import-linter: add contracts so that the five layers import no shim module, and the shims
  import only `flex_cli` modules.
- Extend the import side-effect check of PLAN-0005-T05 to every module under `src/`, shims
  included (their deprecation warnings are expected, not writes).
- Run the scanner of PLAN-0005-T04 on all of `src/`, with `flex_cli/core/process.py` as the only
  exception, and add `pydoc` to the forbidden names.
- Measure coverage on every Python version of the CI matrix and raise `COVERAGE_PERCENTAGE` in
  the `Makefile` to the lowest total, rounded down, if that is higher than today's floor
  (`docs/development/testing.md`).

**Acceptance criteria**

- [ ] `uv run lint-imports` reports every contract kept.
- [ ] `uv run pytest src/tests/unit/core/test_import_side_effects.py
      src/tests/unit/core/test_layer_rules.py -q` passes and covers every module under `src/`.
- [ ] `make test` and `make lint` pass.

### PLAN-0011-T05: Document the new structure

```yaml
status: todo
depends_on: [PLAN-0011-T03, PLAN-0011-T04]
agent: implementer
```

- `docs/architecture/overview.md`: rewrite sections 2 to 6 for the new structure (the layers and
  their modules; the flows of the command line, interactive mode, the shell session,
  configuration loading and plugins; the filesystem footprint), and mark the decisions of
  section 7 as implemented.
- README: a "Configuration" section (layers, a format-2 example, includes, directory plugins,
  trust, aliases) and links to `docs/user/automation.md` and the migration guide.
- `docs/user/migrating-from-0.3.md`: complete it with C-01, C-21, D-01, D-02 and D-05 and with
  `flex-cli doctor --migrate`.
- `docs/examples/`: the moved samples, a format-2 project, a directory plugin and a package
  plugin.
- `AGENTS.md`: the repository map shows the layers and marks the legacy packages as shims.
- `docs/source/architecture/configuration.rst` and `cache.rst`: a note at the top that the
  described design was superseded by ADR-0010 (R-38).

**Acceptance criteria**

- [ ] Every C-NN and D-NN of ADR-0009 has an entry with an example in
      `docs/user/migrating-from-0.3.md` (a test in `src/tests/contract/test_inventory.py`
      checks the ids).
- [ ] `make docs` builds without new warnings, and `make specs-check` passes.

## Validation

1. `make test`, `make lint` and `make specs-check` pass, and the contract suite is green with no
   expected failure left.
2. `uv run lint-imports` reports every contract kept, for every package under `src/`.
3. A legacy setup with `~/.config/.lcli/commands.yml`, `./.lcli/` and `~/.flex-cli/log/`
   migrates with `flex-cli doctor --migrate`, and `lcli --help` lists the same commands before
   and after.

## Risks

- **Deleting characterization tests loses coverage of a behavior.** Each deleted test is
  checked against the contract suite first, and the commit message records where each behavior
  is covered.
- **Users' code relies on modules that aren't shimmed.** The shim list covers the patterns in
  `bin/`, the documented `BaseTool` tools and the documented examples; other imports fail with
  an `ImportError`, which the migration guide explains.
- **The migration moves user files.** `--dry-run`, refusal to overwrite and the printed list of
  actions keep it reviewable and reversible.
