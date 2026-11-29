---
id: PLAN-0009
title: Rebuild interactive mode with prefill, shortcuts and automation
status: approved
owner: georgebabarus
created: 2026-11-29
updated: 2026-11-29
adrs: [ADR-0009, ADR-0010, ADR-0011, ADR-0012]
depends_on: [PLAN-0008]
approval:
  by: georgebabarus
  date: 2026-11-29
  digest: "sha256:b2319356966136b73f36378e5213f7ba0d3dd131b414a089bf843c70db7b7c7a"
---

# PLAN-0009: Rebuild interactive mode with prefill, shortcuts and automation

## Context

After layered configuration, interaction is flex-cli's most important capability: it must be
more interactive than the CLIs it wraps, pre-fill their arguments, and offer shortcuts and
automation for the current context. A task scheduler is planned for later; it needs every
command to run without a terminal.

Interactive mode today is `LcliPrompt`, a `cmd.Cmd` shell with readline
(`src/lcli/app_mode/interactive.py`, F-28 to F-34 in
[ADR-0009](../architecture/decisions/ADR-0009-functional-baseline-for-the-architecture-consolidation.md)).
Completion has no descriptions and depends on each tool's `h()` method; input with arguments
runs by starting `lcli` again in a shell (F-32); parameters are asked in full-screen dialogs;
there is no history; and groups trigger a shell call on every prompt refresh (R-37). There are
no aliases or sequences, and no guarantee that a command can run without a terminal.

[ADR-0012](../architecture/decisions/ADR-0012-terminal-interface-on-click-prompt-toolkit-and-rich.md)
rule 6 specifies the new interactive mode, and
[ADR-0011](../architecture/decisions/ADR-0011-command-model-and-configuration-format-version-2.md)
rules 8, 9 and 11 specify pre-filling, aliases, sequences and invocations. PLAN-0008 built the
command line they rely on.

## Goals

- Interactive mode runs on prompt_toolkit. The golden interactive cases of PLAN-0004 pass with
  the new adapter, and the pseudo-terminal contract tests pass against the new `lcli -i` (C-15,
  C-16 and C-17).
- Commands with parameters open pre-filled forms, then show the complete command line to
  confirm or edit; remembered values pre-fill the next run.
- Completion shows descriptions, options and values; each project has its own history, with
  search and suggestions.
- Aliases (global, per group, per project) and sequences work on the command line and in
  interactive mode, and `:save` turns the last command into a shortcut.
- Running without a terminal is documented and tested: no prompts, `--no-input`, `--dry-run`,
  `--output json`, values from environment variables, exit codes.
- The `lcli` and `fcli` console scripts run the new interface.

## Non-goals

- The task scheduler. Invocations, `--no-input` and the exit codes are its prerequisites; the
  scheduler needs its own ADR.
- A full-screen interface or mouse support.
- The shell session and the `flex-cli` console script (PLAN-0010).

## Approach

```text
src/flex_cli/ui/interactive/
  session.py      InteractiveSession: the loop, the context, the prompt, dispatching input
  shortcuts.py    the F-30 shortcuts and the ":" commands
  completion.py   TreeCompleter
  forms.py        pre-filled forms and the confirmation line
  history.py      per-project history files
  save.py         :save
src/flex_cli/commands/aliases.py   the alias and sequence kinds
docs/user/automation.md
```

The session runs commands in-process through the same code as the command line
(`flex_cli/ui/run.py`), so results, exit codes and prompts behave the same way in both modes.
Tests drive sessions with prompt_toolkit's pipe input and `DummyOutput`. The contract adapter
`adapters/current.py` gets `run_session`, built on the same mechanism.

## Tasks

### PLAN-0009-T01: Start an interactive session

```yaml
status: todo
depends_on: []
agent: implementer
```

