---
id: PLAN-0005
title: Build the core layer
status: approved
owner: georgebabarus
created: 2026-11-29
updated: 2026-11-29
adrs: [ADR-0005, ADR-0006, ADR-0007, ADR-0008]
depends_on: [PLAN-0004]
approval:
  by: georgebabarus
  date: 2026-11-29
  digest: "sha256:cb5d13e0f15ed7ec102c269a4f14345c7bb18964b30dc29db8dafa879f480e24"
---

# PLAN-0005: Build the core layer

## Context

[ADR-0005](../architecture/decisions/ADR-0005-single-product-layered-architecture.md) organizes
the code in five layers inside `flex_cli`, with `flex_cli.core` at the bottom. Today the
foundations that the core layer should own are scattered and partly unsafe:

- **Paths** are computed in four places with four conventions (R-17):
  `src/lcli/app.py`, `src/flex_framework/logger.py`,
  `src/flex_framework/application/__init__.py` (`process_arguments`), and
  `BashEmulatorFlexAware.Const.FLEX_BASH_PROXY_DIR` in `src/flex_framework/shell/bash.py`,
  which reads the cwd at import time (R-16).
- **Errors** have three hierarchies with different exit-code conventions
  (`flex_framework.api.exception.FlexExceptionInterface`, `lcli.exceptions`,
  `lcli.command.exceptions`), and several exit codes are dropped (R-35 in
  [ADR-0009](../architecture/decisions/ADR-0009-functional-baseline-for-the-architecture-consolidation.md)).
- **Logging** opens files while the pinject graph is built (`src/flex_framework/logger.py`,
  R-16), and `lcli` creates its log directory on start (`App.get_log_file`).
- **Processes** are started directly with `subprocess` in eight modules, with `shell=True` in
  `src/lcli/command/subprocess.py` and `src/flex_framework/shell/proxy.py` (R-07, ADR-0006).

`src/flex_cli/` also holds two empty, unused packages, `command/` and `config/`, which would be
confused with the new `flex_cli.commands` layer and the configuration code.

## Goals

- The packages `flex_cli.core`, `flex_cli.commands`, `flex_cli.plugins`, `flex_cli.shell` and
  `flex_cli.ui` exist, and import-linter contracts for ADR-0005's dependency rules run in
  `make lint` and pass.
- `flex_cli.core` provides paths (ADR-0008), errors with exit codes, lazy logging and the
  process runner (ADR-0006), with at least 90% line coverage.
- Importing any module of the new layers writes nothing to disk and doesn't change `sys.path`.
- In the new layers, only `flex_cli/core/process.py` starts processes.
- The contract suite of PLAN-0004 passes unchanged.

## Non-goals

- Migrating the legacy call sites. They are replaced when their area moves: the command runners
  in PLAN-0008 and the shell layer in PLAN-0010.
- Configuration loading and typed settings (PLAN-0006).
- Removing pinject or the legacy packages (PLAN-0011).

## Approach

New modules target Python 3.11, are fully typed and are checked by mypy in strict mode, like
`tools.specctl` today. The legacy packages stay untouched; the contracts apply to the new
layers only, until PLAN-0011 makes them strict for everything.

```text
src/flex_cli/
  core/       paths.py, errors.py, logging.py, process.py
  commands/   (PLAN-0006)
  plugins/    (PLAN-0007)
  shell/      (PLAN-0010)
  ui/         (PLAN-0008)
```

import-linter contracts in `pyproject.toml`:

| Contract | Rule |
| --- | --- |
| Layers | `flex_cli.ui` above `flex_cli.commands` and `flex_cli.shell` (independent of each other), above `flex_cli.plugins`, above `flex_cli.core` |
| Shell | `flex_cli.shell` doesn't import `flex_cli.plugins` |
| Legacy | The five layers don't import `lcli`, `flex_framework`, `flex_ansible`, `flex_cli.application`, `flex_cli.etc` or `flex_cli.handler` |
| UI libraries | `core`, `commands`, `plugins` and `shell` don't import `click`, `prompt_toolkit`, `rich` or `pyfiglet` ([ADR-0012](../architecture/decisions/ADR-0012-terminal-interface-on-click-prompt-toolkit-and-rich.md)) |
| Removed libraries | The five layers don't import `fire`, `blessings` or `pinject` |

## Tasks

### PLAN-0005-T01: Create the layer packages and enforce their import contracts

```yaml
status: done
depends_on: []
agent: implementer
```

- Delete the empty packages `src/flex_cli/command/` (with `wrapper/`) and `src/flex_cli/config/`
  after checking with `git grep -nE "flex_cli\.(command|config)\b"` that nothing imports them.
- Create `src/flex_cli/core/__init__.py`, `commands/__init__.py`, `plugins/__init__.py`,
  `shell/__init__.py` and `ui/__init__.py`. Each has a module docstring stating the layer's
  responsibility from ADR-0005 and nothing else.
