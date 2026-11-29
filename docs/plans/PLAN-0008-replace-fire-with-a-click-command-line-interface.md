---
id: PLAN-0008
title: Replace Fire with a Click command-line interface
status: approved
owner: georgebabarus
created: 2026-11-29
updated: 2026-11-29
adrs: [ADR-0005, ADR-0006, ADR-0007, ADR-0009, ADR-0010, ADR-0011, ADR-0012]
depends_on: [PLAN-0007]
approval:
  by: georgebabarus
  date: 2026-11-29
  digest: "sha256:da727c919cdec57ef15dc1ae44432c98b1ce7f3565f796a4b14d9d1a70f472ef"
---

# PLAN-0008: Replace Fire with a Click command-line interface

## Context

`lcli` and `fcli` run on Fire (`src/lcli/app_mode/fire.py`, `src/lcli/__main__.py`): Fire
builds the command line from runtime objects created by the builders in
`src/lcli/command/builders.py` and `src/lcli/command/wrappers.py`. Commands run through
`CommandRunner` with `shell=True` (`src/lcli/command/subprocess.py`), parameters are asked in
full-screen dialogs (`src/lcli/input/prompt_toolkit.py`), and output is styled with blessings.
[ADR-0012](../architecture/decisions/ADR-0012-terminal-interface-on-click-prompt-toolkit-and-rich.md)
replaces this with Click, prompt_toolkit and rich behind one entry point, and
[ADR-0011](../architecture/decisions/ADR-0011-command-model-and-configuration-format-version-2.md)
defines how values are resolved and how Python objects are exposed.

PLAN-0006 and PLAN-0007 provide the configuration, the command tree, the plugins and the
runners. This plan builds the new command line on top of them and proves it with the contract
suite. The console scripts switch later, in PLAN-0009 (`lcli`, `fcli`, once interactive mode is
rebuilt) and PLAN-0010 (`flex-cli`, once the shell session moves).

## Goals

- `python -m flex_cli.ui` runs the new command line; with `FLEX_CLI_PROG_NAME=lcli` it behaves
  as `lcli`.
- The black-box contract tests for configuration and the command line pass against both
  implementations. For the new one, the targets of C-02 to C-13 pass.
- Python objects keep Fire's parsing and printing (F-16, C-09).
- The built-in management commands of ADR-0010 rule 8 exist (except `shell` and `proxy`, which
  come with PLAN-0010), and work while the configuration is invalid.
- `flex-cli completion bash`, `zsh` and `fish` produce working completion scripts.

## Non-goals

- Interactive mode, aliases and sequences (PLAN-0009).
- The shell session, the proxies and the `-handler` forms (PLAN-0010).
- Switching the console scripts and removing Fire (PLAN-0009 and PLAN-0011).

## Approach

```text
src/flex_cli/ui/
  __main__.py      python -m flex_cli.ui
  cli.py           main(): legacy argument forms, the Click root, exit codes
  app.py           build_app(): the composition root (ADR-0007)
  click_tree.py    lazy Click groups and commands built from the command tree
  run.py           from a Click call to an Invocation and a kind's runner
  prompts.py       prompt_toolkit prompts
  output.py        rich console, result printing, errors
  legacy_argv.py   ADR-0012 rule 4
  builtins/        version, help, config, cache, plugins, trust, completion, doctor, helper
src/flex_cli/commands/
  values.py        value resolution (ADR-0011 rule 8) and remembered values
  python_kind.py   the python kind (ADR-0011 rule 10)
  legacy_app.py    the application object for format-1 lcli tools
  tools/git.py, tools/helper.py
```

`main()` never raises: it maps every error with `exit_code_for` (PLAN-0005). The contract
suite's `cli` fixture gains an `implementation` parameter: `legacy` runs the console scripts,
`new` runs `python -m flex_cli.ui` with `FLEX_CLI_PROG_NAME` set to the program name. A test
that asserts the target of a deliberate change calls `cli.expect_change("C-NN")`, which adds a
strict xfail marker unless the implementation lists C-NN in its `IMPLEMENTS`. A test that pins
legacy behavior replaced by C-NN (the `# Changes with C-NN` tests of PLAN-0004) calls
`cli.legacy_until("C-NN")`, which skips it for implementations that list C-NN.

