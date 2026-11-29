---
id: PLAN-0003
title: Build a test safety net
status: approved
owner: georgebabarus
created: 2026-11-28
updated: 2026-11-29
adrs: []
depends_on: [PLAN-0001]
approval:
  by: georgebabarus
  date: 2026-11-29
  digest: "sha256:8f47e1aba370ffa52f6054e9dcca8cc5a96da5322040721d136f53bf36b3b1ee"
---

# PLAN-0003: Build a test safety net

## Context

Phase 4 of the roadmap (ADR-0005 to ADR-0008) restructures the code base. Agents can only do that
safely when tests pin down today's behavior. Today there are a handful of tests and coverage is
about 12% (R-20). PLAN-0001 adds smoke tests and a coverage floor. This plan adds
**characterization tests**: tests that record current behavior, including its quirks, so a
refactoring that changes behavior is caught, and a deliberate change becomes a visible test
update.

## Goals

- Unit tests for the configuration layers, the command DSL, handler routing and the shell
  emulator's environment handling.
- Characterization tests for Fire-mode command trees and interactive-mode navigation.
- Total coverage of at least 60%, and at least 80% for `flex_framework.config` and `lcli.config`.
  The floor in the Makefile is raised accordingly.
- A short testing guide for humans and agents.

## Non-goals

- Fixing behavior the tests reveal. Record each finding as a follow-up plan instead (the planner
  agent drafts it).
- End-to-end tests against real Docker or Ansible.
- Moving tests out of `src/tests`. That happens with the package restructuring in Phase 4.

## Approach

Test the public behavior of each module through its existing interfaces, without changing
production code. A refactoring that's needed only to make code testable is out of scope: block the
task and report it.

- Shared fixtures isolate `HOME`, the cwd, environment variables, `sys.argv`, the `Input`
  singleton and the pinject object graph.
- Snapshot ("golden") files under `src/tests/fixtures/` record Fire help output and command
  trees. Regenerating them is an explicit, reviewed step.

## Tasks

### PLAN-0003-T01: Add shared test fixtures and markers

```yaml
status: done
depends_on: []
agent: implementer
```

- Add `src/tests/conftest.py` with fixtures:
  - `isolated_home` (`HOME`, `XDG_*` and the cwd in `tmp_path`);
  - `argv` (sets `sys.argv`);
  - `reset_singletons` (the `Input` instance, `ObjectManagerFactory.object_manager` and
    `api.factory.Factory.object_manager`).
- Register the pytest markers `unit`, `integration` and `shell` in `pyproject.toml`, and make
  `--strict-markers` the default.

**Acceptance criteria**

- [ ] A test using `isolated_home` that runs `python -m lcli -- --help` leaves the real home
      directory untouched. Check by comparing modification times of `~/.config/.lcli` and
      `~/.flex-cli`, or their absence, before and after.
- [ ] Running the tests in random order (`-p random_order` or `pytest-randomly`) passes twice in a
      row.

### PLAN-0003-T02: Characterize the configuration layer

```yaml
status: done
depends_on: [PLAN-0003-T01]
agent: implementer
```

- Test `flex_framework.config`: `Config.get` path handling and defaults, `overwrite`,
  `dict_merge` and list merging, `Deployment` and `DiConfig` properties, `YamlConfigReader` (a
  missing file, required files, schema errors with paths) and
  `ConfigDirectories.get_available_directories`.

**Acceptance criteria**

- [ ] Coverage of `flex_framework.config` is at least 80%.
- [ ] Every error path raises the documented exception type with its `error_code`.

### PLAN-0003-T03: Characterize the lcli command DSL and samples

```yaml
status: todo
depends_on: [PLAN-0003-T01]
agent: implementer
```

- Test `lcli.config`:
  - `CommandCollection` path resolution (`get_command_by_path`, `get_first_level_commands`);
  - parameters, choices and `choices_cmd`;
  - wrappers;
  - `CommandsConfig` availability filters.
- Validate every file in `src/lcli/config/samples/commands/` against
  `src/lcli/config/schema/commands.json`.

**Acceptance criteria**

