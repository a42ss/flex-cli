# Architecture overview

This document describes flex-cli **as it is** (version 0.3.7, reviewed 2026-11-28 and updated
after PLAN-0001 to PLAN-0003) and the **target** direction set by the ADRs in
[decisions/](decisions/). Findings R-01 to R-25 are in the
[baseline review](../reviews/2026-11-28-baseline-review.md); R-26 to R-39 are in
[ADR-0009](decisions/ADR-0009-functional-baseline-for-the-architecture-consolidation.md), which
also lists every user-visible feature (F-01 to F-52) that the Phase 4 consolidation preserves.
Check the current status of every ADR and plan with `make specs-list`.

## 1. Purpose and context

flex-cli is a local developer-productivity tool. It gives a team's day-to-day scripts and CLIs one
documented, discoverable entry point, and it wraps per-project shell environments, for example to
run tools inside docker-compose containers as if they were local.

```mermaid
flowchart LR
  dev([Developer]) -->|lcli / fcli| lcli[lcli app]
  dev -->|flex-cli| flex[flex-cli app]
  lcli -->|reads| cfg[(YAML command configs)]
  lcli -->|runs| scripts[Project scripts and CLIs]
  flex -->|starts| bash[Interactive bash session]
  bash -->|proxy scripts call| flex
  flex -->|docker-compose exec| ctr[(Containers)]
  lcli -. optional extra .-> ansible[Ansible playbooks]
```

## 2. Packages (as-is)

| Package | Role | Main modules |
| --- | --- | --- |
| `src/lcli/` | Legacy CLI (`lcli`, `fcli`): Fire mode, interactive mode, YAML command DSL | `app.py`, `config.py`, `app_mode/`, `command/`, `input/`, `tools/` |
| `src/flex_cli/` | `flex-cli` entry point and handlers | `__main__.py`, `application/`, `handler/`, `etc/env.py` |
| `src/flex_framework/` | Framework: DI, configuration, console input, handler routing, logging, shell emulation | `object_manager.py`, `config/`, `console/`, `logger.py`, `shell/` |
| `src/flex_ansible/` | Optional Ansible integration | `command/wrapper/ansible.py` |

The import dependencies form cycles between the stacks (R-14), and the core imports the optional
integration (R-01):

```mermaid
flowchart TD
  lcli --> flex_framework
  flex_framework -->|api/command.py| lcli
  lcli -->|command/__init__.py| flex_ansible
  flex_ansible --> lcli
  flex_ansible --> ansible[(ansible, optional)]
  flex_cli --> flex_framework
```

## 3. Runtime flows (as-is)

### 3.1 `lcli` in Fire mode

1. `lcli.__main__.main` takes `--cwd` out of `sys.argv` and appends the cwd to `sys.path`.
2. `App` takes the flags `-i` (interactive), `-v` (verbose) and `-d` (debug) out of `sys.argv`,
   and logs to `~/.config/.lcli/log/lcli.log`.
3. Command configuration is loaded and merged, with later sources winning:
   1. the package defaults (`src/lcli/config/commands.yml`);
   2. `~/.config/.lcli/commands.yml` and `~/.config/.lcli/commands/<first-arg>.yml`;
   3. `./.lcli/commands.yml` and `./.lcli/commands/<first-arg>.yml`.

   Each file is validated against `src/lcli/config/schema/commands.json`, but the schema's
   `if`/`then` rules are ignored (R-27). Only `.yml` files directly in `commands/` are read
   (R-29). The merged result is cached in a `shelve` database under `~/.config/.lcli/cache`. The
   entry is meant to expire after 24 hours but never does, and edits aren't detected, so changes
   need `-d` (which bypasses the cache) or `lcli helper cache_clear` (R-26).
4. `Fire.run` builds a `ManualWrapper` tree with `CommandBuilderFactory`, using one builder per
   command type (`lcli`, `function`, `wrapper`), and hands it to `fire.Fire`. Entries that no
   builder handles are dropped with a warning in the log file only (R-28).
