---
id: ADR-0011
title: Command model and configuration format version 2
status: accepted
owner: georgebabarus
created: 2026-11-29
updated: 2026-11-29
supersedes: []
approval:
  by: georgebabarus
  date: 2026-11-29
  digest: "sha256:c48ecc0a7d47be511bb8bdbb8cff74d213e11a6e1c160f252e8a1a1c2f6245bb"
---

# ADR-0011: Command model and configuration format version 2

## Context

Commands are defined in YAML files in the format of `src/lcli/config/schema/commands.json`
(format 1, F-08 to F-19 in
[ADR-0009](ADR-0009-functional-baseline-for-the-architecture-consolidation.md)). The format
works, but it has accumulated problems:

- **Boilerplate and magic:** `list_type: list` in every nested `commands` mapping, the special
  `groups` group, `cli_code` renaming, `cli_info` children.
- **Extension by import path:** `commands_wrappers` names `handler`, `builder` and
  `args_config` classes.
- **Unsafe, fragile templating:** answers are appended unquoted, then the whole string goes
  through `string.Template`, which crashes on shell variables (R-32).
- **Parameters:** values given on the command line are prompted for anyway (R-30); `env` and
  `validate` do nothing (R-33); there are no types, defaults or help texts.
- **No way to express the most-requested workflows:** contextual shortcuts, sequences of
  commands, and running a command without a terminal (for scripts, CI or a future scheduler).

The model classes are thin wrappers over dictionaries (`lcli.config.Command`,
`CommandArgs`, `CommandParam`). They are tied to Fire, which builds the runnable objects
(`lcli.command.builders`, `lcli.command.wrappers`).
[ADR-0005](ADR-0005-single-product-layered-architecture.md) places the model, the loading and
the runners in `flex_cli.commands`. [ADR-0010](ADR-0010-layered-configuration-and-plugins.md)
decides where files come from and how they merge. This ADR decides what the files say and how
commands run.

## Decision

### Model and formats

1. **One typed model.** `flex_cli.commands.model` defines frozen dataclasses for commands,
   parameters and invocations. A reader per file format produces the model. Runners, the
   command line, interactive mode and a future scheduler use only the model. The model has no
   dependency on a user-interface library.
2. **Format versions.** A file with `version: 2` is in format 2. A file without `version` is in
   format 1, the lcli format, which stays supported. Formats can be mixed across files and
   layers. Each format has a JSON Schema 2020-12 document in `flex_cli/commands/schema/`
   (`format-1.json`, `format-2.json`), always validated with `Draft202012Validator`, never with
   a validator chosen from `$schema`. `flex-cli config migrate FILE` prints the format-2
   equivalent of a format-1 file.
3. **Format 2 documents** have these top-level keys, all optional except `version`:

   | Key | Meaning |
   | --- | --- |
   | `version` | `2` |
   | `root` | Root files of project directories only: `true` stops the project walk (ADR-0010) |
   | `include` | Root files only: included configuration directories (ADR-0010) |
   | `settings` | Typed settings (ADR-0010, rule 12) |
   | `variables` | Template variables available to every command |
   | `aliases` | Shortcuts: `name: "<command line>"`, or a mapping with `to` and `description` |
   | `commands` | The command tree: `name: <command>` |

### Commands

4. **Command keys.**

   | Key | Applies to | Meaning |
   | --- | --- | --- |
   | `kind` | All | `group`, `exec`, `shell`, `python`, `sequence`, `alias` or a kind added by a plugin. Defaults to `group` when `commands` is present; otherwise required. |
   | `description` | All | One-line summary used in listings and completion |
   | `help` | All | Longer help text |
   | `hidden` | All | Not listed in help or completion, but still runnable |
   | `commands` | `group` | Child commands |
   | `base` | `group` | Argument vector of an external command that the group wraps (rule 5) |
   | `info` | `group` | Command line whose `lines` output the interactive prompt shows in this context |
   | `params` | Runnable kinds | Parameters (rule 6) |
   | `run` | `exec` | Argument vector; each item is a template |
   | `script` | `shell` | Shell snippet, a template |
   | `shell` | `shell` | Interpreter, default `sh` |
   | `target` | `python` | `package.module:attribute` |
   | `steps` | `sequence` | Command lines run in order |
   | `continue_on_error` | `sequence` | Run the remaining steps after a failure; default `false` |
   | `to` | `alias` | The command line the alias stands for |
   | `cwd` | Runnable kinds | Working directory, a template; relative paths resolve against the cwd of the invocation |
   | `env` | Runnable kinds | Environment variables to set, as templates |
   | `variables` | All | Template variables for this command and its children |
   | `output` | Runnable kinds | `stream` (default), `lines` or `json` (rule 12) |
   | `echo` | Runnable kinds | Whether interactive mode prints `Command: ...` first; default `true` |