- Make `src/flex_cli/__init__.py` read `__version__` with `importlib.metadata.version("flex-cli")`
  ([ADR-0004](../architecture/decisions/ADR-0004-packaging-and-toolchain.md)) instead of
  importing `lcli`, so that the new layers don't depend on `lcli` through the root package
  (import-linter also follows indirect imports). `src/tests/unit/test_package_version.py` keeps
  passing.
- Add `import-linter>=2.1,<3` to the `dev` dependency group and the five contracts of the
  Approach to `[tool.importlinter]` in `pyproject.toml` (`root_packages` `flex_cli`, `lcli`,
  `flex_framework` and `flex_ansible`; `include_external_packages = true`).
- Run `uv run lint-imports` in the Makefile's `lint` target, after ruff.
- Add a strict mypy override for `flex_cli.core.*`, `flex_cli.commands.*`, `flex_cli.plugins.*`,
  `flex_cli.shell.*` and `flex_cli.ui.*`, with the options used for `tools.specctl`.
- Add the five packages to the repository map in `AGENTS.md`.

**Acceptance criteria**

- [ ] `uv run lint-imports` exits 0 and reports five contracts kept.
- [ ] With a temporary `import click` in `src/flex_cli/core/__init__.py`, `uv run lint-imports`
      exits non-zero and names the broken contract (then revert it).
- [ ] `git ls-files src/flex_cli/command src/flex_cli/config` prints nothing, and
      `git grep -n "lcli" -- src/flex_cli/__init__.py` prints nothing.
- [ ] `make lint` and `make test` pass.

### PLAN-0005-T02: Compute every location in flex_cli.core.paths

```yaml
status: todo
depends_on: [PLAN-0005-T01]
agent: implementer
```

Implement [ADR-0008](../architecture/decisions/ADR-0008-xdg-filesystem-layout.md) and the
directory part of [ADR-0010](../architecture/decisions/ADR-0010-layered-configuration-and-plugins.md)
rule 2 in `src/flex_cli/core/paths.py`:

- A frozen dataclass `Paths` with `home`, `cwd`, `user_config`, `user_cache`, `user_state`,
  `log_dir`, `config_cache_dir`, `trust_file`, `history_dir`, `system_config` (lowest priority
  first), `project_dirs` (each `<dir>/.flex-cli/config` from the outermost to the innermost),
  `project_root` (the nearest directory containing `.flex-cli/config`, or `None`),
  `project_cache`, `legacy_user_config` (`~/.config/.lcli`), `legacy_project_config`
  (`<cwd>/.lcli`) and `legacy_log_dir` (`~/.flex-cli/log`).
- `resolve_paths(environ: Mapping[str, str], cwd: Path, *, platform: str = sys.platform) ->
  Paths`. Follow the XDG Base Directory rules: empty or relative values are ignored. The project
  walk never includes `$HOME` or its ancestors. On Windows, use `platformdirs` for the user
  directories. Resolving creates nothing.
- `ensure_dir(path: Path) -> Path` for writers that need a directory.
- Add `platformdirs>=4,<5` to the runtime dependencies.
- Tests in `src/tests/unit/core/test_paths.py`: `XDG_*` set, unset, empty and relative; `HOME`
  overridden; nested project directories; a cwd outside the home directory walking up to `/`;
  a cwd equal to `$HOME` (no project directories); a legacy `~/.flex-cli/` directory never
  counted as a project; the Windows branch with a fake `platformdirs`.

**Acceptance criteria**

- [ ] `uv run pytest src/tests/unit/core/test_paths.py -q` passes, and a test asserts that
      `resolve_paths` creates no file or directory.
- [ ] `uv run pytest src/tests/unit/core --cov=src/flex_cli/core/paths.py
      --cov-report=term-missing` reports at least 95%.

### PLAN-0005-T03: Add the error hierarchy and lazy logging

```yaml
status: done
depends_on: [PLAN-0005-T01]
agent: implementer
```

