---
id: ADR-0010
title: Layered configuration and plugins
status: accepted
owner: georgebabarus
created: 2026-11-29
updated: 2026-11-29
supersedes: []
approval:
  by: georgebabarus
  date: 2026-11-29
  digest: "sha256:ccdb410e81667ea8cc0556d7fcbe5927542b6032d682f9a9a2174460c4896f97"
---

# ADR-0010: Layered configuration and plugins

## Context

The most important capability of flex-cli is a local command hub: people describe commands and
settings in files at several places on their computer and get one CLI that unifies them. Today:

- `lcli` merges three fixed layers, package defaults, `~/.config/.lcli/` and `./.lcli/` in the
  cwd (F-01 to F-03 in [ADR-0009](ADR-0009-functional-baseline-for-the-architecture-consolidation.md)).
  There is no system layer, no way to share a team's command set, and no layer for a parent
  directory of the cwd, so a monorepo's sub-project can't build on the repository's commands.
- Which files are read depends on the first argument, nested files are ignored (R-29), and the
  cache returns stale results (R-26).
- Extensions are Python classes named by import path (`commands_wrappers`, `lcli` and
  `function` commands), imported after adding the cwd and configuration directories to
  `sys.path` (R-09).
- `flex-cli` computes its own configuration directories (`/etc/flex-cli`, `~/.config/flex-cli`,
  `./.flex-cli/config`) and has a permission-checking file discovery (`FileDiscovery` refuses
  files that other users can write), but only the `bin/debug` example uses them
  (`src/flex_framework/application/__init__.py`, `src/flex_framework/config/discover/__init__.py`,
  `src/flex_framework/filesystem.py`).
- The Sphinx pages describe a modular design with `<vendor>/<module>` trees and custom
  configuration paths that was never built (R-38).

[ADR-0005](ADR-0005-single-product-layered-architecture.md) decides that optional integrations
are plugins found through the `flex_cli.plugins` entry-point group.
[ADR-0006](ADR-0006-safe-process-execution.md) requires an explicit opt-in for project-local
Python code. [ADR-0008](ADR-0008-xdg-filesystem-layout.md) decides the user, system and project
directories and their precedence. Still undecided: what a configuration directory contains, how
layers compose beyond one directory per level, how plugins can live in plain directories, what
happens on conflicts and errors, what is trusted, and how caching stays correct. The command
format itself is [ADR-0011](ADR-0011-command-model-and-configuration-format-version-2.md).

## Decision

1. **Configuration directories.** Every source of configuration is a configuration directory
   with the same layout. All parts are optional.

   | Path | Content |
   | --- | --- |
   | `config.yaml` | The root file: settings, includes, variables, aliases and commands |
   | `commands/` | Command files, `*.yaml` and `*.yml`, at any depth |
   | `plugins/<name>/` | Directory plugins (rule 7) |

   All files use the format of ADR-0011 (version 1 or 2). Within a directory, the files under
   `commands/` merge in sorted relative-path order, then the root file, which wins. A legacy
   `lcli` directory is read the same way, with `commands.yml` as its root file.
2. **Layers.** Configuration directories form an ordered list of layers. Later entries win.

   | Order | Layer | Directories |
   | --- | --- | --- |
   | 1 | Built-in | Defaults shipped inside `flex_cli` |
   | 2 | Package plugins | Directories that installed plugins register (rule 6), by distribution name |
   | 3 | System | `flex-cli/` in each `$XDG_CONFIG_DIRS` entry (default `/etc/xdg`), last entry first, then `/etc/flex-cli/` |
   | 4 | User | The legacy `~/.config/.lcli/`, then `$XDG_CONFIG_HOME/flex-cli/` |
   | 5 | Project | Every `<dir>/.flex-cli/config/` from the outermost ancestor of the cwd down to the cwd. `$HOME` and its ancestors are never included. The walk stops early at a directory whose root file sets `root: true`. The legacy `<cwd>/.lcli/` comes right before the cwd's own directory. |
   | 6 | Extra | The directories in `FLEX_CLI_CONFIG_PATH` (separated by `:`), then the `--config-dir` options, in the given order |
   | 7 | Environment | `FLEX_CLI_*` variables (settings only, rule 12) |
   | 8 | Command line | Global options (settings only) |

   The nearest project directory is the project root of ADR-0008. It holds the project cache,
   and commands can refer to it (ADR-0011).
