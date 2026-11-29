---
id: ADR-0009
title: Functional baseline for the architecture consolidation
status: accepted
owner: georgebabarus
created: 2026-11-29
updated: 2026-11-29
supersedes: []
approval:
  by: georgebabarus
  date: 2026-11-29
  digest: "sha256:17fe556f422c3c7371409b69b32bda6fe2fdc3f0699307892ebc7d5f752ffca0"
---

# ADR-0009: Functional baseline for the architecture consolidation

## Context

Phase 4 of the [roadmap](../../roadmap.md) rewrites most of the code base. It replaces Fire, the
`cmd` interactive shell, blessings and pinject, and moves `lcli`, `flex_framework` and
`flex_ansible` into the `flex_cli` layers
([ADR-0005](ADR-0005-single-product-layered-architecture.md) to
[ADR-0008](ADR-0008-xdg-filesystem-layout.md), [ADR-0010](ADR-0010-layered-configuration-and-plugins.md)
to [ADR-0012](ADR-0012-terminal-interface-on-click-prompt-toolkit-and-rich.md)).

The characterization tests of PLAN-0003 exercise internal classes (`LcliPrompt`,
`CommandCollection`, `BashEmulatorFlexAware`, Fire objects) that Phase 4 deletes. They catch
regressions during small refactorings, but they can't show that a rewritten component still does
what users rely on. Without an explicit list of that behavior, agents can't tell an intended
improvement from a regression, and reviewers can't check it.

To build that list, every module under `src/` was read. Behaviors marked *reproduced* below were
run on 2026-11-29 with Python 3.12.13 (fire 0.7.1, prompt_toolkit 3.0.53, jsonschema 4.26.0),
bash 3.2.57 and bash 5.3. The review found these defects in addition to the
[baseline review](../../reviews/2026-11-28-baseline-review.md) (numbering continues from R-25):