- `src/flex_cli/core/errors.py`:
  - `FlexCliError(Exception)` with `exit_code = 1` and an optional `hint`;
  - `UsageError` (2); `ConfigurationError` (2) with `file`, `line` and `key_path`, formatted
    as `<file>:<line>: <key path>: <message>`; `NotTrustedError` (2) with `directory` and the
    hint `flex-cli trust <directory>`; `CommandFailed` (the child's exit code);
    `CommandNotFound` (127); `Interrupted` (130);
  - `exit_code_for(error: BaseException) -> int`: `KeyboardInterrupt` gives 130, a
    `FlexCliError` its `exit_code`, `SystemExit` its code, anything else 1.
- `src/flex_cli/core/logging.py`:
  - `configure_logging(level: int, log_dir: Path) -> None` attaches one handler to the
    `flex_cli` logger. The handler creates `log_dir` and opens `flex-cli.log` only when the
    first record is written (a `logging.FileHandler` subclass with `delay=True`). Keep today's
    format: `%(asctime)s %(levelname)-8s %(name)s: %(message)s` with `%Y-%m-%d %H:%M:%S`.
  - `level_for(verbose: bool, debug: bool) -> int` returns `ERROR`, `INFO` or `DEBUG` (the
    meaning of `-v` and `-d` in F-22).
  - Configuring twice keeps one handler; `reset_logging()` restores the initial state for tests.

**Acceptance criteria**

- [ ] Tests in `src/tests/unit/core/test_errors.py` cover the exit code of every class and of
      `exit_code_for`.
- [ ] Tests in `src/tests/unit/core/test_logging.py` show that `configure_logging` creates
      nothing until a record is logged, that the record lands in `<log_dir>/flex-cli.log`,
      and that configuring twice adds one handler.

### PLAN-0005-T04: Add the process runner

```yaml
status: done
depends_on: [PLAN-0005-T03]
agent: implementer
```

Implement [ADR-0006](../architecture/decisions/ADR-0006-safe-process-execution.md) in
`src/flex_cli/core/process.py`:

- `ProcessResult(returncode: int, stdout: str | None, stderr: str | None)`, frozen.
- `run(argv, *, cwd=None, env=None, capture=False, input=None, timeout=None) ->
  ProcessResult`. Never uses a shell. Text is UTF-8 with `errors="replace"`. A missing
  executable raises `CommandNotFound`. On `KeyboardInterrupt`, wait for the child to exit, then
  raise `Interrupted`.
- `run_shell(script, *, args=(), shell="sh", name="flex-cli", **options)` runs
  `[shell, "-c", script, name, *args]` through `run`, so runtime arguments are the script's
  positional parameters.
- `quote(value: str) -> str`, the single place that wraps `shlex.quote`.
- Exactly one `subprocess.Popen` call, with a `# nosec B603` comment that gives the reason.
- `src/tests/unit/core/test_layer_rules.py`: a scanner (with `ast`) that reports `import
  subprocess`, `os.system`, `os.popen` and `shell=True` in a source tree, applied to the five
  layers with `core/process.py` as the only allowed exception. Unit-test the scanner on a
  temporary tree.
- Tests in `src/tests/unit/core/test_process.py`: arguments with spaces, quotes, `$HOME`, `;`
  and backticks reach the child literally (the child prints `json.dumps(sys.argv[1:])`);
  `run_shell` passes arguments as `"$@"` without splicing them into the script; exit codes 0
  and 3; captured output; a missing executable; an interrupted wait (simulated by making
  `Popen.wait` raise `KeyboardInterrupt` once).

**Acceptance criteria**

- [ ] `uv run pytest src/tests/unit/core -q` passes.
- [ ] `uv run bandit -r src/flex_cli -c pyproject.toml` reports no issues.
- [ ] `git grep -n "subprocess" -- src/flex_cli/core src/flex_cli/commands src/flex_cli/plugins
      src/flex_cli/shell src/flex_cli/ui` lists only `src/flex_cli/core/process.py`.

### PLAN-0005-T05: Guard the new layers against import-time side effects

```yaml
status: todo
depends_on: [PLAN-0005-T02, PLAN-0005-T04]
agent: implementer
```

- Add `src/tests/unit/core/test_import_side_effects.py`. It starts `sys.executable` with `HOME`,
  every `XDG_*` variable and the cwd inside `tmp_path`, imports every module of the five layers
  (found with `pkgutil.walk_packages`), and prints `sys.path` before and after. The test
  asserts that nothing was created in `tmp_path` and that `sys.path` didn't change.
- Factor the check into a helper that takes the package names, and unit-test it with a
  temporary package that creates a directory when imported. PLAN-0011 extends the list to every
  module.

**Acceptance criteria**

- [ ] `uv run pytest src/tests/unit/core/test_import_side_effects.py -q` passes.
- [ ] The helper's unit test shows that a module creating a directory at import time makes the
      check fail and name the created path.

## Validation

1. `make lint` (including `lint-imports`) and `make test` pass, and the contract suite of
   PLAN-0004 passes unchanged.
2. `uv run pytest src/tests/unit/core --cov=src/flex_cli/core --cov-report=term-missing`
   reports at least 90%.
3. The new layers contain no `subprocess` use outside `flex_cli/core/process.py`.

## Risks

- **import-linter syntax changes between versions.** Pin the major version, and keep the
  contracts in `pyproject.toml` simple.
- **Two worlds for a while.** The legacy packages keep their own paths, errors and process
  calls until their areas move. The contract suite guards behavior, and the import contracts
  stop new code from depending on legacy code.
- **XDG on macOS surprises users who expect `~/Library`.** ADR-0008 decided this; `flex-cli
  config paths` (PLAN-0008) shows every location.