5. `CommandRunner` executes commands with `shell=True`, after optional parameter wizards
   (`ParametersReader`, prompt_toolkit dialogs), and propagates the exit code of `implicit`
   commands. Values given on the command line are still prompted for (R-30).

### 3.2 `lcli -i` (interactive mode)

`LcliPrompt` (a `cmd.Cmd`) lets the user navigate command paths with completion and shortcuts:

| Shortcut | Action |
| --- | --- |
| `/` | Choose a subcommand |
| `<` | Go up one level |
| `//` | Reset the command path |
| `///` | Reset and change the command |
| `z` | Clear the screen |
| `q` | Quit |
| `?` | Show help |

Input that isn't a configured command falls back to `<lcli executable> <path> <input>` run
through the shell.

### 3.3 `flex-cli`

1. `flex_cli.__main__.main` creates the `ApplicationBootstrap` from the `params` dictionary in
   `src/flex_cli/etc/env.py`. The dictionary holds the DI modules and binding specs, the handler
   map, the logger definitions and directory settings.
2. `ObjectManagerFactory` builds the pinject object graph. The binding specs bind:
   - the `Deployment` configuration;
   - the `Input` singleton (argparse: `-handler`, `-cwd`, `-cex`, `--version`, `--flush-cache`);
   - three file loggers in `~/.flex-cli/log/`.
3. `FlexCli.launch` asks `HandlerRouter` for the handler at the `-handler` path (for example
   `flex/bash/proxy`). With no handler given, it uses the default handler, `BashEmulator`.
4. The handler returns a `CliResponse`, which prints its content and exits with its code.

### 3.4 Bash emulator and proxies

`BashEmulatorFlexAware.emulate_bash` runs a loop:

1. Read `./.env` and `./env/.env` through bash. The environment name `FLEX_SHELL_ENV_NAME`
   defaults to `local`. If `FLEX_CLI` is not set by the environment or these files, start a plain
   interactive bash and stop.
2. Load `env/.env`, `env/<name>/.env` and `env/<name>/*.env`, and prepend `.flex-cli/cache/bin`,
   `bin` and `bin/stack` to `PATH`.
3. Generate proxy commands in `.flex-cli/cache/bin` from `FLEX_BASH_PROXY` and the JSON in
   `FLEX_BASH_PROXY_META`:
   - container proxies are symlinks to `bash_proxy_symlink`;
   - aliases are symlinks to `bash_alias_symlink`.
4. Save the changed variables and `PATH` snapshots, then start `bash` with an init file that
   sources `~/.bashrc` and the flex `.bashrc`. The flex `.bashrc` provides `flex_reload`,
   `switch_env`, the prompt prefix and completion loading.
5. Exit code 115 from the shell means "reload": go back to step 1.

```mermaid
sequenceDiagram
  participant U as User in flex bash
  participant P as proxy script (bash)
  participant F as flex-cli -handler flex/bash/proxy
  participant D as docker-compose
  U->>P: composer install
  P->>F: flex-cli -handler flex/bash/proxy -cex docker-compose exec --workdir W app composer install
  F->>D: docker-compose exec ... (shell=True, R-07)
  D-->>U: output and exit code
```

Since PLAN-0001, the proxy scripts run on bash 3.2 and newer, and the proxy handler passes
arguments to the shell quoted. A proxied command that fails still makes the proxy script exit 0
without showing its stderr (R-34), and extra arguments to `flex-cli` run only their first word
(R-39).

## 4. Configuration models (as-is)

- **The `lcli` command DSL** (`src/lcli/config/schema/commands.json`, samples in
  `src/lcli/config/samples/`):
  - `commands` is a tree of entries with a `type`: `group`, `wrapper`, `cli`, `lcli`,
    `function` or `bash-script`.
  - `args` holds `command`, `cwd`, `config.output` (`implicit`, `list` or `json`) and `params`.
    Params are wizard inputs with types, choices, `choices_cmd` and `output_format`.
  - The top level also has `commands_wrappers`, `available_groups` and `available_commands`.