5. **Built-in kinds.** Plugins add others through the registry (ADR-0010).
   - `group` lists its children. With `base`, it wraps an external CLI: on the command line,
     `flex-cli <group> -- <arguments>` runs the base command with the arguments, and in
     interactive mode, input that isn't a child command does the same (C-16).
   - `exec` runs `run`, followed by the rendered parameters that no placeholder uses and by the
     pass-through arguments, without a shell ([ADR-0006](ADR-0006-safe-process-execution.md)).
   - `shell` runs `[shell, "-c", script, <command name>, *pass-through arguments]`. The script
     gets the rendered parameters that no placeholder uses appended. Pass-through arguments are
     the positional parameters (`"$@"`), never spliced into the script.
   - `python` exposes a callable or a class (rule 10).
   - `sequence` and `alias` run other commands (rule 9).

### Parameters and values

6. **Parameter keys.**

   | Key | Meaning |
   | --- | --- |
   | `type` | `string` (default), `integer`, `number`, `boolean`, `choice`, `path` or `secret` |
   | `positional` | `true` for a positional argument, in declaration order; default: an option `--<name>` |
   | `short` | One letter, accepted as `-<letter>` |
   | `description` | Help text |
   | `prompt` | Prompt text; defaults to the description, then the name |
   | `required` | Default `false` |
   | `default` | Default value, a template |
   | `choices` | Allowed or suggested values: values, or mappings with `value` and `label`. With `type: choice` only these values are accepted. |
   | `choices_from` | Dynamic choices: `{command: "<command line>", strip: "<characters>"}` runs the command without a shell and uses each non-empty output line, stripped of the given characters; `{provider: <name>, ...}` asks a plugin's choice provider |
   | `env` | Environment variable that supplies the value |
   | `remember` | Pre-fill the last value used in this project; never applies to `secret` |
   | `multiple` | Accept several values |
   | `render` | How the value is passed to the target when no placeholder uses it: a template with `{{ value }}`, or a list of templates for `exec`. Default: the value alone; booleans render nothing unless `render` is set. A parameter without a value renders nothing. |