| Id | Sev | Finding | Evidence |
| --- | --- | --- | --- |
| R-26 | High | The merged-configuration cache never expires and ignores file contents. `datetime.timedelta(86400)` means 86,400 days, and the key is built from file paths only, so edits to command files are ignored until `-d` or `lcli helper cache_clear`. | `src/lcli/cache.py` (`Cache.save`); `src/lcli/app.py` (`App.construct_config_object`). Reproduced: an edited command still printed its old output; the stored expiry was 2263-06-20. |
| R-27 | Medium | The command schema declares JSON Schema draft-04 but uses the draft-07 keywords `if` and `then`. `jsonschema.validate` picks the draft-04 validator, so the argument rules for `wrapper` and `cli` commands are never checked. | `src/lcli/config/schema/commands.json`. Reproduced: a wrapper without `args.wrapper` passes validation. |
| R-28 | Medium | Commands that no builder can build are dropped with a warning in the log file only: a `cli` command outside a wrapper, or a wrapper whose `args.wrapper` is missing or unknown. Running one fails with Fire's usage error (exit 2). | `src/lcli/app_mode/fire.py` (`Fire.build_commands_object_recursively`). Reproduced. |
| R-29 | Low | Command files in subdirectories of `commands/` are never loaded, because the walk joins file names to the top directory. Only `.yml` is recognized. With a first argument only `commands/<argument>.yml` is read, so a command defined in a differently named file is listed by `lcli` but can't be run. | `src/lcli/app.py` (`App.get_config_files_by_namespace`, `App.discover_configuration_file`). Reproduced. |
| R-30 | Medium | Parameter values given on the command line are still prompted for: the wizard runs before command-line values are applied, and then the command-line value wins. | `src/lcli/command/subprocess.py` (`CommandRunner.__call__`) |
| R-31 | Medium | Cancelling a parameter prompt, or a missing required `config` parameter, exits 0 without running the command. The message lacks a space ("Parameter Xis required"). | `src/lcli/command/subprocess.py` (`CommandRunner.__call__`) |
| R-32 | Medium | After answers are appended, `cli` command strings go through `string.Template.substitute`. An unknown `$NAME` (for example a shell variable) or a `$` in an answer crashes the command with `KeyError` or `ValueError`, and list-valued variables raise `TypeError`. Answers are inserted unquoted (the remainder of R-07). | `src/lcli/command/subprocess.py` (`CommandRunner.append_parameters_to_command`) |
| R-33 | Low | The `env` parameter type and the `validate` key are accepted by the schema and documented, but ignored. | `src/lcli/config/schema/commands.json`; `src/lcli/command/input.py`; `docs/source/configuration.md` |
| R-34 | High | When the proxied command fails for any reason other than a missing work directory, the container proxy script exits 0 and never shows the command's stderr. Stderr is buffered to `error.log`, so even on success it appears only after the command ends. | `src/flex_framework/shell/bash_proxy_symlink`. Reproduced with bash 3.2.57 and 5.3: the proxied command exited 3 and printed to stderr; the proxy exited 0 and printed nothing. |
| R-35 | Medium | More dropped exit codes: `flex-cli` exits 0 after any shell session; the shell proxy returns 0 on Ctrl-C; the standalone executable ignores its child's exit code; `FlexException` subclasses without an `exit_code` exit 0. | `src/flex_cli/handler/bash.py`; `src/flex_framework/shell/proxy.py` (`SimpleShellProxy.execute`); `src/flex_cli/application/cli.py`; `src/flex_framework/api/exception.py` |
| R-36 | Low | The flex `.bashrc` reload hooks call commands the package doesn't ship (`lcli string`, `lcli lproject`), so they only work in projects that define them. `switch_env` ends the session with exit code 0 instead of reloading it. | `src/flex_framework/shell/.bashrc` |
| R-37 | Low | Inside a group, interactive mode runs `<executable> <group> cli_info` in a shell on every prompt refresh, because groups have no builder. It prints nothing for results that are neither lists nor integers. | `src/lcli/app_mode/interactive.py` (`LcliPrompt.refresh_prompt`, `LcliPrompt._print_command_result`); `src/tests/integration/test_interactive_navigation.py` |
| R-38 | Low | The Sphinx architecture pages describe configuration features that were never built: `<vendor>/<module>` command trees, custom `config_path` layers, whitelist files and `local_cache`. | `docs/source/architecture/configuration.rst`; `docs/source/architecture/cache.rst` |
| R-39 | Low | `flex-cli <words>` starts the session as `bash -i -c <words>`, so bash runs only the first word and takes the others as `$0`, `$1` and so on: `flex-cli composer install --no-dev` runs `composer` without arguments. | `src/flex_framework/shell/bash.py` (`BashEmulator.emulate_bash`, `BashEmulator.run_bash`); `SimpleShellProxy.execute`. Reproduced with a fake `$SHELL`. |

## Decision

1. **The functional baseline.** The inventory below lists every user-visible capability of
   flex-cli 0.3.7, F-01 to F-52. Phase 4 keeps each one, changes it exactly as described by the
   deliberate changes C-01 to C-22, or removes it as described by D-01 to D-06. No other
   observable behavior of these features changes in Phase 4.
2. **Contract tests.** Before the code behind a feature is moved or rewritten, the feature has at
   least one contract test in `src/tests/contract/`, marked `@pytest.mark.feature("F-NN")`.
   Contract tests observe behavior from the outside, so that a rewrite doesn't change them:
   - through the console scripts, files and recorded calls of fake executables; or
   - through golden cases: data files with inputs and expected results, read by a thin adapter
     per implementation.
3. **Changing a contract test.** A contract test's expectations change only in the task that
   implements a listed C-NN or D-NN, and the commit message names it. When the target of a
   change is specified precisely here, the contract suite may assert it in advance with
   `xfail(strict=True, reason="C-NN: ...")`, and the implementing task removes the mark. Any
   other behavior change blocks the task (AGENTS.md, rule 3).
4. **New capabilities are additive.** The capabilities added by ADR-0010 to ADR-0012 (layers,
   plugins, configuration format version 2, aliases, sequences, interactive prefill) must not
   change features marked Keep.