- **The `flex-cli` params dictionary** (`src/flex_cli/etc/env.py`) holds `dirs`, `input`,
  `default_handler`, `handlers`, `logger` and `di`. Its `configuration` key is unused and
  malformed (R-12).

## 5. Filesystem footprint (as-is)

| Location | Written by | Content |
| --- | --- | --- |
| `~/.config/.lcli/cache/` | `lcli` | Merged-configuration cache (shelve) |
| `~/.config/.lcli/log/lcli.log` | `lcli` | Log |
| `~/.flex-cli/log/` | `flex-cli` | Application, debug and profiler logs |
| `./.flex-cli/cache/bin/` | Bash emulator | Proxy symlinks, `.env` snapshots, completion |
| `./.lcli/`, `./.flex-cli/config/` | User | Project configuration |

ADR-0008 replaces these with an XDG layout (R-17).

## 6. Cross-cutting concerns

- **Errors.** `FlexExceptionInterface` carries `error_code` and `exit_code` (`GeneralException`
  exits 254, `UnexpectedException` exits 255). `lcli` has its own `LcliException`,
  `BuilderException` and `CommandException`.
- **Logging.** File loggers are created eagerly, at DI time (R-16).
- **Process execution.** `shell=True` is used throughout (R-07, R-08); see ADR-0006.

## 7. Target architecture (proposed)

The proposed ADRs define where the codebase is heading. They take effect once accepted.

| Concern | Decision |
| --- | --- |
| Python support | [ADR-0003](decisions/ADR-0003-supported-python-versions.md): CPython 3.11 or newer, every supported version tested |
| Packaging and toolchain | [ADR-0004](decisions/ADR-0004-packaging-and-toolchain.md): PEP 621, hatchling, uv, ruff, mypy, bandit, pytest, the Makefile as the single interface, trusted publishing |
| Structure | [ADR-0005](decisions/ADR-0005-single-product-layered-architecture.md): one `flex_cli` package in layers, optional integrations as entry-point plugins |
| Process execution | [ADR-0006](decisions/ADR-0006-safe-process-execution.md): argument vectors, explicit shell use, exit codes propagate, no implicit `sys.path` imports |
| Wiring | [ADR-0007](decisions/ADR-0007-explicit-composition-root.md): explicit composition root, typed settings, no singletons or import-time side effects |
| Filesystem | [ADR-0008](decisions/ADR-0008-xdg-filesystem-layout.md): XDG user directories, `.flex-cli/` project directory, defined precedence |
| Compatibility | [ADR-0009](decisions/ADR-0009-functional-baseline-for-the-architecture-consolidation.md): the 52 features to preserve, the deliberate changes and removals, contract tests before code moves |
| Configuration and plugins | [ADR-0010](decisions/ADR-0010-layered-configuration-and-plugins.md): configuration directories in layers (built-in, package plugins, system, user, includes, nested projects, extra), merging with provenance, directory and package plugins, trust for code, a JSON cache |
| Command model | [ADR-0011](decisions/ADR-0011-command-model-and-configuration-format-version-2.md): typed model, configuration format 2 next to format 1, safe templates, pre-filled values, aliases, sequences, invocations |
| User interface | [ADR-0012](decisions/ADR-0012-terminal-interface-on-click-prompt-toolkit-and-rich.md): Click, prompt_toolkit and rich behind one entry point; interactive mode with completion, history, forms and saved shortcuts |

