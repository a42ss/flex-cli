---
id: PLAN-0007
title: Add the plugin system and move Ansible into a plugin
status: approved
owner: georgebabarus
created: 2026-11-29
updated: 2026-11-29
adrs: [ADR-0005, ADR-0006, ADR-0009, ADR-0010, ADR-0011]
depends_on: [PLAN-0006]
approval:
  by: georgebabarus
  date: 2026-11-29
  digest: "sha256:b28f44a78f614c1fd39a0b2dc905a88c69324b2668f9288e855f1f6df56ea78b"
---

# PLAN-0007: Add the plugin system and move Ansible into a plugin

## Context

Plugins are the second half of flex-cli's most important capability: extending one command
tree from packages and from directories on the computer
([ADR-0010](../architecture/decisions/ADR-0010-layered-configuration-and-plugins.md), rules 6
to 10, and [ADR-0005](../architecture/decisions/ADR-0005-single-product-layered-architecture.md)).
Today:

- Builders register in a class-level list (`CommandBuilderFactory` in
  `src/lcli/command/builders.py`), and the Ansible builder is registered by a conditional
  import in `src/lcli/command/__init__.py`.
- Custom wrappers are classes named by import path in `commands_wrappers` (D-01 in
  [ADR-0009](../architecture/decisions/ADR-0009-functional-baseline-for-the-architecture-consolidation.md)),
  resolved with `pydoc.locate` after adding the cwd and configuration directories to `sys.path`
  (R-09).
- The Ansible wrapper (`src/flex_ansible/command/wrapper/ansible.py`) imports `lcli`, and runs
  every play with the hard-coded `--tags=security,performance,db_servers` (C-21).

PLAN-0006 builds the command tree from a kind catalog and reads `plugins/<name>/`
subdirectories as plain directories. This plan adds the plugin API, both plugin forms, trust,
and the runners of the basic kinds.

## Goals

- The public API `flex_cli.plugins` (API version 1), documented for plugin authors in
  `docs/development/plugins.md`.
- Package plugins load through the `flex_cli.plugins` entry-point group, and directory plugins
  through `plugin.yaml` manifests. A failing plugin disables only its own commands.
- Python code from a directory is imported only when the directory is trusted (C-05).
- The kinds `group`, `exec` and `shell` are registered through the registry, and their runners
  use `flex_cli.core.process`.
- Ansible is a package plugin with the plays' own tags (C-21), and `flex_ansible` no longer
  imports `lcli`.

## Non-goals

- The `python`, `alias` and `sequence` kinds (PLAN-0008 and PLAN-0009).
- The `plugins` and `trust` commands themselves (PLAN-0008); this plan provides the functions
  they call.
- A plugin installer or index (ADR-0010, Consequences).

## Approach

```text
src/flex_cli/plugins/
  __init__.py     the public API, re-exported
  api.py          API_VERSION, Plugin, Registry, CommandKind, ChoiceProvider, RunRequest,
                  PluginContext, Choice
  discovery.py    package plugins
  manifest.py     directory plugins; schema/plugin.json
  trust.py        trust store and importing targets
src/flex_cli/commands/kinds.py   the built-in plugin with the group, exec and shell kinds
src/flex_ansible/plugin.py       the Ansible package plugin
```