5. **Deprecation windows.** Legacy spellings, options, command aliases and Python import paths
   keep working, with a deprecation warning, for one minor release
   ([ADR-0005](ADR-0005-single-product-layered-architecture.md)). Legacy configuration locations
   keep working for two minor releases ([ADR-0008](ADR-0008-xdg-filesystem-layout.md)). A
   deprecation warning is printed on stderr at most once per run.
6. **Migration notes.** Every C-NN and D-NN is described, with an example, in the release notes
   and in the user migration guide `docs/user/migrating-from-0.3.md`.
7. **Gaps.** A user-visible behavior that this inventory misses is treated as Keep. The task that
   discovers it adds a contract test without a feature marker, with a `# Gap:` comment, and
   reports it; a superseding ADR adds it to the inventory.

### Inventory

Dispositions: **Keep** (unchanged), **Change** (changed as described by the listed C-NN),
**Drop** (removed as described by the listed D-NN).

#### Configuration

| Id | Feature | Evidence | Disposition |
| --- | --- | --- | --- |
| F-01 | Three configuration layers merge, later ones winning: the package defaults (`src/lcli/config/commands.yml`), the user directory `~/.config/.lcli/` and the project directory `./.lcli/` in the cwd. | `src/lcli/app.py` (`App.__init__`) | Change C-01 |
| F-02 | Within a layer, `commands/<first argument>.yml` is read (every `commands/*.yml` when there is no argument), then `commands.yml`, which wins. | `App.get_config_files_by_namespace` | Change C-02 |
| F-03 | Merging: mappings merge recursively; lists and scalars from a later layer replace earlier ones. | `lcli.config.Config.overwrite`, `lcli.config.dict_merge` | Keep |
| F-04 | Every file is validated against `src/lcli/config/schema/commands.json`. An error prints the message, the key path and the file, and exits 1. | `App.construct_config_object`, `lcli.config.YamlConfigReader` | Change C-03 |
| F-05 | The merged configuration is cached. `-d` bypasses the cache and `lcli helper cache_clear` deletes it. | `src/lcli/cache.py`, `lcli.tools.helper.Helper.cache_clear` | Change C-04 |
| F-06 | Python modules in the cwd, in `./.lcli/` and in `~/.config/.lcli/` can be used by `lcli` and `function` commands. | `src/lcli/__main__.py` (`process_working_directory`), `App.init` | Change C-05 |
| F-07 | Application settings in the command files: `app_code`, `app_description`, `app_welcome_message`, `app_doc_header`, `app_help_message`, `app_space_separator`, `figlet_font`, `cli_info_ignore`, `cli_executable_path` and `cli_executable_name`. | `src/lcli/config/commands.yml`, `App`, `LcliPrompt` | Keep |

#### Command definitions