7. **Templates.** Placeholders are `{{ name }}`. Names are parameters, variables (the command's,
   then its parents', then the global ones), `env.NAME`, `cwd`, `project.root` and
   `config.dir` (the directory of the file that defines the command). There are no other
   template features: no expressions, conditions or filters except `raw`.
   - In shell contexts (`script`, and the command lines of `steps`, `to`, `info` and
     `aliases`), each placeholder is replaced by the shell-quoted value (`shlex.quote`).
     `{{ name | raw }}` inserts the text unquoted. Command lines are split with POSIX `shlex`
     rules after rendering.
   - In argument vectors (`run`, `base`, list `render`), an item that is exactly one
     placeholder becomes one argument, or one per value for `multiple`; placeholders inside
     longer items are replaced as text.
   - `$` has no meaning in format-2 templates, so shell variables work as usual in scripts.
   - An unknown name is a configuration error when the file is loaded.
8. **Value resolution (prefill).** For each parameter, the first source that has a value wins:

   1. the command line, the input line in interactive mode, or the alias or sequence step that
      invokes the command;
   2. the environment variable named by `env`;
   3. the remembered value (interactive mode, `remember: true`);
   4. `default`;
   5. a prompt.

   On the command line, sources 1 to 4 are used without prompting. A required parameter that
   is still missing is prompted for when stdin and stdout are terminals and input is allowed;
   otherwise flex-cli exits 2 and names it. `--no-input` disallows input. `--ask` prompts for
   every parameter, pre-filled with its resolved value. In interactive mode, every parameter
   that the input line doesn't give is prompted for, pre-filled from sources 2 to 4, and then
   the complete command line is shown to confirm or edit before it runs (setting
   `interactive.confirm`, default `true`). Prompts complete from `choices` and `choices_from`.
   `secret` values are read without echo and are never remembered, logged or printed: previews
   show `***`. Cancelling a prompt runs nothing and exits 130 on the command line, or returns
   to the prompt in interactive mode.

### Shortcuts and automation

9. **Command lines, aliases and sequences.**
   - A command line is split with POSIX `shlex` rules. Its first words name a command, the
     rest are that command's arguments, and the words after `--` are pass-through arguments.
   - An alias (top-level `aliases`, or a command of kind `alias`) stands for its `to` command
     line, followed by the arguments the alias is given. `to` resolves relative to the group
     that contains the alias first, then from the root. Top-level aliases are therefore global
     shortcuts, aliases inside a group are shortcuts for that context, and aliases defined in a
     project's configuration exist only in that project.
   - An alias never hides a command or a reserved name: such an alias is ignored with a
     warning. A cycle of aliases is a configuration error. Help lists aliases with their
     target.
   - A `sequence` renders each step with its parameters, resolves it like an alias and runs the
     steps in order. It stops at the first failure and exits with its code. With
     `continue_on_error: true`, it runs every step and exits with the first failure's code.
10. **Python commands.**
    - `target` resolves only from installed packages, plugins and trusted directories
      (ADR-0010, rule 9).
    - A function becomes a command. A class becomes a group: it is instantiated without
      arguments, or with a `ToolContext` (settings, paths, variables, logger, cwd) when its
      constructor has a `context` parameter. Format-1 `lcli` targets receive a legacy
      application object instead, which supports the methods that `lcli.tools.BaseTool` tools
      use.
    - Public methods and nested classes become subcommands. Other attributes are not exposed.
    - A parameter without a default is positional. A parameter with a default is an option
      `--name`, spelled with underscores or dashes. A boolean default makes a flag pair
      `--name` and `--no-name`. `*args` takes the remaining positional arguments, and
      `**kwargs` takes extra `--key value` options.
    - Values convert to the annotated type when it is `int`, `float`, `bool`, `str` or
      `pathlib.Path`. Unannotated values are parsed with `ast.literal_eval`, falling back to
      the text, as Fire does: `3` is an integer, `[1, 2]` a list, `hello` a string.
    - Results are printed as Fire prints them. An object with its own `__str__` prints
      `str(result)`. A list, set or generator prints one line per item: strings as they are,
      with newlines replaced by spaces, and other items as JSON. A dictionary of simple values
      prints aligned `key: value` lines. A tuple prints as one line of JSON. `None` prints
      nothing. Other values print `str(result)`. With `--output json`, every result prints as
      JSON.
11. **Invocations.**
    - Every run is described by an `Invocation`: the command path, the parameter values, the
      pass-through arguments, the working directory, environment overrides, whether input is
      allowed, and the output format. It serializes to and from JSON with a version field
      (`"invocation_version": 1`).
    - Runners take an `Invocation` and need no terminal when input isn't allowed.
    - `--dry-run` resolves the invocation (prompting if allowed) and prints it with the
      resulting process call instead of running it; `--output json` prints it as JSON.
    - Interactive history, remembered values, shortcuts saved from interactive mode and a
      future task scheduler store invocations, not command strings.
12. **Output and exit codes.**
    - `stream` passes output through and propagates the exit code.
    - `lines` captures stdout as a list of non-empty, stripped lines.
    - `json` parses stdout as JSON and prints it back, indented on a terminal.
    - In format 2, a failing `lines` or `json` command propagates its exit code. In format 1, it
      yields an empty result and exits 0, as today (F-15).
    - `--output json` prints any result as JSON.

    | Exit code | Meaning |
    | --- | --- |
    | 0 | Success |
    | The child's code | A command or sequence step failed |
    | 1 | Unexpected error, reported on stderr (with a traceback when `-d` is given) |
    | 2 | Usage error, invalid configuration, missing value, or code that isn't trusted |
    | 127 | The executable was not found |
    | 130 | Interrupted, or a prompt was cancelled |

### Compatibility

13. **Format 1 mapping.** The format-1 reader preserves F-08 to F-19 with the deliberate
    changes C-02 to C-09:

    | Format 1 | Model |
    | --- | --- |
    | `type: group` | `group` |
    | A group named `groups` | Its children are mounted in its parent (F-09) |
    | Path lookup | If the first word of a path isn't a top-level command, the groups are searched depth-first, in definition order, for a command with that name (F-09) |
    | `type: wrapper` with `args.wrapper: base_wrapper` | `group` with `base` set to the split `args.command`. Children are runnable; their description gets ` (<command>)` appended (F-11). `commands_defaults.<wrapper name>` becomes the group's `variables`. |
    | `type: wrapper` with another `args.wrapper` | The plugin kind registered under that wrapper name (the Ansible plugin registers `ansible_wrapper`); otherwise a configuration error that explains D-01 |
    | `commands_wrappers` | `base_wrapper` and the Ansible wrapper are built-in mappings; any other entry is a configuration error (D-01) |
    | `type: cli`, anywhere | `shell` with `shell: /bin/sh`. The script is the wrapper's `args.commands_prefix` and `args.command` joined by a space, with the format-1 string rules below, followed by the rendered parameters and ` "$@"` |
    | `type: bash-script` | `shell` with `shell: /bin/sh` and `script: args.script` |
    | `type: lcli` | `python`, instantiated with the legacy application object |
    | `type: function` | `python` |
    | Legacy targets | `lcli.tools.helper.Helper` becomes the built-in `helper` group (deprecated, C-10); `lcli.tools.helper.version` the built-in version; `lcli.tools.git.Git` the Git tool `flex_cli.commands.tools.git:Git`; `lcli.app_mode.interactive.run` and `lcli.tools.helper.verbose` are dropped (D-04) |
    | `cli_code` | The command's name |
    | `list_type` | Ignored |
    | `args.cwd` | `cwd` |
    | `args.config.output`: `implicit`, `list`, `json` | `output`: `stream`, `lines`, `json` |
    | A child named `cli_info` | `output: lines`, and the `info` of its group (F-17, C-15). A `python` group's `cli_info` method plays the same role. |
    | `args.config.verbose` | `echo` |
    | `available_groups`, `available_commands` | Applied after merging, with the format-1 rules (F-10) |
    | `app_code`, `app_description`, `app_welcome_message`, `app_doc_header`, `app_help_message`, `app_space_separator`, `figlet_font` | Settings `app.code`, `app.description`, `app.welcome_message`, `app.doc_header`, `app.help_message`, `app.space_separator`, `app.figlet_font` |
    | `cli_info_ignore`, `cli_executable_path`, `cli_executable_name` | Settings `interactive.info_ignore`, `interactive.fallback_path`, `interactive.fallback_name` |
    | Parameter `type: input` | `string`, required, prompted with `message` |
    | Parameter `type: list` or `autocomplete` | `string`, required, with `choices` (their values) or `choices_from: {command: <choices_cmd.cmd>, strip: <choices_cmd.filter.strip>}` |
    | Parameter `type: config` | Its value is the variable at the slash path `config_path`; `required` as given; never prompted |
    | Parameter `type: env`, key `validate` | Ignored with a deprecation warning (D-06) |
    | Parameter `name` and `output_format` | `render`: `$name` and `${name}` become the literal `name`; `$value` and `${value}`, including any quotes around them, become `{{ value }}`. Without `output_format`, the value alone. An answered parameter renders even when the answer is empty; an unanswered `config` parameter renders nothing. |
    | Parameter `name` of a dash and one letter, such as `-m` | Also accepted as the option `--m` (F-25) |
    | Command strings | `$name` and `${name}` are the group's variables, `$$` is a literal `$`. An unknown name is a configuration error that suggests `$$name` (C-07). Mapping values become `key value` pairs, lists become space-separated words. |

## Consequences

- One model serves the command line, interactive mode and automation, and plugins add kinds
  without touching the core.
- Format 2 removes the boilerplate and makes quoting safe by default. Existing format-1 files
  keep working unchanged, apart from the listed deliberate changes.
- Shortcuts are just commands: they are layered, documented in help and completed like any
  other command, so a project can define its own.
- Invocations make every command runnable without a terminal, which is the prerequisite for a
  scheduler.
- Costs: two readers and two schemas to maintain, and the format-1 mapping must be tested
  against every sample and fixture.
- Compliance: golden cases of PLAN-0004 compare the trees and renderings of format-1 files with
  the old implementation; schema tests for both formats; static checks for unknown template
  names; tests for each value-resolution source and for non-interactive runs.

## Alternatives considered

- **Keep format 1 as the only format.** Its problems are structural: unsafe templating,
  extension by import path, magic keys.
- **Jinja2 templates.** Powerful, but templates become programs, and a new dependency is needed
  for features nobody asked for. Placeholders with shell quoting cover the need.
- **pydantic models.** Good validation and schema generation, but it adds a compiled dependency
  that must keep up with prerelease Pythons in CI
  ([ADR-0003](ADR-0003-supported-python-versions.md)). JSON Schema already validates the files,
  and the schemas can generate the reference documentation.
- **Adopting another tool's format** (Taskfile, justfile, mise tasks). None of them has
  interactive parameters, wrappers of external CLIs or flex-cli's layering, and existing users
  would have to rewrite everything.
- **Keep string templates with `$name`.** They collide with shell variables, which is the source
  of R-32.