- [ ] Coverage of `lcli.config` is at least 80%.
- [ ] Every sample config is validated by a parametrized test. A sample that is invalid today is
      marked `xfail`, with the validation error recorded as the reason.

### PLAN-0003-T04: Snapshot Fire-mode command trees and help output

```yaml
status: todo
depends_on: [PLAN-0003-T03]
agent: implementer
```

- For three representative configs (the built-in defaults, `gitw.yml` and a wrapper with
  parameters), snapshot the `ManualWrapper` tree that `Fire.get_available_commands` builds and the
  `lcli -- --help` output, as golden files.
- Add a documented way to regenerate the snapshots (for example `UPDATE_SNAPSHOTS=1 make test`).

**Acceptance criteria**

- [ ] The snapshot tests pass, and fail when a command description in a fixture config changes.
- [ ] The regeneration procedure is in `docs/development/testing.md`.

### PLAN-0003-T05: Test interactive-mode navigation

```yaml
status: todo
depends_on: [PLAN-0003-T03]
agent: implementer
```

- Drive `LcliPrompt` with `onecmd` and scripted input. Cover the shortcuts (`/`, `<`, `//`, `///`,
  `z`, `?`, `q`), command-path changes, completion candidates (`complete_change_command`,
  `completenames`) and the empty-line behavior, with the command runners stubbed.

**Acceptance criteria**

- [ ] Each shortcut has at least one test asserting the resulting prompt or command path.
- [ ] No test starts a real subprocess (the runner stub asserts this).

### PLAN-0003-T06: Test handler routing and bootstrap error mapping

```yaml
status: todo
depends_on: [PLAN-0003-T01]
agent: implementer
```

- Test `HandlerRouter.find` for a configured handler, the default handler, missing paths and
  invalid configuration.
- Test that `FlexCli.launch` maps exceptions to exit codes: `FlexException` subclasses to their
  `exit_code`, `UnexpectedException` to 255, anything else to 254.

**Acceptance criteria**

- [ ] Every branch of `HandlerRouter.find` and `FlexCli.launch` is covered.
- [ ] The tests construct the object graph from `flex_cli.etc.env.params` with `isolated_home`.

### PLAN-0003-T07: Test the shell emulator's environment handling

```yaml
status: todo
depends_on: [PLAN-0003-T01]
agent: implementer
```

- Test `BashEmulatorFlexAware`:
  - `read_environment_variables` (variables, quoting, overrides);
  - `get_env_files` for named environments;
  - `get_env_name` precedence;
  - `PATH` composition in `init_env_variables`;
  - proxy generation from `FLEX_BASH_PROXY_META`;
  - the reload loop on exit code 115, with `execute` stubbed.

**Acceptance criteria**

- [ ] Coverage of `flex_framework.shell` is at least 70%.
- [ ] No test starts an interactive shell. A guard fixture fails the test if one is started.

### PLAN-0003-T08: Raise the coverage floor and document testing

```yaml
status: todo
depends_on: [PLAN-0003-T02, PLAN-0003-T04, PLAN-0003-T05, PLAN-0003-T06, PLAN-0003-T07]
agent: implementer
```

- Raise `COVERAGE_PERCENTAGE` (or `fail_under`, after PLAN-0002) to the measured total, rounded
  down, and at least 60.
- Write `docs/development/testing.md`: the test layout, fixtures, markers, snapshots, how to test
  CLIs and shell scripts safely, and the rule that bug fixes need a regression test.

**Acceptance criteria**

- [ ] `make test` enforces a floor of at least 60%, and the measured total meets it.
- [ ] `docs/development/testing.md` exists, and `AGENTS.md` links to it.

## Validation

1. `make test` passes three times in a row in random order, with total coverage of at least 60%.
2. A deliberate behavior change, such as changing a help string in a fixture config, makes a
   characterization test fail.
3. The findings the tests reveal are listed in the final report and turned into draft plans.

## Risks

- **Characterization tests freeze bugs.** That's intended: fixes become explicit test updates in
  their own plans.
- **Snapshot churn.** Keep snapshots small and deterministic (sorted keys, no timestamps or
  absolute paths).
- **Global state makes tests order-dependent.** The T01 fixtures and random-order runs catch it.