| Id | Feature | Evidence | Disposition |
| --- | --- | --- | --- |
| F-08 | A tree of commands of type `group`, `wrapper`, `cli`, `bash-script`, `lcli` or `function`, each with a `description`; `cli_code` renames a command. | `lcli.config.Command`, `lcli.config.CommandCollection` | Keep |
| F-09 | A group named `groups` is merged into its parent. When resolving a path, groups are transparent: the first word may name a command nested in any group (`lcli gitw` finds `groups/gitw`). | `Fire.build_commands_object_recursively`, `CommandCollection.get_command_by_path` | Keep |
| F-10 | `available_groups` and `available_commands` restrict the commands that are exposed; the value `all` allows every command. | `lcli.config.CommandsConfig` | Keep |
| F-11 | A `wrapper` command names its wrapper in `args.wrapper` (`base_wrapper` is built in). Its children become runnable commands, documented as `<description> (<command>)`. | `WrappersBuilder`, `lcli.command.wrappers.BashCommandWrapper` | Keep |
| F-12 | `cli` commands run `args.command` through `/bin/sh`, after the wrapper's `args.commands_prefix`, in `args.cwd` (default `.`). `bash-script` commands run `args.script`. | `CommandRunner.__call__` | Change C-06 |
| F-13 | Variables from `commands_defaults.<wrapper name>` replace `$name` and `${name}` in command strings; `$$` stands for `$`; a mapping value expands to `key value` pairs. | `CommandRunner.append_parameters_to_command`, `BashCommandWrapper` | Change C-07 |
| F-14 | Parameters: `input` (a text dialog), `list` and `autocomplete` (a prompt completing the static `choices`, or the output lines of `choices_cmd` stripped of the characters in `filter.strip`), and `config` (the variable at `config_path`, optionally `required`). Answers are appended in declaration order, formatted by `output_format` with `$name` and `$value`. | `lcli.command.input.ParametersReader`, `CommandRunner.append_parameters_to_command`, `lcli.input.prompt.AskQuestions` | Change C-07, C-08 |
| F-15 | Output modes: `implicit` streams the output and propagates a non-zero exit code; `list` returns the output lines (an empty list on failure); `json` parses the output. A command named `cli_info` always uses `list`. | `CommandRunner.__call__` | Keep |
| F-16 | `lcli` commands instantiate a Python class with the application object (tools subclass `lcli.tools.BaseTool`); `function` commands expose a callable or a class. Public methods and nested classes become subcommands, parameters become positional arguments or `--name` options, and return values are printed. | `lcli.command.builders.LcliBuilder`, `SimpleBuilder`; Fire | Change C-09 |
| F-17 | A tool may define `cli_info()` to supply the interactive prompt's information items. | `src/lcli/tools/git.py` (`Git.cli_info`), `LcliPrompt.refresh_prompt` | Keep |
| F-18 | Built-in commands `helper groups`, `helper commands` and `helper cache_clear`, and `--version`, which prints `Version: <version>`. | `src/lcli/config/commands.yml`, `src/lcli/tools/helper.py` | Change C-10, C-11 |
| F-19 | The Git tool `lcli.tools.git.Git`: `pull`, `fetch`, `commit`, `add`, `status`, `diff`, `save`, `amend`, `cp`, `push`, `branch`, `pwd` and `cli_info`. | `src/lcli/tools/git.py` | Keep |

#### Command line: `lcli` and `fcli`

| Id | Feature | Evidence | Disposition |
| --- | --- | --- | --- |
| F-20 | `lcli` and `fcli` are the same program. Without arguments they print the top-level groups and commands with their descriptions, and exit 0. | `pyproject.toml` (`[project.scripts]`); Fire | Change C-11 |
| F-21 | `lcli <path> [arguments]` runs a command; the path of a group or wrapper lists its commands. | `Fire.run`, `Fire.fire_expose` | Keep |
| F-22 | `-i`, `-v` and `-d` are recognized anywhere in the arguments, and `--cwd <dir>` sets the working directory. | `App.init_default_flags`, `src/lcli/__main__.py` | Keep |
| F-23 | `lcli <app_code> ...` is the same as `lcli ...`. | `Fire.run` | Keep |
| F-24 | Everything after a lone `-`, or the value of `--args`, is appended to the command line. | `Fire.run`, `CommandRunner.__call__` | Change C-12 |
| F-25 | A parameter named `-x` can be given as `--x <value>`. | `CommandRunner.append_parameters_to_command` | Change C-08 |
| F-26 | `lcli -- --help` prints help, and `lcli -- --completion` prints a bash completion script, which the flex `.bashrc` uses. | Fire; `src/flex_framework/shell/.bashrc` | Change C-13 |
| F-27 | Exit codes: a failing command's code; 130 on Ctrl-C; 1 with a message on unexpected errors; 1 with an install hint when the `ansible` extra is missing. | `src/lcli/__main__.py` | Keep |

#### Interactive mode

