---
id: ADR-0012
title: Terminal interface on Click, prompt_toolkit and rich
status: accepted
owner: georgebabarus
created: 2026-11-29
updated: 2026-11-29
supersedes: []
approval:
  by: georgebabarus
  date: 2026-11-29
  digest: "sha256:45a554ac9f4b815285b88b84f98b043a592396552d1d855d433482be482c35c3"
---

# ADR-0012: Terminal interface on Click, prompt_toolkit and rich

## Context

flex-cli's user interface is built from four unrelated pieces:

- **Fire** builds the `lcli` command line from Python objects (`src/lcli/app_mode/fire.py`).
  Help shows Python internals, `-` and `--` have unusual meanings, options have no types or
  validation, completion exists only for bash (`-- --completion`), and the result is hard to
  test (F-20 to F-26 in
  [ADR-0009](ADR-0009-functional-baseline-for-the-architecture-consolidation.md)).
- **`cmd.Cmd` with readline** runs interactive mode (`src/lcli/app_mode/interactive.py`).
  Completion has no descriptions and depends on each tool's `h()` method. Input with arguments
  can only run by starting `lcli` again in a shell (F-32).
- **Full-screen prompt_toolkit dialogs** ask for parameters (`src/lcli/input/prompt_toolkit.py`),
  and **blessings** colors the output (`App.translator`).
- **An argparse `Input` singleton** parses `flex-cli` arguments and rewrites `sys.argv` (R-15).

The product's second most important capability, after layered configuration, is interaction:
it must be more interactive than the CLIs it wraps, pre-fill their arguments, and offer
shortcuts and automation for the current context. A future task scheduler must be able to run
the same commands without a terminal.

Library status on PyPI on 2026-11-29: click 8.5.1 (released 2026-11-06), prompt_toolkit 3.0.53
(2026-07-26), rich 15.0.0 (2026-04-12), typer 0.29.3, cyclopts 5.5.3, pyfiglet 1.0.4
(2025-08-15), fire 0.7.1 (2025-08-16) and blessings 1.7 (2018-06-21, unmaintained, R-19). All
of the candidates are pure Python.

## Decision

1. **Libraries and boundaries.**

   | Concern | Library |
   | --- | --- |
   | Command-line parsing, help and shell completion | Click 8 |
   | Interactive mode and prompts | prompt_toolkit 3 |
   | Styled output, tables and trees | rich |
   | The interactive banner | pyfiglet (kept) |

   fire, blessings, the `cmd` and `readline` modules and the argparse `Input` singleton are
   removed. Only `flex_cli.ui` imports these libraries; import-linter enforces this, so
   `core`, `commands`, `plugins` and `shell` stay free of user-interface code.
2. **One entry point.** `flex-cli`, `lcli` and `fcli` all run `flex_cli.ui.cli:main`. When no
   command is given, `flex-cli` starts the shell session (`flex-cli shell`), and `lcli` and
   `fcli` print help, as today. The setting `default_command` (`help`, `shell` or
   `interactive`) overrides this for every program name.
3. **Global options**, given before the command path: `-i`/`--interactive`, `-v`/`--verbose`,
   `-d`/`--debug`, `--cwd DIR`, `--config-dir DIR` (repeatable), `--no-cache`, `--no-input`,
   `--ask`, `--dry-run`, `--output text` or `--output json`, `--no-color`, `--version` and
   `-h`/`--help`.
4. **Legacy argument forms** are rewritten before parsing:

   | Legacy form | Becomes | Warning |
   | --- | --- | --- |
   | `-i`, `-v`, `-d` and `--cwd DIR` anywhere before the pass-through separator (F-22) | Global options | None |
   | `lcli <app code> ...` (F-23) | `lcli ...` | None |
   | A lone `-` (F-24) | `--` | Deprecated |
   | `-- --help`, `-- --completion` (F-26) | `--help`, `completion bash` | Deprecated |
   | `-handler flex/bash/emulator`, `flex/bash/proxy`, `flex/bash/standalone`, with `-cwd` and `-cex` (F-35) | `shell`, `proxy` and the standalone shim (D-02) | Deprecated |
| `flex-cli <words>` whose first word is neither an option nor a command (F-35) | `flex-cli shell -- <words>` | Deprecated |