## Tasks

### PLAN-0008-T01: Build the composition root and the root command

```yaml
status: todo
depends_on: []
agent: implementer
```

- `src/flex_cli/ui/app.py`: `build_app(argv, environ, cwd, prog_name) -> App`. It constructs
  the paths, the trust store, the registry (built-in plugin, package plugins), the logging
  (`configure_logging(level_for(...))`) and the output, and loads the configuration lazily, once.
  No module-level state.
- `src/flex_cli/ui/cli.py`: `main(argv=None) -> int`. The program name comes from
  `FLEX_CLI_PROG_NAME`, else from `sys.argv[0]`. A Click root group has the global options of
  ADR-0012 rule 3. `--version` prints `flex-cli <version>` (C-11). Without a command, the
  default action follows ADR-0012 rule 2; `shell` exits 2 with "available in a later version"
  until PLAN-0010.
- `src/flex_cli/ui/__main__.py` calls `main`.
- `src/flex_cli/ui/output.py`: a rich console for stdout and one for stderr, without styles
  for `NO_COLOR`, `--no-color` or output that isn't a terminal; `print_error` (one line and the
  hint; the traceback only with `-d`).
- Add `click>=8.2,<9` and `rich>=14,<16` to the runtime dependencies.

**Acceptance criteria**

- [ ] `FLEX_CLI_PROG_NAME=lcli uv run python -m flex_cli.ui --version` prints
      `flex-cli <version>` and exits 0.
- [ ] `uv run pytest src/tests/unit/ui/test_cli.py -q` passes, using `CliRunner` for the global
      options, the default action per program name and the `default_command` setting.

### PLAN-0008-T02: Expose the command tree as lazy Click commands

```yaml
status: todo
depends_on: [PLAN-0008-T01]
agent: implementer
```

`src/flex_cli/ui/click_tree.py`:

- `ConfiguredGroup(click.Group)` lists and builds commands from the `CommandTree` on demand.
  The first word uses `CommandTree.find`, so the format-1 fallback of F-09 works.
- Parameters become Click options and arguments: `--<name>`, `-<short>`, the legacy option
  `--<letter>` for a format-1 `name` of `-<letter>` (F-25), the types of ADR-0011 rule 6,
  `multiple` and `positional`. Required values aren't enforced by Click; resolution happens in
  T05. Hidden commands are hidden.
- Runnable commands and groups with `base` accept pass-through arguments after `--`.
- Help shows descriptions and, with `-v`, where each command is defined.
- With an invalid configuration (ADR-0010 rule 5), only built-in commands are listed, and a
  configured command exits 2 with the list of errors.

**Acceptance criteria**

- [ ] `uv run pytest src/tests/unit/ui/test_click_tree.py -q` passes, including the F-09
      fallback, a hidden command, the legacy `--m` option and the invalid-configuration case.
- [ ] Building the help of the root doesn't build the children of any group (a test counts
      the calls).

### PLAN-0008-T03: Run configured commands from the command line

```yaml
status: todo
depends_on: [PLAN-0008-T02]
agent: implementer
```