| Id | Feature | Evidence | Disposition |
| --- | --- | --- | --- |
| F-28 | `lcli -i [path]` starts interactive mode, optionally inside a command context. It clears the screen and shows a figlet banner of `app_code` (font `figlet_font`) and the welcome message. | `App.run`, `LcliPrompt.__init__` | Keep |
| F-29 | The prompt shows the app code, the current path and the items returned by the context's `cli_info`, unless the path is listed in `cli_info_ignore`. | `LcliPrompt.refresh_prompt` | Change C-15 |
| F-30 | Shortcuts: `/` (choose a subcommand, with Cancel and Reset), `/ <path>`, `<`, `//`, `///`, `z`, `q`, `x`, Ctrl-D, `?` and `help`. | `LcliPrompt` (`_COMMAND_MAPPING`, `do_*`) | Change C-17 |
| F-31 | Entering a name runs it in the current context; an empty line runs the current path. | `LcliPrompt.default`, `LcliPrompt.emptyline` | Keep |
| F-32 | Other input, such as a command with arguments, runs `<cli_executable_path>/<cli_executable_name> <path> <input>` through the shell. A configured command that fails is not run again. | `LcliPrompt._invoke_command`, `LcliPrompt._invoke_shell` | Change C-16 |
| F-33 | Tab completes commands at the top level and in the current context. | `LcliPrompt.complete`, `completenames`, `complete_command` | Change C-17 |
| F-34 | Results: list items one per line; `Done` or `With errors` for integer results; `With errors (exit code N)` for a failed command, after which the session continues. `Command: <path> <name>` is echoed unless `args.config.verbose` is false. | `LcliPrompt._print_command_result`, `LcliPrompt._invoke_command` | Change C-17 |

#### The `flex-cli` application

| Id | Feature | Evidence | Disposition |
| --- | --- | --- | --- |
| F-35 | `flex-cli` options: `-handler <path>`, `-cwd <dir>`, `-cex <executable>`, `--version` (prints `flex-cli <version>`) and `--help`. Other arguments go to the handler. Without `-handler`, it starts the shell session; extra arguments make the session run `bash -i -c <arguments>` (R-39). | `src/flex_framework/console/input.py`, `FlexCli.launch`, `BashEmulator.emulate_bash` | Change C-18 |
| F-36 | Handlers `flex/bash/emulator`, `flex/bash/proxy` and `flex/bash/standalone`. Errors are logged and mapped to exit codes: the exception's `exit_code`, 254 for general errors, 255 for unexpected ones. | `src/flex_cli/etc/env.py`, `FlexCli.launch`, `HandlerRouter` | Change C-14, C-18 |
| F-37 | Standalone executables: a script named after a command re-runs `$FLEX_CLI_EXE` (default `flex-cli`) as `<executable> <script name> <arguments> --cwd <script directory>`; `FLEX_CLI_DEBUG` prints the call and its exit code. | `src/flex_cli/application/cli.py` | Drop D-02 |
| F-38 | A Python API builds custom executables and handlers: `ApplicationBootstrap`, `SimpleApplicationRuner`, `extend_env_variables` and handler classes, as in the examples in `bin/stack/` and `bin/debug/`. | `src/flex_cli/application/__init__.py`, `src/flex_cli/etc/__init__.py`, `bin/` | Drop D-02 |
| F-39 | Logs: `~/.config/.lcli/log/lcli.log` (level set by `-v` and `-d`) and `~/.flex-cli/log/` (`application.log`, `debug.log`, `profiler.log`). | `src/lcli/utils.py`, `src/flex_framework/logger.py` | Change C-01 |

#### Shell environment