```mermaid
flowchart TD
  ui[flex_cli.ui<br/>entry point, Click command line, interactive mode, prompts, output] --> commands[flex_cli.commands<br/>command model, format readers, tree, kinds, runners]
  ui --> shell[flex_cli.shell<br/>env files, bash session, proxies]
  ui --> plugins[flex_cli.plugins<br/>plugin API, package and directory plugins, trust]
  ui --> core[flex_cli.core<br/>paths, configuration loading, settings, errors, logging, process]
  commands --> plugins
  commands --> core
  shell --> core
  plugins --> core
  ext[[Installed plugins via entry points<br/>for example the ansible extra]] -.-> plugins
  dirs[[Configuration directories<br/>commands, includes, directory plugins]] -.-> core
```

### 7.1 Configuration layers (ADR-0010)

Every layer is one or more configuration directories with the same layout (`config.yaml`,
`commands/`, `plugins/<name>/`). Later layers win; mappings merge key by key, and `null` removes
a key.

```mermaid
flowchart LR
  b[Built-in] --> m((merge))
  p[Package plugins] --> m
  s["System<br/>$XDG_CONFIG_DIRS, /etc/flex-cli"] --> m
  u["User<br/>~/.config/.lcli (legacy), $XDG_CONFIG_HOME/flex-cli"] --> m
  j["Projects, outermost to cwd<br/>dir/.flex-cli/config, ./.lcli (legacy)"] --> m
  x["Extra<br/>FLEX_CLI_CONFIG_PATH, --config-dir"] --> m
  m --> t[One command tree<br/>with provenance]
  e["FLEX_CLI_* variables and options"] --> st[Typed settings]
  m --> st
```

Each directory may `include:` others (for example a team's shared repository), which merge just
before it, and each `plugins/<name>/` subdirectory with a `plugin.yaml` is a directory plugin.

### 7.2 From files to a running command (ADR-0011, ADR-0012)

```mermaid
flowchart LR
  f[Format 1 and 2 files] --> r[Readers and schemas] --> mg[Merged document] --> tr[Command tree]
  tr --> cl[Command line]
  tr --> im[Interactive mode]
  cl --> inv[Invocation<br/>path, values, arguments]
  im --> inv
  inv --> k[Kind runner<br/>exec, shell, python, sequence, alias, plugin kinds]
  k --> pr[flex_cli.core.process]
```

Values are resolved from the command line, environment variables, remembered values and
defaults before anyone is prompted; interactive mode pre-fills its prompts with them and shows
the complete command line to confirm or edit. Because every run is an invocation that needs no
terminal, scripts, CI and a future task scheduler can run the same commands.

## 8. Decision records

| ADR | Title |
| --- | --- |
| [ADR-0001](decisions/ADR-0001-record-architecture-decisions.md) | Record architecture decisions as sealed ADRs |
| [ADR-0002](decisions/ADR-0002-spec-driven-agent-implemented-development.md) | Spec-driven, agent-implemented development |
| [ADR-0003](decisions/ADR-0003-supported-python-versions.md) | Supported Python versions |
| [ADR-0004](decisions/ADR-0004-packaging-and-toolchain.md) | Packaging and developer toolchain |
| [ADR-0005](decisions/ADR-0005-single-product-layered-architecture.md) | Single product with a layered architecture and plugin boundary |
| [ADR-0006](decisions/ADR-0006-safe-process-execution.md) | Safe process execution |
| [ADR-0007](decisions/ADR-0007-explicit-composition-root.md) | Explicit composition root instead of a DI container |
| [ADR-0008](decisions/ADR-0008-xdg-filesystem-layout.md) | XDG-compliant filesystem layout |
| [ADR-0009](decisions/ADR-0009-functional-baseline-for-the-architecture-consolidation.md) | Functional baseline for the architecture consolidation |
| [ADR-0010](decisions/ADR-0010-layered-configuration-and-plugins.md) | Layered configuration and plugins |
| [ADR-0011](decisions/ADR-0011-command-model-and-configuration-format-version-2.md) | Command model and configuration format version 2 |
| [ADR-0012](decisions/ADR-0012-terminal-interface-on-click-prompt-toolkit-and-rich.md) | Terminal interface on Click, prompt_toolkit and rich |