- `src/flex_cli/ui/run.py`: turn a Click call into an `Invocation` (path, values, pass-through
  arguments, cwd from `--cwd`, input allowed when stdin and stdout are terminals and
  `--no-input` isn't given, output format). Then call the kind's runner with a `RunRequest`
  and a `PluginContext` whose `emit` prints results through `output.py`.
- `--dry-run` prints the invocation and the process call instead of running, with `secret`
  values shown as `***`; with `--output json`, as JSON.
- Exit codes follow ADR-0011 rule 12.
- In the contract suite, add the `implementation` parameter and `cli.expect_change` described
  in the Approach, and run `test_configuration.py` and `test_command_line.py` against both
  implementations. The new implementation lists C-02, C-03, C-04, C-06, C-07 and C-12 in its
  `IMPLEMENTS`.

**Acceptance criteria**

- [ ] `uv run pytest src/tests/contract/test_configuration.py
      src/tests/contract/test_command_line.py -q` passes for both implementations, apart from
      tests that depend on later tasks, which are marked with `cli.expect_change`.
- [ ] `FLEX_CLI_PROG_NAME=lcli uv run python -m flex_cli.ui --dry-run --output json helper
      commands` prints a JSON object with `"invocation_version": 1`.

### PLAN-0008-T04: Expose Python objects as commands

```yaml
status: todo
depends_on: [PLAN-0008-T03]
agent: implementer
```

- `src/flex_cli/commands/python_kind.py`: the `python` kind of ADR-0011 rule 10, registered by
  the built-in plugin. `expand` imports the target with `import_target` (trust included) and
  turns functions, classes, nested classes and public methods into children with parameters
  derived from their signatures. `run` instantiates the class (without arguments, with a
  `ToolContext`, or, for format-1 `lcli` targets, with the legacy application object), parses
  unannotated values with `ast.literal_eval`, falls back to text, and emits the result.
- `src/flex_cli/commands/legacy_app.py`: the object passed to format-1 `lcli` tools.
  `get_config_object().get(path, default)` reads the merged configuration with format-1 key
  names (`commands_defaults.<name>` returns the variables of the command named `<name>`; the
  `app_*` keys return the settings); `get_available_groups()`, `get_available_commands()`,
  `get_working_directory()`, `get_executable_name()`, `logger` and `cache_directory_path` work
  as in `lcli.app.App`.
- `src/flex_cli/commands/tools/git.py` and `tools/helper.py`: ports of `lcli.tools.git.Git` and
  `lcli.tools.helper.Helper` that use `flex_cli.core.process`. The format-1 reader maps the old
  targets to them (ADR-0011 rule 13).
- `print_result` in `src/flex_cli/ui/output.py` implements Fire's printing rules and JSON.
- Add C-05 and C-09 to the new implementation's `IMPLEMENTS`.

**Acceptance criteria**

- [ ] `uv run pytest src/tests/unit/commands/test_python_kind.py src/tests/unit/ui/test_output.py
      -q` passes, with one test per printing rule and per parameter mapping of ADR-0011
      rule 10.
- [ ] The F-16 and F-19 contract tests pass for both implementations.

### PLAN-0008-T05: Resolve parameter values and prompt with pre-filled defaults

```yaml
status: todo
depends_on: [PLAN-0008-T03]
agent: implementer
```

- `src/flex_cli/commands/values.py`: `resolve(invocation, params, *, environ, remembered,
  prompter) -> dict` with the sources and rules of ADR-0011 rule 8, and `RememberedValues`,
  stored per project in `$XDG_STATE_HOME/flex-cli/values/`, never for `secret` parameters.
- `src/flex_cli/ui/prompts.py`: `TerminalPrompter` with inline prompt_toolkit prompts. Text
  prompts are pre-filled with the resolved value. Choices complete from `choices` and from
  `choices_from` (a command run through `flex_cli.core.process` with a 2-second timeout, or a
  registered choice provider). `secret` input is hidden. `choice`, `integer`, `number` and
  `path` values are validated. Esc and Ctrl-C raise `Interrupted`.
- Global options `--ask` and `--no-input`.
- Add C-08 to the new implementation's `IMPLEMENTS`.

**Acceptance criteria**

- [ ] `uv run pytest src/tests/unit/commands/test_values.py src/tests/unit/ui/test_prompts.py
      -q` passes, driving the prompts with prompt_toolkit's pipe input and `DummyOutput`, with
      one test per value source.
- [ ] The C-08 contract tests pass for the new implementation: a value given with
      `--message` isn't prompted for, and a missing required value without a terminal exits 2.

### PLAN-0008-T06: Accept the legacy argument forms

```yaml
status: todo
depends_on: [PLAN-0008-T02]
agent: implementer
```

- `src/flex_cli/ui/legacy_argv.py`: `normalize(argv, prog_name, app_code) -> (argv, warnings)`
  for the forms of ADR-0012 rule 4 except `-handler`, `-cwd` and `-cex` (PLAN-0010): `-i`,
  `-v`, `-d` and `--cwd DIR` before the pass-through separator; the app-code alias; a lone `-`
  (deprecated); `-- --help` and `-- --completion` (deprecated). `--args "<text>"` becomes
  pass-through arguments split with `shlex` (C-12).
- Each deprecation warning is printed once per run on stderr.
- Add C-13 to the new implementation's `IMPLEMENTS`.

**Acceptance criteria**

- [ ] `uv run pytest src/tests/unit/ui/test_legacy_argv.py -q` passes, with one test per form,
      including `-d` after `--`, which stays a pass-through argument.
- [ ] The F-22, F-23, F-24 and F-26 contract tests pass for both implementations.

### PLAN-0008-T07: Add the built-in management commands

```yaml
status: todo
depends_on: [PLAN-0008-T04, PLAN-0008-T05]
agent: implementer
```

`src/flex_cli/ui/builtins/`, all working while the configuration is invalid:

- `version`; `help [PATH...]`.
- `config paths` (every layer with its status), `config show [PATH]`, `config explain PATH`
  (the effective value and its provenance), `config validate` (exit 2 on errors) and
  `config migrate FILE` (prints the format-2 text).
- `cache clear` (the new configuration cache and the legacy `~/.config/.lcli/cache`).
- `plugins list` (name, origin, version, status, error).
- `trust [DIR]`, `trust --revoke DIR` and `trust --list`.
- `completion bash`, `zsh` or `fish` (Click's shell completion, with the 2-second limit for
  dynamic choices).
- `doctor`: the Python version, configuration errors, plugin statuses, legacy locations found,
  the trust status of project code and the bash version used by the proxies.
- The hidden, deprecated `helper groups`, `helper commands` and `helper cache_clear` (C-10).
- `shell` and `proxy` stay reserved placeholders until PLAN-0010.

**Acceptance criteria**

- [ ] `uv run pytest src/tests/unit/ui/test_builtins.py -q` passes, with every command tested
      against a valid and an invalid configuration.
- [ ] `FLEX_CLI_PROG_NAME=lcli uv run python -m flex_cli.ui completion bash | bash -n` exits 0,
      and the zsh and fish scripts are generated without error.
- [ ] Add C-10 to the new implementation's `IMPLEMENTS`; the contract tests for F-18 pass for
      both implementations.

### PLAN-0008-T08: Check the new command line against the whole contract suite

```yaml
status: todo
depends_on: [PLAN-0008-T06, PLAN-0008-T07]
agent: implementer
```

- Run every black-box contract test of the command line and configuration against both
  implementations, and fix what fails in the new code. Interactive and shell tests keep running
  against the legacy implementation only.
- Add Click help snapshots for the three configurations of
  `src/tests/integration/test_fire_snapshots.py` under `src/tests/fixtures/snapshots/cli/`
  (C-11). The Fire snapshots stay until PLAN-0011.
- Add C-11 to the new implementation's `IMPLEMENTS`.

**Acceptance criteria**

- [ ] `uv run pytest src/tests/contract -q` passes, with no strict xfail left for the new
      implementation among C-02 to C-13.
- [ ] `make test` and `make lint` pass, and `uv run lint-imports` reports every contract kept.

## Validation

1. `make test` and `make lint` pass.
2. On a project with the gitw sample, `FLEX_CLI_PROG_NAME=lcli uv run python -m flex_cli.ui
   --help` lists the same commands with the same descriptions as `lcli -- --help`.
3. `FLEX_CLI_PROG_NAME=lcli uv run python -m flex_cli.ui config explain gitw` shows the file
   and line that define `gitw`.
4. `time FLEX_CLI_PROG_NAME=lcli uv run python -m flex_cli.ui --help` on a warm cache is not
   slower than `time lcli -- --help`.

## Risks

- **Fire behaviors that nobody listed.** ADR-0009 rule 7 treats them as Keep; the contract
  suite runs both implementations side by side until the switch.
- **Click's strict parsing rejects inputs that Fire accepted.** The legacy argument forms
  cover the documented cases; `doctor` and the deprecation warnings point to the new forms.
- **Prompts in terminals without full capabilities.** Prompts are inline and only shown on
  terminals; `--no-input` and `FLEX_CLI_INPUT=false` disable them.