3. **Includes.** A root file may list `include:` directories, relative to the file's directory,
   with `~` expanded. Each included directory is merged immediately before the directory that
   includes it, so the including directory can override it. Includes may nest. A cycle is an
   error; a missing included directory is a warning. Includes are how a team shares a command
   set, for example from a cloned repository.
4. **Merging.** Layers merge into one document. Mappings merge key by key, recursively; lists
   and scalars from a later layer replace earlier ones; a key set to `null` removes it. Commands
   merge by path, so a layer can change one field of a command (its description, a parameter
   default) without repeating the rest. Every merged value records its provenance: the file,
   the line and the layer. `flex-cli config explain <path>` shows the effective value and every
   file that contributed to it. `flex-cli config paths` lists every layer in order, with its
   status: found, missing, or skipped and why.
5. **Validation and errors.** Each file is validated against the schema of its format version
   before merging. Then the merged result is checked: references, unknown command kinds and
   reserved names. Errors name the file, the line and the key path. When any file is invalid,
   the configured commands are unavailable: running one exits 2 and lists the errors, while
   the built-in commands (`config`, `doctor`, `help`, `shell`, `version` and the others in
   rule 8) keep working. Warnings, such as deprecated keys, missing includes or ignored reserved
   names, are printed on stderr once per run.
6. **Package plugins.** An installed distribution registers an object in the
   `flex_cli.plugins` entry-point group. At startup flex-cli loads it and calls
   `register(registry)`. Through the registry, a plugin can:
   - add configuration directories, for example YAML commands shipped in the package (layer 2);
   - add command kinds (ADR-0011), each with a JSON Schema for its fields;
   - add choice providers, which supply parameter values for completion and prompts.

   The plugin API is the public module `flex_cli.plugins`. It has an integer `API_VERSION`, and
   each plugin declares the API versions it supports. A plugin that is incompatible or fails to
   load is skipped with one warning that names it, and only its commands are unavailable.
   `flex-cli plugins list` shows every plugin with its origin, version and status.
7. **Directory plugins.** A configuration directory that contains a `plugin.yaml` manifest is
   a directory plugin:

   ```yaml
   name: docker-tools            # required, unique, lowercase letters, digits and dashes
   version: 1.2.0                # required
   description: Docker helpers   # optional
   requires: ">=0.4"             # optional PEP 440 specifier for the flex-cli version
   python: python                # optional directory for the plugin's Python code (rule 9)
   entry: docker_tools:plugin    # optional object registered like a package plugin (rule 6)
   bin: bin                      # optional directory added to PATH for the plugin's commands
   ```

   Every subdirectory of a configuration directory's `plugins/` is included like an `include:`
   of that directory (rule 3). A directory listed in `include:` may itself be a plugin. The
   setting `plugins.disabled` lists plugin names to skip. When two plugins have the same name,
   the later one wins, with a warning. A directory plugin without Python code needs no trust.
8. **One command tree.** All layers produce a single command tree. The built-in management
   commands `cache`, `completion`, `config`, `doctor`, `help`, `plugins`, `proxy`, `shell`,
   `trust` and `version` are reserved: a configured command with a reserved name is ignored,
   with a warning, as git ignores aliases that hide its own commands. Each command keeps its
   provenance, which `--help` shows in verbose mode.