| Id | Feature | Evidence | Disposition |
| --- | --- | --- | --- |
| F-40 | `flex-cli` reads `./.env` and `./env/.env`, sourced by bash. Without `FLEX_CLI` set, it starts a plain interactive bash. | `BashEmulatorFlexAware.get_env_name`, `emulate_bash` | Keep |
| F-41 | The environment name is `FLEX_SHELL_ENV_NAME` (default `local`). `env/.env`, `env/<name>/.env` and `env/<name>/*.env` are sourced and exported. | `get_env_files`, `init_env_variables`, `read_environment_variables` | Keep |
| F-42 | `PATH` starts with `<cwd>/.flex-cli/cache/bin`, `<cwd>/bin` and `<cwd>/bin/stack`. `FLEX_SHELL_PROXY_LOCAL_PATH` and `FLEX_SHELL_PROXY_ENV_NAME` are exported. | `init_env_variables` | Keep |
| F-43 | Container proxies: each name in `FLEX_BASH_PROXY` with a `container` and an `executable` in `FLEX_BASH_PROXY_META` becomes a command running `docker-compose exec --workdir $FLEX_WORK_DIR <container> <executable> <arguments>`, where `CWD` in `FLEX_WORK_DIR` means `$PWD`. It retries without `--workdir` when the directory doesn't exist. Arguments are passed literally. | `init_bash_proxy_commands`, `src/flex_framework/shell/bash_proxy_symlink`, `SimpleShellProxy` | Change C-14, C-19 |
| F-44 | Alias proxies: an `alias` entry in the meta runs `<alias> "$@"` through bash. | `src/flex_framework/shell/bash_alias_symlink` | Keep |
| F-45 | Proxies also work outside the session, from the snapshots `.flex-cli/cache/bin/.env`, `PATH-flex.env` and `PATH-original.env`. | `save_env_to_local_cache_file`, the proxy scripts | Keep |
| F-46 | The session sources `~/.bashrc`, the flex `.bashrc` and `./env/.bashrc`; exports `FLEX_CLI=true`; prefixes the prompt with the environment name; loads completion scripts from `.flex-cli/cache/bin/bash_completion.d` (or `FLEX_BASH_COMPLETION_COMPAT_DIR`); and runs `FLEX_FIRST_COMMAND` once. | `src/flex_framework/shell/.bashrc`, `BashEmulator.emulate_bash` | Keep |
| F-47 | Reload: `flex_reload` renders `./env/.env.template` into `./env/.env` with `envsubst` and exits 115, which restarts the session with fresh variables. Also `switch_local`, `switch_dev`, `switch_env <name>` and `FLEX_RELOAD_FLAG`; an invalid `FLEX_BASH_PROXY_META` requests a reload. Any other exit ends `flex-cli` with code 0. | `.bashrc`, `emulate_bash`, `init_bash_proxy_commands` | Change C-14 |
| F-48 | Reload hooks run `lcli helper cache_clear`, regenerate `FLEX_BASH_PROXY_META` with `lcli string` from `./env/bash_proxy_meta.json`, and write completion scripts for `lcli` and `lcli lproject`. | `.bashrc` (`before_flex_reload`, `after_flex_reload`) | Change C-20 |
| F-49 | The shell proxy removes flex-cli's own `PATH` entries before running the target, so proxies don't call themselves. | `SimpleShellProxy.__init__` | Keep |

#### Integrations and platform

| Id | Feature | Evidence | Disposition |
| --- | --- | --- | --- |
| F-50 | Ansible (`flex-cli[ansible]`): a wrapper exposes the plays of a playbook that define `vars.lcli.id` and `vars.lcli.description` as commands running `ansible-playbook`. Without the extra, everything else works. | `src/flex_ansible/command/wrapper/ansible.py`, `src/lcli/command/__init__.py` | Change C-21 |
| F-51 | Python 3.11 or newer on Linux and macOS; the proxy scripts run on bash 3.2 and newer. | [ADR-0003](ADR-0003-supported-python-versions.md), `src/tests/unit/test_shell_scripts.py` | Keep |
| F-52 | The Docker image runs `flex-cli --version`, `lcli -- --help` and `fcli -- --help` without network access. | `Dockerfile`, `Makefile` (`docker-test`) | Keep |

### Deliberate changes