- `src/flex_cli/ui/interactive/session.py`: `InteractiveSession(app, context)` with a
  prompt_toolkit `PromptSession`.
  - On start: clear the screen with prompt_toolkit, then show the banner (pyfiglet with
    `app.figlet_font`, plain text when the font can't be loaded) and `app.welcome_message`,
    separated by `app.space_separator` (F-28).
  - The prompt shows the app code, the context path and the context's information items: the
    group's `info` command line, a format-1 `cli_info` child or a Python group's `cli_info`
    method, unless the path is in `interactive.info_ignore` (F-29, C-15). A group without
    information shows none and starts no process.
  - `q`, `x` and Ctrl-D print `Bye` and end the session with exit code 0.
- `-i [path]` on the root command, and `default_command: interactive`, start the session.

**Acceptance criteria**

- [ ] `uv run pytest src/tests/unit/ui/interactive/test_session.py -q` passes, with pipe-input
      tests for the banner fallback, the prompt (with and without information items) and the
      three ways to exit.
- [ ] A test shows that entering a group without information starts no process.

### PLAN-0009-T02: Navigate with the interactive shortcuts

```yaml
status: todo
depends_on: [PLAN-0009-T01]
agent: implementer
```

- `src/flex_cli/ui/interactive/shortcuts.py`: the shortcuts of F-30 with their current
  meanings. `/` opens an inline menu of the context's commands, sorted, with `Cancel` and, when a
  path is set, `Reset`. `/ <path>` sets the path, `<` goes up one level, `//` resets to the start
  context, `///` resets and opens the menu, `z` clears the screen and shows the banner again,
  `?` and `help` list the context's commands and print `app.help_message`. `:help` lists the
  `:` commands.
- Add `run_session` to `src/tests/contract/adapters/current.py`, and add C-15 and C-17 to its
  `IMPLEMENTS`.

**Acceptance criteria**

- [ ] `uv run pytest src/tests/contract/test_interactive.py -q` passes for both adapters.
- [ ] `uv run pytest src/tests/unit/ui/interactive/test_shortcuts.py -q` passes, with at least
      one test per shortcut.

### PLAN-0009-T03: Run input in the current context

```yaml
status: todo
depends_on: [PLAN-0009-T02]
agent: implementer
```

- Parse input with `shlex` as a command line relative to the context (ADR-0011 rule 9) and run
  it in-process through `flex_cli/ui/run.py`. An empty line runs the current path (F-31).
- Print `Command: <path> <name>` first unless the command sets `echo: false`; print results
  with the command-line rules; after a failure print `With errors (exit code N)` and continue
  (F-34). A configured command that fails is never run again in a shell.
- Fallback for input whose first word isn't a command of the context (C-16): the base command
  of the context's group (`base`), then `interactive.fallback_path` and
  `interactive.fallback_name` (format 1: `cli_executable_path`, `cli_executable_name`), then
  `Unknown command: <word>` with up to three close matches (`difflib.get_close_matches`).
- Refresh the information items after each command.
- Add C-16 to the adapter's `IMPLEMENTS`.

**Acceptance criteria**

- [ ] `uv run pytest src/tests/unit/ui/interactive/test_dispatch.py -q` passes, with tests for
      input with arguments, the empty line, each fallback step and the "never again" rule.
- [ ] The golden interactive cases for F-31, F-32 and F-34 pass for both adapters.

### PLAN-0009-T04: Complete input and keep a history per project

```yaml
status: todo
depends_on: [PLAN-0009-T03]
agent: implementer
```

- `src/flex_cli/ui/interactive/completion.py`: `TreeCompleter` completes commands of the context
  and absolute paths with their descriptions as `display_meta`, the options of the command
  being typed with their help, and values from `choices` and `choices_from` (2-second limit,
  cached for the session). Wrap it in prompt_toolkit's `FuzzyCompleter`. Completion never runs
  commands, except for `choices_from`.
- `src/flex_cli/ui/interactive/history.py`: a `FileHistory` per project in
  `$XDG_STATE_HOME/flex-cli/history/<first 16 hex digits of the SHA-256 of the project root, or
  global>`. Before storing a line, replace the value of any `secret` parameter with `***`. Add
  `AutoSuggestFromHistory`; Ctrl-R search comes with prompt_toolkit.

**Acceptance criteria**

- [ ] `uv run pytest src/tests/unit/ui/interactive/test_completion.py
      src/tests/unit/ui/interactive/test_history.py -q` passes, including a test that a secret
      value never reaches the history file.
- [ ] A test shows that the history of one project isn't offered in another project.

### PLAN-0009-T05: Pre-fill parameter forms and confirm the command line

```yaml
status: todo
depends_on: [PLAN-0009-T03]
agent: implementer
```

- `src/flex_cli/ui/interactive/forms.py`: when a command has parameters, prompt for each one
  that the input line doesn't give, pre-filled from its environment variable, its remembered
  value or its default (ADR-0011 rule 8), with completion of choices.
- Then, when `interactive.confirm` is true, show the complete command line (for example
  `deploy release --version 1.3 --channel beta`) as an editable prompt: Enter parses and runs
  the edited line, Esc returns to the prompt without running anything. `secret` values appear
  as `***` and keep their real value.
- After a successful run, store the values of parameters with `remember: true` with
  `RememberedValues`.

**Acceptance criteria**

- [ ] `uv run pytest src/tests/unit/ui/interactive/test_forms.py -q` passes, with tests for
      each pre-fill source, editing the confirmation line, cancelling, and remembering.
- [ ] A test shows that with `interactive.confirm: false` the command runs right after the
      form.

### PLAN-0009-T06: Add aliases and sequences

```yaml
status: todo
depends_on: [PLAN-0009-T03]
agent: implementer
```

- `src/flex_cli/commands/aliases.py`: the `alias` and `sequence` kinds of ADR-0011 rule 9,
  registered by the built-in plugin, with their schemas and runners. The format-2 reader turns
  top-level `aliases` into alias commands at the root.
- In `src/flex_cli/commands/tree.py`: resolve `to` and steps relative to the containing group,
  then from the root; ignore, with a warning, an alias that hides a command or a reserved name;
  report alias cycles as configuration errors.
- Help lists aliases as `<name>  alias for: <to>`, and interactive mode completes them like
  commands.
- Sequences stop at the first failing step and exit with its code; with
  `continue_on_error: true`, they run every step and exit with the first failure's code.

**Acceptance criteria**

- [ ] `uv run pytest src/tests/unit/commands/test_aliases.py -q` passes, with tests for global,
      group and project aliases, shadowing, cycles, arguments appended to `to`, and both
      sequence failure modes.
- [ ] A test shows that an alias defined in a project's configuration doesn't exist in another
      project.

### PLAN-0009-T07: Save shortcuts from interactive mode

```yaml
status: todo
depends_on: [PLAN-0009-T05, PLAN-0009-T06]
agent: implementer
```

- `src/flex_cli/ui/interactive/save.py`: `:save NAME` stores the last successful invocation as a
  format-2 alias whose `to` is its canonical command line. Write it to
  `<project root>/.flex-cli/config/commands/aliases.yaml` when there is a project root,
  otherwise, or with `--user`, to `$XDG_CONFIG_HOME/flex-cli/commands/aliases.yaml`. Create the
  directories and the file when needed, keep the file's other aliases, and write the header
  comment `# Managed by flex-cli :save. Comments in this file are not preserved.`
- Refuse names that are reserved or already used by a command, and invocations that contain a
  `secret` value.
- The new alias is available at once: the cache notices the changed file.

**Acceptance criteria**

- [ ] `uv run pytest src/tests/unit/ui/interactive/test_save.py -q` passes, including the
      refusals and a session that saves an alias and then runs it.
- [ ] The saved file validates with `config validate`.

### PLAN-0009-T08: Document and test running without a terminal

```yaml
status: todo
depends_on: [PLAN-0009-T06]
agent: implementer
```

- `src/tests/integration/test_automation.py`, running `python -m flex_cli.ui` without a
  terminal: no prompt is ever shown; a missing required value exits 2 and names the parameter;
  `--no-input` and `FLEX_CLI_INPUT=false` have the same effect on a terminal (tested with a
  pseudo-terminal); a value from the parameter's environment variable is used; `--dry-run
  --output json` prints the invocation; `--output json` prints results as JSON; exit codes
  follow ADR-0011 rule 12; a sequence runs unattended.
- `docs/user/automation.md`: running flex-cli from scripts, CI and cron (absolute `--cwd`,
  `--no-input`, environment variables, JSON output, exit codes, where logs go), and how
  invocations prepare for a future scheduler.

**Acceptance criteria**

- [ ] `uv run pytest src/tests/integration/test_automation.py -q` passes.
- [ ] `docs/user/automation.md` exists and every example in it is covered by a test in
      `test_automation.py`.

### PLAN-0009-T09: Switch lcli and fcli to the new interface

```yaml
status: todo
depends_on: [PLAN-0009-T04, PLAN-0009-T07, PLAN-0009-T08]
agent: implementer
```

- Point the `lcli` and `fcli` console scripts in `pyproject.toml` to `flex_cli.ui.cli:main`, and
  make `src/lcli/__main__.py` call it, so that `python -m lcli` keeps working.
- In the contract suite, the `lcli` and `fcli` programs now run the new interface for every
  test, including the pseudo-terminal tests; remove the `legacy` implementation of the `cli`
  fixture for these programs (`flex-cli` keeps it until PLAN-0010). Update the expectations
  that change with the switch, naming their deliberate change in the commit message: F-39 (C-01:
  the log is `$XDG_STATE_HOME/flex-cli/log/flex-cli.log`) and F-50 (C-21: the play's own tags).
- Update the `docker-test` recipe in the `Makefile` to `lcli --help` and `fcli --help`, and the
  F-52 contract test with it (C-13).
- In `src/flex_framework/shell/.bashrc`, generate the completion script with
  `lcli completion bash`, and run the `lcli lproject` completion step only when
  `lcli lproject --help` succeeds, so that shell sessions print no deprecation warning (part
  of C-20; PLAN-0010 completes it).
- README: a short "Usage" section for the new command line, interactive mode, aliases and
  `config explain`. Create `docs/user/migrating-from-0.3.md` with an entry and an example for
  each of C-02 to C-17 and C-22, and D-03, D-04 and D-06.

**Acceptance criteria**

- [ ] `uv run lcli --version` prints `flex-cli <version>`, and `uv run lcli -i` starts the new
      interactive mode (checked by the pseudo-terminal contract tests).
- [ ] `uv run pytest src/tests/contract -q` passes, with no strict xfail left for C-02 to C-17
      except C-14 for `flex-cli`.
- [ ] `make test`, `make lint` and `make specs-check` pass.

## Validation

1. `make test` and `make lint` pass, and the contract suite passes against the new `lcli`.
2. Manual check on a project with the gitw sample: `lcli -i gitw`, then `commit` asks for the
   message in an inline prompt and shows `gitw commit --message "..."` to confirm; `:save ci`
   creates an alias, and `lcli ci` runs it.
3. `lcli --no-input gitw commit < /dev/null` exits 2 and names the missing `message`.

## Risks

- **Interactive behavior is hard to test.** Most behavior is tested in-process with pipe input;
  a few pseudo-terminal tests check the real program.
- **Users miss the full-screen dialogs.** The inline menu keeps Cancel and Reset; the migration
  guide shows the new keys.
- **Saved shortcuts pile up in project files.** They live in one generated file per project or
  user, which can be reviewed, committed or ignored.