9. **Trust for code.** Configuration files are data: loading them runs no code, and their
   commands run only when invoked, like the targets of a Makefile. Python code from a directory
   is imported only when that directory is trusted. This covers modules in legacy `.lcli`
   directories and in the cwd, the `python` and `entry` of directory plugins, and `python`
   commands whose code lives in such a directory.
   - Directories in the user and system layers are trusted implicitly.
   - Any other directory is trusted with `flex-cli trust [DIR]`, which stores its resolved
     path in `$XDG_STATE_HOME/flex-cli/trust.json`. `flex-cli trust --revoke DIR` removes it.
   - A trusted directory is appended to `sys.path` for the current process only, and is listed
     in verbose output.
   - Commands that need untrusted code are still listed, marked as not trusted. Running one
     exits 2 with the `flex-cli trust` hint.
10. **Ownership and permissions** (POSIX). Configuration files and directories that every user
    can write are skipped with a warning, as `FileDiscovery` did. In the project and extra
    layers, a directory owned by a user other than the current user or root is skipped with a
    warning unless it is trusted. This is the protection git gives with `safe.directory`.
11. **Caching.** Finding the files (listing directories and reading their size and modification
    time) runs on every invocation. Parsing, validating and merging are cached. The merged
    result, with provenance, is stored as JSON in `$XDG_CACHE_HOME/flex-cli/config/`. The key
    covers the flex-cli version, the installed plugin distributions and their versions, and the
    path, size and modification time of every file found. A warm run parses no YAML. Deleting
    the cache is always safe; `--no-cache` and `-d` skip it; an unreadable entry is ignored and
    rebuilt.
12. **Settings.** The `settings` section of the merged document, then the environment variables
    `FLEX_CLI_<SECTION>_<KEY>` (for example `FLEX_CLI_INTERACTIVE_CONFIRM=false`), then the
    global options produce the immutable, typed settings object of
    [ADR-0007](ADR-0007-explicit-composition-root.md). Unknown settings keys are warnings, so
    that newer configuration still loads in older versions.

## Consequences

- Users can override anything locally, teams can share command sets through includes and
  directory plugins, and nested projects build on their parents. `config explain` and
  `config paths` make the result understandable.
- The main use case, commands defined in files on the computer, needs no Python packaging.
  Python packages remain the way to ship code-heavy integrations such as Ansible.
- Every run lists directories and reads file metadata. Parsing happens only after a change.
- Security: code needs trust, data doesn't. Ownership and permission checks reduce the risk of
  shared directories. Shell commands from a project's files still run when the user invokes
  them, as with Makefiles; the user documentation says so.
- This ADR extends ADR-0008: the nearest project directory stays the project root, and the outer
  project directories become additional, lower-priority layers.
- Out of scope, possible later: a plugin installer (for example `flex-cli plugins install
  <git URL>`) and a plugin index.
- Compliance: tests cover the layer order with overridden `XDG_*` variables, `HOME` and nested
  projects; includes and cycles; `null` removal and provenance; the trust, ownership and
  permission checks; cache invalidation; and plugin failure isolation. Import-linter keeps
  `flex_cli.plugins` free of user-interface libraries.

## Alternatives considered

- **Keep the lcli model** (three fixed layers, file names tied to the first argument). No
  system, team or nested-project layers; stale results (R-26); extensions only through import
  paths (R-09).
- **Plugins only as Python packages.** This would exclude the main use case, commands defined
  in files on the computer, and force small team command sets to be packaged and installed.
- **Executable plugins on `PATH`** (`flex-cli-<name>`, as git and kubectl do). Simple, but they
  get no shared command tree, help, completion or prompts. They can be added later as a command
  kind.
- **TOML or JSON configuration files.** Users have YAML files today. The format version of
  ADR-0011 leaves room for other formats later.
- **Only the nearest project directory** (ADR-0008 alone). Sub-projects couldn't build on their
  repository's commands without copying them.
- **A content hash of every file as the cache key.** It would mean reading every file on every
  run. Path, size and modification time are what build tools such as make rely on.