| Id | Features | Change | Reason |
| --- | --- | --- | --- |
| C-01 | F-01, F-39 | Locations follow ADR-0008 and ADR-0010: XDG user directories, project configuration in `.flex-cli/config/` with nested project layers, logs in `$XDG_STATE_HOME/flex-cli/log/`. `~/.config/.lcli/`, `./.lcli/` and `~/.flex-cli/` are still read, with a deprecation warning, and `flex-cli doctor --migrate` moves their content. | R-17 |
| C-02 | F-02 | Every `*.yaml` and `*.yml` file under `commands/`, at any depth, is read on every run in sorted path order, before the directory's root file (`commands.yml` in legacy directories), which still wins. What is read no longer depends on the first argument. | R-29 |
| C-03 | F-04 | Schemas are enforced as written (JSON Schema 2020-12, with the validator chosen explicitly). `list_type` becomes optional. A command that can't be built is a validation error instead of being dropped. Errors name the file, line and key path and exit 2, and the built-in commands keep working while the configuration is invalid. | R-27, R-28 |
| C-04 | F-05 | The cache becomes a JSON file in the XDG cache directory. It is invalidated when a source file is added, removed or changed (path, size or modification time), or when flex-cli or a plugin changes version. `--no-cache` and `-d` bypass it; `flex-cli cache clear` and `helper cache_clear` delete it. | R-26, R-10 |
| C-05 | F-06 | Python code is imported only from installed packages, package plugins and trusted directories. `flex-cli trust` trusts a directory; user and system configuration directories are trusted implicitly. Commands whose code isn't trusted fail with exit 2 and a hint; other commands keep working. | R-09, [ADR-0006](ADR-0006-safe-process-execution.md) |
| C-06 | F-12 | `cli` and `bash-script` commands work anywhere in the tree, not only inside a wrapper. | R-28 |
| C-07 | F-13, F-14 | In format-1 command strings, an unknown `$name` is a configuration error that suggests `$$name`, and list variables render space-separated. Parameter values are inserted shell-quoted and are never read as templates. | R-32, R-07 |
| C-08 | F-14, F-25 | A parameter value given on the command line, by an alias or through an environment variable is not prompted for. Prompts are inline instead of full-screen dialogs. Cancelling a prompt exits 130 without running the command. A missing required value exits 2 with a message, and so does any missing value when prompting isn't possible (`--no-input`, or no terminal). | R-30, R-31 |
| C-09 | F-16 | Python objects are exposed by introspection on Click instead of Fire. Kept: method and nested-class subcommands, positional arguments, `--name` options (spelled with dashes or underscores), boolean flags, Fire's parsing of unannotated values (Python literals, otherwise text) and Fire's result printing ([ADR-0011](ADR-0011-command-model-and-configuration-format-version-2.md)). | R-19 |
| C-10 | F-18 | Management commands are built in: `cache`, `completion`, `config`, `doctor`, `help`, `plugins`, `proxy`, `shell`, `trust` and `version`. These names are reserved: a configured command with a reserved name is ignored with a warning. `helper groups`, `helper commands` and `helper cache_clear` stay as deprecated aliases. | ADR-0010 |
| C-11 | F-18, F-20 | Help is rendered by Click; command names, nesting and descriptions are unchanged. `--version` prints `flex-cli <version>` whatever the program name. | R-19 |
| C-12 | F-24 | `--` separates pass-through arguments, which are passed literally, as separate arguments, and are never re-read by a shell. A lone `-` still works, with a deprecation warning. `--args` is unchanged. | R-07 |
| C-13 | F-26 | `--help` replaces `-- --help`, and `flex-cli completion` with `bash`, `zsh` or `fish` replaces `-- --completion`. The old spellings keep working with a deprecation warning. | R-19 |
| C-14 | F-36, F-43, F-47 | Exit codes propagate everywhere: the shell session's exit status (except 115, which reloads), 130 when a proxy is interrupted, and 1 for errors that have no exit code. Usage and configuration errors exit 2. | R-35, [ADR-0006](ADR-0006-safe-process-execution.md) |
| C-15 | F-29 | A context without `cli_info` shows no information, instead of running `<executable> <group> cli_info` in a shell. | R-37 |
| C-16 | F-32 | Input is parsed as a command line within the current context and runs in-process, with its arguments. Only when its first word is not a command there does it fall back, in order, to the base command of the context's wrapper (`args.command`), to `cli_executable_path` and `cli_executable_name`, and finally to an "unknown command" message with suggestions. | R-03 |
| C-17 | F-30, F-33, F-34 | Interactive mode runs on prompt_toolkit. An inline menu replaces the full-screen chooser (Cancel and Reset stay). Completion shows descriptions, options and parameter values. Each project gets a persistent history with search and suggestions. Results of every type are printed with the command-line rules. | R-37, R-19 |
| C-18 | F-35, F-36 | `flex-cli shell` and `flex-cli proxy` replace handler paths. `-handler`, `-cwd` and `-cex` keep working as legacy options; the generated proxy scripts use the new form. `flex-cli shell -- <command> [arguments]` runs the whole command, with its arguments, inside the session environment and exits with its status. The legacy form `flex-cli <words>`, when the first word is not a command, does the same, with a deprecation warning. | [ADR-0007](ADR-0007-explicit-composition-root.md), R-39 |
| C-19 | F-43 | The container proxy exits with the proxied command's status and shows its stderr while it runs; it still detects a missing work directory for the retry. | R-34 |
| C-20 | F-48 | Reload hooks call `flex-cli cache clear` and `flex-cli completion bash`. The project-specific steps (`lcli string`, `lcli lproject`) run only when those commands exist. | R-36 |
| C-21 | F-50 | Ansible becomes a package plugin. Generated commands pass the play's own tags instead of the hard-coded `--tags=security,performance,db_servers`. | R-14 |
| C-22 | All styled output | Colors and styles come from rich instead of blessings. `NO_COLOR`, `--no-color` and output that isn't a terminal disable them. | R-19 |