The plugin API exchanges plain data: a kind receives its command's definition as a mapping
(validated against the kind's JSON Schema) and returns dynamic children as format-2 command
mappings. `flex_cli.plugins` imports only `flex_cli.core`, so plugins don't depend on the user
interface or on the internal model. Built-in kinds use the same registry as third-party ones.

## Tasks

### PLAN-0007-T01: Define the plugin API

```yaml
status: todo
depends_on: []
agent: implementer
```

- `src/flex_cli/plugins/api.py`, re-exported by `src/flex_cli/plugins/__init__.py`:
  - `API_VERSION = 1`;
  - `Plugin` (a protocol): `name: str`, `api_versions: tuple[int, ...]`,
    `register(registry: Registry) -> None`;
  - `Registry`: `add_config_directory(path)`, `add_command_kind(name, kind)`,
    `add_choice_provider(name, provider)`, and read access to what each plugin contributed;
    duplicate names are errors that name both plugins;
  - `CommandKind` (a protocol): `schema` (a JSON Schema for the kind's fields), an optional
    `expand(definition, context) -> Mapping[str, Mapping]` for dynamic children, and
    `run(request, context) -> int`;
  - `ChoiceProvider` (a protocol): `__call__(context, options) -> Sequence[Choice]`;
  - frozen dataclasses `RunRequest` (path, definition, values, extra arguments, cwd, env,
    whether input is allowed, output format), `PluginContext` (paths, a read-only settings
    mapping, logger, the `run` and `run_shell` functions of `flex_cli.core.process`, an
    `emit(result)` callback and `interactive`) and `Choice(value, label)`.
- `docs/development/plugins.md`: a package plugin (entry point in `pyproject.toml`), a directory
  plugin (`plugin.yaml` with commands), a kind, a choice provider, failure behavior and trust.

**Acceptance criteria**

- [ ] `uv run pytest src/tests/unit/plugins/test_api.py -q` passes, including a test that
      registering two kinds with the same name fails and names both plugins.
- [ ] `uv run lint-imports` passes: `flex_cli.plugins` imports nothing from `flex_cli` but
      `flex_cli.core`.

### PLAN-0007-T02: Load package plugins from entry points

```yaml
status: todo
depends_on: [PLAN-0007-T01]
agent: implementer
```

- `src/flex_cli/plugins/discovery.py`: `load_package_plugins(registry, *, entry_points=None,
  disabled=(), logger) -> list[PluginStatus]`. `PluginStatus` has the name, distribution,
  version, origin, a status (`loaded`, `disabled`, `incompatible` or `failed`) and the error.
  Plugins load in distribution-name order; a plugin whose `api_versions` doesn't include
  `API_VERSION` is incompatible; any exception while loading or registering marks the plugin
  failed, removes its contributions and logs one warning (the traceback only at debug level).
- Pass the plugin distributions and versions to the configuration cache key (PLAN-0006-T04).

**Acceptance criteria**

- [ ] `uv run pytest src/tests/unit/plugins/test_discovery.py -q` passes, with fake entry
      points covering every status.
- [ ] A test shows that a plugin raising in `register` leaves no contribution in the registry
      and that the other plugins still load.

### PLAN-0007-T03: Load directory plugins

```yaml
status: todo
depends_on: [PLAN-0007-T01]
agent: implementer
```

- `src/flex_cli/plugins/schema/plugin.json` and `src/flex_cli/plugins/manifest.py`: read
  `plugin.yaml` with the YAML loader of PLAN-0006, validate the keys of ADR-0010 rule 7
  (`python`, `entry` and `bin` must stay inside the plugin directory), and check `requires`
  against the flex-cli version with `packaging.specifiers`. Add `packaging` to the runtime
  dependencies.
- In `load_configuration`: a directory with a manifest is a plugin; disabled and incompatible
  plugins are skipped with their status; for two plugins with the same name, the later one wins
  with a warning; commands defined in a plugin run with the plugin's `bin` directory first on
  `PATH`.
- Return the statuses of directory plugins together with the package plugins.

**Acceptance criteria**

- [ ] `uv run pytest src/tests/unit/plugins/test_manifest.py -q` passes, including a manifest
      whose `bin` points outside the plugin directory (rejected).
- [ ] An integration test loads a project with `.flex-cli/config/plugins/hello/plugin.yaml` and
      `commands/hello.yaml`, and the tree contains `hello`.

### PLAN-0007-T04: Import local Python code only from trusted directories

```yaml
status: todo
depends_on: [PLAN-0007-T01]
agent: implementer
```

- `src/flex_cli/plugins/trust.py`:
  - `TrustStore(path)` with `is_trusted(directory)`, `trust(directory)` and
    `revoke(directory)`. The file is `{"version": 1, "directories": [...]}` with resolved
    paths, written atomically. Directories of the user and system layers are trusted
    implicitly.
  - `import_target(target, *, search_dirs, trust) -> object` resolves `module:attribute` (or a
    format-1 dotted path) from installed packages first, then from the trusted directories in
    `search_dirs`, appending each one to `sys.path` once and logging it at INFO level. Code
    that exists only in an untrusted directory raises `NotTrustedError(directory)`.
- Format-1 search directories: the cwd, `<cwd>/.lcli` and `~/.config/.lcli` (C-05). Directory
  plugins: their `python` directory, and their `entry` only when trusted.
- Let `sources.discover` accept trusted directories owned by another user (ADR-0010 rule 10).

**Acceptance criteria**

- [ ] `uv run pytest src/tests/unit/plugins/test_trust.py -q` passes, including: an untrusted
      project module raises `NotTrustedError`; after `trust`, the same target imports; after
      `revoke`, it fails again; a module in `~/.config/.lcli` imports without trust.
- [ ] The import side-effect check of PLAN-0005-T05 still passes.

### PLAN-0007-T05: Register the group, exec and shell kinds

```yaml
status: todo
depends_on: [PLAN-0007-T02, PLAN-0007-T04]
agent: implementer
```

- `src/flex_cli/commands/kinds.py`: a built-in plugin that registers the `group`, `exec` and
  `shell` kinds of ADR-0011 rule 5, with their schemas and runners. Runners render with
  `flex_cli.commands.render`, run through the context's process functions, apply `cwd` and
  `env`, and implement the output modes of rule 12, including the format-1 behavior of failed
  `lines` and `json` commands. A `group` with `base` runs the base command followed by the
  pass-through arguments.
- Build the `KindCatalog` of PLAN-0006 from the registry, so that the built-in and the plugin
  kinds are validated the same way.

**Acceptance criteria**

- [ ] `uv run pytest src/tests/unit/commands/test_kinds.py -q` passes, with runs against a
      Python child that records its arguments: exit codes propagate, `lines` and `json` parse
      the output, pass-through arguments arrive literally.
- [ ] `git grep -n "subprocess" -- src/flex_cli/commands` prints nothing.

### PLAN-0007-T06: Turn the Ansible integration into a package plugin

```yaml
status: todo
depends_on: [PLAN-0007-T05]
agent: implementer
```

- `src/flex_ansible/plugin.py`: a `plugin` object that registers the kind `ansible-playbook`
  (fields `playbook`, `inventory` and optional `tags`) and the format-1 wrapper name
  `ansible_wrapper` (fields from `args.playbook` and `args.inventory`). `expand` imports
  `ansible` lazily and turns each play with `vars.lcli.id` into a child. `run` executes
  `ansible-playbook <playbook> -i <inventory> --tags=<the play's tags>` as an argument vector.
- Without `ansible`, `expand` returns no children and `run` raises `UsageError` with the hint
  `pip install "flex-cli[ansible]"`; every other command still loads.
- Register it in `pyproject.toml` under `[project.entry-points."flex_cli.plugins"]` as `ansible
  = "flex_ansible.plugin:plugin"`. The plugin module imports nothing from `lcli`. The legacy
  registration in `src/lcli/command/__init__.py` stays until PLAN-0011.
- Tests with the `ansible` stub used by the contract tests.

**Acceptance criteria**

- [ ] `uv run pytest src/tests/unit/plugins/test_ansible_plugin.py -q` passes, including a test
      that the generated command passes the play's tags.
- [ ] `git grep -n "lcli" -- src/flex_ansible/plugin.py` prints nothing.

## Validation

1. `make test` and `make lint` pass, and the contract suite is unchanged.
2. A temporary project with a directory plugin that has Python code lists the plugin's commands
   as not trusted until its directory is trusted with `TrustStore.trust`.
3. With the `ansible` stub, the Ansible entry point loads and its commands appear; without it,
   the plugin reports the install hint and every other command loads.

## Risks

- **The API changes before 1.0.** `API_VERSION` and the declared `api_versions` let flex-cli
  refuse incompatible plugins clearly; `docs/development/plugins.md` marks the API as
  provisional until 1.0.
- **Plugins slow down startup.** Plugin modules import their heavy dependencies lazily, as the
  Ansible plugin does.
- **Trust prompts annoy users.** Only Python code in project and extra directories needs trust,
  and the error says exactly which command to run.