5. **Command-line mode.**
   - The command tree is exposed lazily: a subtree is built only when it is used.
   - Help lists commands with their descriptions, and aliases with their targets. With `-v`,
     it also shows where each command is defined.
   - `flex-cli completion bash`, `zsh` or `fish` prints a completion script that completes
     commands, options and parameter values from `choices` and `choices_from`. Dynamic choices
     have a 2-second time limit.
   - Errors are one line on stderr with a hint; tracebacks appear only with `-d`.
6. **Interactive mode** (`-i [path]`, or `default_command: interactive`):
   - **Start:** the screen is cleared through prompt_toolkit (no `clear` process), then the
     banner (pyfiglet with `app.figlet_font`, plain text if the font can't be loaded) and the
     welcome message are shown.
   - **Prompt:** the app code, the context path and the context's `info` items.
   - **Shortcuts:** F-30 keeps its keys and meanings. `/` opens an inline menu of the
     context's commands, with Cancel and Reset entries.
   - **Input:** a command line relative to the context (rule 9 of
     [ADR-0011](ADR-0011-command-model-and-configuration-format-version-2.md)). An empty line
     runs the current path. Other input falls back as described by C-16.
   - **Completion:** commands with their descriptions, options and parameter values, with fuzzy
     matching. It comes from the command model and never runs a command, except for
     `choices_from`.
   - **History:** one history per project in `$XDG_STATE_HOME/flex-cli/history/`, with Ctrl-R
     search and suggestions from history that the right arrow key accepts.
   - **Pre-filled forms:** a command with parameters prompts for the values that the input
     line doesn't give, pre-filled as ADR-0011 rule 8 describes, then shows the complete
     command line to confirm or edit. Enter runs it; Esc cancels it.
   - **Saved shortcuts:** `:save NAME` saves the last invocation as an alias in the project's
     `.flex-cli/config/commands/aliases.yaml`, or with `--user` in
     `$XDG_CONFIG_HOME/flex-cli/commands/aliases.yaml`. flex-cli manages that file and doesn't
     preserve comments in it. `:help` lists the interactive commands. Words starting with `:`
     never collide with configured commands.
   - **Results:** printed with the command-line rules. A failure prints
     `With errors (exit code N)`, and the session continues. `q`, `x` and Ctrl-D print `Bye`
     and exit.
7. **Prompts outside interactive mode** are inline prompt_toolkit prompts, never full-screen
   dialogs. They appear only when stdin and stdout are terminals and `--no-input` isn't given.
8. **Output.** Results go to stdout; messages, warnings and errors go to stderr. A rich console
   renders styles, which `NO_COLOR`, `--no-color` and output that isn't a terminal turn off.
   JSON output is never styled.
9. **Testing.** Command-line behavior is tested with Click's `CliRunner`, prompts and
   interactive mode with prompt_toolkit's pipe input and `DummyOutput`, and end-to-end behavior
   with the contract tests of PLAN-0004, including sessions in a pseudo-terminal.

## Consequences

- Help, completion for three shells, typed options and prompts come from maintained libraries
  instead of custom code.
- Interactive mode becomes a real command-line editor: in-process execution with arguments,
  completion with descriptions, history, pre-filled forms and saved shortcuts.
- flex-cli now maintains the introspection of Python objects that Fire provided
  (ADR-0011, rule 10).
- Help looks different (C-11), and the legacy argument forms need a deprecation period.
- Dependencies: click and rich are added; fire, blessings and, with
  [ADR-0007](ADR-0007-explicit-composition-root.md), pinject are removed.
- Compliance: import-linter contracts for the library boundary, contract tests for every
  legacy form, and unit tests that run interactive sessions through pipe input.

## Alternatives considered

- **Typer.** Built on Click and convenient for commands written as typed functions, but a
  command tree loaded from YAML at runtime has to use Click's API anyway, and Typer adds a layer
  on top of it.
- **cyclopts.** Modern, with a smaller ecosystem and less shell-completion maturity than
  Click.
- **argparse.** No shell completion without another dependency, and much more code for lazy
  subcommand trees.
- **Keep Fire.** Little control over help, parsing and errors, and its conventions conflict
  with wrapping other CLIs.
- **Textual (a full-screen application).** Too heavy for a shell-like workflow, and it doesn't
  fit pipelines and terminals inside editors.
- **questionary or InquirerPy for prompts.** Both are built on prompt_toolkit; using
  prompt_toolkit directly avoids a dependency and allows pre-filled, completing prompts.
- **prompt_toolkit formatting instead of rich.** One dependency fewer, but no tables or trees
  for `config explain`, `plugins list` and errors.