### Removals

| Id | Features | Removed | Replacement |
| --- | --- | --- | --- |
| D-01 | F-11 | Custom wrapper classes named by import path in `commands_wrappers` (`handler`, `builder`, `args_config`). | `base_wrapper` and the Ansible wrapper keep working through built-in mappings. Other wrapper classes become command kinds of a plugin (ADR-0010); configuration that names them reports an error with this hint. |
| D-02 | F-37, F-38 | The pinject-based Python API: `ApplicationBootstrap`, `SimpleApplicationRuner`, `extend_env_variables`, handler classes and handler class paths, and the `bin/stack` and `bin/debug` scripts built on them. | Commands of kind `exec`, `shell` and `python`, aliases and plugins. For one minor release, shims keep the patterns used in `bin/stack/` working, including standalone executables, with exit codes propagated (C-14). |
| D-03 | F-20, F-21, F-24, F-26 | Fire-only behavior: Fire's flags after `--` (`--interactive`, `--trace`, `--separator`, `--verbose`), call chaining, and listing the non-callable attributes of Python objects. | None. |
| D-04 | F-18, F-33 | The `h()` completion convention of tools, and the placeholder commands `-i` and `-v` in the command tree together with `lcli.app_mode.interactive.run`. | Completion comes from the command model. The `-i` and `-v` flags stay (F-22). |
| D-05 | F-19 | Sample configurations, the sample `Calculator` tool and the XML prototypes inside the package (`src/lcli/config/samples/`, `src/lcli/tools/sample_tool.py`). | Samples move to `docs/examples/` and the test fixtures. The Git tool stays (F-19). |
| D-06 | F-14 | The `env` parameter type and the `validate` parameter key, which were never implemented (R-33). | They are ignored with a deprecation warning. Format 2 adds the parameter keys `env` and `type` (ADR-0011). |

## Consequences

- Phase 4 has an explicit, reviewable compatibility contract. Agents can tell an intended change
  from a regression, and every behavior change is traceable to a C-NN or D-NN and appears in the
  release notes.
- The contract suite must exist before the code moves (PLAN-0004). Golden cases need one small
  adapter per implementation while old and new code coexist.
- Fixes for the defects above wait for the task that implements their change. This is
  intended: each fix changes a contract test visibly.
- Compliance: `src/tests/contract/test_inventory.py` fails when a feature that isn't dropped has
  no contract test, or when a test names an unknown feature. Reviewers check that every changed
  contract test cites a C-NN or D-NN.

## Alternatives considered

- **Rely on the PLAN-0003 characterization tests.** They exercise internal classes that Phase 4
  deletes, so they can't show that the rewritten components behave the same.
- **Freeze all current behavior.** This would keep defects that users would never choose, such
  as swallowed exit codes (R-34, R-35) and the stale cache (R-26).
- **Start a clean 1.0 without compatibility.** This would break existing projects' environment
  files, proxies and command files, which are the reason people use flex-cli.
