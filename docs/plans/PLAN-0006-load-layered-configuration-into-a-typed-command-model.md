---
id: PLAN-0006
title: Load layered configuration into a typed command model
status: approved
owner: georgebabarus
created: 2026-11-29
updated: 2026-11-29
adrs: [ADR-0005, ADR-0007, ADR-0008, ADR-0009, ADR-0010, ADR-0011]
depends_on: [PLAN-0005]
approval:
  by: georgebabarus
  date: 2026-11-29
  digest: "sha256:2085925770f4bdd5e46eeeb6eef27026efd75a2ea948d27c6deb541401c7cf8e"
---

# PLAN-0006: Load layered configuration into a typed command model

## Context

Layered local configuration is flex-cli's most important capability.
[ADR-0010](../architecture/decisions/ADR-0010-layered-configuration-and-plugins.md) decides
where configuration comes from, how layers merge, how results are cached and what is reported.
[ADR-0011](../architecture/decisions/ADR-0011-command-model-and-configuration-format-version-2.md)
decides the typed command model, configuration format 2 and how format-1 files map to it.

Today the loading lives in `lcli.app.App` (`get_config_files_by_namespace`,
`construct_config_object`), the model in `src/lcli/config.py` (dictionary wrappers, 739 lines),
the cache in `src/lcli/cache.py` (shelve), and a second, unused merge and reader in
`src/flex_framework/config/`. The defects R-26 to R-29, R-32 and R-33 of
[ADR-0009](../architecture/decisions/ADR-0009-functional-baseline-for-the-architecture-consolidation.md)
are in this code.

## Goals

- `flex_cli.commands.loader.load_configuration` returns the settings, the command tree, the
  provenance, the sources, the warnings and the errors for any combination of the layers of
  ADR-0010, from format-1 and format-2 files.
- The golden tree and render cases of PLAN-0004 pass with a second adapter backed by the new
  code, using `expect_after` for the deliberate changes it implements.
- A warm run reads no YAML file.
- At least 90% line coverage for `flex_cli.core.config`, `flex_cli.core.settings` and the
  modules added to `flex_cli.commands`.

## Non-goals

- The command line and interactive mode (PLAN-0008, PLAN-0009). Until they are switched, users
  still run the legacy code; the black-box strict xfail tests of PLAN-0004 flip when the
  programs switch.
- Plugin manifests, Python plugins and trust (PLAN-0007). This plan reads `plugins/<name>/`
  subdirectories as plain included directories.
- Running commands (PLAN-0007 to PLAN-0009). This plan renders them.

## Approach

```text
src/flex_cli/core/config/
  yaml.py      load YAML with source positions
  sources.py   find configuration directories and files (ADR-0010 rules 1 to 3, 7 and 10)
  merge.py     merge with provenance and null removal (rule 4)
  cache.py     JSON cache of the merged result (rule 11)
src/flex_cli/core/settings.py      typed settings (rule 12)
src/flex_cli/commands/
  model.py     CommandSpec, ParamSpec, Invocation, CommandTree and related types
  schema/format-1.json, schema/format-2.json
  format1.py   validate a format-1 file and convert it to the format-2 shape
  format2.py   validate a format-2 file
  tree.py      build the command tree from the merged document
  render.py    templates and quoting
  builtin/config.yaml   the built-in configuration directory (layer 1)
  loader.py    load_configuration
```

Data flow: `sources` lists the files, `yaml` parses each one, the format reader validates it and
converts it to the format-2 shape, `merge` combines the documents, `cache` stores the merged
result, and `tree` and `settings` build the typed objects. `core` never imports `commands`: the
loader in `commands` passes the reader functions to the core modules.

Format-1 files merge by their original keys (F-03). The format-1 reader therefore keeps every
key and records `cli_code`, the `groups` mounting and `commands_defaults` as internal markers
(names starting with `_`, which format 2 doesn't allow), and `tree.py` applies them after the
merge.

The command tree takes the catalog of known kinds as a parameter. This plan passes the built-in
kinds of ADR-0011; PLAN-0007 passes the plugin registry.

## Tasks

### PLAN-0006-T01: Read YAML with source positions

```yaml
status: done
depends_on: []
agent: implementer
```

- `src/flex_cli/core/config/yaml.py`: `load_yaml(path: Path) -> YamlDocument`, with `data` and
  `positions` (key path to `(line, column)`, 1-based). Compose the document with
  `yaml.SafeLoader` (not the C loader, which crashes on CPython 3.15 prereleases, see
  `src/flex_ansible/__init__.py`) and build plain Python values while recording each mapping
  key's position.
- A syntax error or a top level that isn't a mapping raises `ConfigurationError` with the file
  and line. A duplicate key produces a warning with the file and line, and the last value wins,
  as it does today with PyYAML.
- Tests in `src/tests/unit/core/config/test_yaml.py`, including the positions of nested keys and
  of list items.

**Acceptance criteria**

- [ ] `uv run pytest src/tests/unit/core/config/test_yaml.py -q` passes.
- [ ] A test shows that a syntax error raises `ConfigurationError` whose message starts with
      `<file>:<line>:`, and another that a duplicate key produces a warning and keeps the last
      value.

### PLAN-0006-T02: Discover configuration directories and files

```yaml
status: done
depends_on: [PLAN-0006-T01]
agent: implementer
```

`src/flex_cli/core/config/sources.py`:

- `discover(paths: Paths, *, environ, extra_dirs, read_root: Callable[[Path], Mapping]) ->
  Discovery`. `Discovery` lists the `ConfigFile`s (path, layer name, directory, size,
  modification time in nanoseconds) in merge order, the `SkippedSource`s (path and reason) and
  the warnings.
- Layers and order: ADR-0010 rule 2. Legacy directories are read with one deprecation warning
  each (C-01).
- Within a directory (rule 1): `commands/**/*.yaml` and `commands/**/*.yml` in sorted
  relative-path order, then the root file (`config.yaml`, or `commands.yml` for legacy
  directories).
- Root files: `include:` (rule 3: relative paths, `~`, nested includes, cycles as errors,
  missing directories as warnings) and `root: true` stops the project walk. `read_root` is how
  the loader supplies the parsed root file.
- `plugins/<name>/` subdirectories are included before their parent directory (rule 7).
- Ownership and permissions (rule 10, POSIX only): world-writable files and directories are
  skipped; project and extra directories owned by another user (other than root) are skipped.
  The trust exception comes with PLAN-0007.
- Tests in `src/tests/unit/core/config/test_sources.py` for each rule, with temporary
  directories, `XDG_*` and `HOME` overrides and `os.chmod`.

**Acceptance criteria**

- [ ] `uv run pytest src/tests/unit/core/config/test_sources.py -q` passes.
- [ ] A test with a system, a user, two nested project directories, an include and a plugin
      subdirectory asserts the complete merge order.

### PLAN-0006-T03: Merge documents with provenance

```yaml
status: done
depends_on: [PLAN-0006-T01]
agent: implementer
```

- `src/flex_cli/core/config/merge.py`: `merge(documents: Sequence[SourcedDocument]) ->
  MergedDocument` with `data` and `provenance` (key path to the list of `Origin(file, line,
  layer)` that set it, in order).
- Rules (ADR-0010 rule 4): mappings merge recursively; lists and scalars replace; `null`
  removes the key; a later mapping replaces an earlier scalar, and the other way round.
- Tests in `src/tests/unit/core/config/test_merge.py`, including removing a command with
  `null` and changing one parameter default in a higher layer.

**Acceptance criteria**

- [ ] `uv run pytest src/tests/unit/core/config/test_merge.py -q` passes.
- [ ] A test shows the provenance of a value that three layers set, in layer order.

### PLAN-0006-T04: Cache the merged configuration

```yaml
status: done
depends_on: [PLAN-0006-T03]
agent: implementer
```

- `src/flex_cli/core/config/cache.py`: `cache_key(files, versions: Mapping[str, str]) -> str`
  (SHA-256 of the flex-cli version, the plugin distributions and versions, and every file's
  path, size and modification time), `ConfigCache(directory).load(key)` and `.store(key,
  merged, warnings)`. JSON only, written atomically (a temporary file, then `os.replace`). Keep
  the 20 newest entries. An unreadable entry is ignored.
- Nothing is written when the cache is disabled (`--no-cache`, `-d`), and the directory is
  created only on the first store.
- Tests in `src/tests/unit/core/config/test_cache.py`: a hit; a miss after touching, adding or
  removing a file; a miss after a version change; a corrupt entry; pruning.

**Acceptance criteria**

- [ ] `uv run pytest src/tests/unit/core/config/test_cache.py -q` passes.
- [ ] `git grep -n "shelve\|pickle" -- src/flex_cli` prints nothing.

### PLAN-0006-T05: Define the command model and configuration format 2

```yaml
status: done
depends_on: [PLAN-0006-T01]
agent: implementer
```

- `src/flex_cli/commands/model.py`: frozen dataclasses for `CommandSpec`, `ParamSpec`,
  `ChoiceSpec`, `ChoicesFrom`, `Invocation` (with `to_json` and `from_json`,
  `invocation_version` 1) and `Origin`, with the fields and defaults of ADR-0011 rules 4, 6
  and 11.
- `src/flex_cli/commands/schema/format-2.json` (JSON Schema 2020-12) for the document keys of
  rule 3, the command keys of rule 4 for every built-in kind, and the parameter keys of rule 6.
  Command and parameter names match `^[A-Za-z0-9][A-Za-z0-9_.-]*$`. A command whose `kind`
  isn't built in is checked later against the kind catalog.
- `src/flex_cli/commands/format2.py`: `read_format2(document: YamlDocument) -> dict`, validating
  with `Draft202012Validator` and reporting every error as `ConfigurationError` with file, line
  and key path.
- Tests in `src/tests/unit/commands/test_format2.py` with valid and invalid documents, including
  an error's line number.

**Acceptance criteria**

- [ ] `uv run pytest src/tests/unit/commands/test_format2.py -q` passes.
- [ ] A test asserts that an `Invocation` survives `to_json` and `from_json` unchanged.

### PLAN-0006-T06: Read configuration format 1

```yaml
status: blocked
depends_on: [PLAN-0006-T05]
agent: implementer
blocked_reason: "The sealed format-1 task requires translating the legacy schema, which permits only output:list, while accepted ADR-0011 maps output:json and PLAN-0004 explicitly excludes that configuration; a human must reconcile and reapprove the specs."
```

- `src/flex_cli/commands/schema/format-1.json`: the rules of
  `src/lcli/config/schema/commands.json` translated to JSON Schema 2020-12 so that the `if` and
  `then` rules apply (C-03), with `list_type` optional, and `cli` and `bash-script` allowed
  anywhere (C-06).
- `src/flex_cli/commands/format1.py`: `read_format1(document) -> dict` validates and converts to
  the format-2 shape with the mapping table of ADR-0011 rule 13. Keep the original keys and
  record `cli_code`, the `groups` mounting and `commands_defaults` as internal markers for
  `tree.py`. Unknown wrapper names and other `commands_wrappers` entries become configuration
  errors with the D-01 hint; `type: env` and `validate` produce deprecation warnings (D-06).
- `to_format2_text(document) -> str` writes the format-2 equivalent of a format-1 file, for
  `flex-cli config migrate` (PLAN-0008).
- Validate every file in `src/lcli/config/samples/commands/`, every tree and render case of
  PLAN-0004 and `src/tests/fixtures/configs/wrapper_with_params.yml`. The two samples that are
  invalid today (`ldocker.yml`, `opdocker.yml`, see
  `src/tests/unit/test_lcli_config_samples.py`) stay invalid, with the same reason.

**Acceptance criteria**

- [ ] `uv run pytest src/tests/unit/commands/test_format1.py -q` passes, including one test per
      row of the mapping table.
- [ ] A test asserts that a wrapper without `args.wrapper` is rejected (R-27).

### PLAN-0006-T07: Build the command tree

```yaml
status: todo
depends_on: [PLAN-0006-T03, PLAN-0006-T06]
agent: implementer
```

- `src/flex_cli/commands/tree.py`: `build_tree(merged: MergedDocument, kinds: KindCatalog) ->
  BuildResult(tree, errors, warnings)`. It applies the internal markers (names from `cli_code`,
  children of `groups` mounted in the parent, `commands_defaults` as the variables of the
  wrapper with that name), `available_groups` and `available_commands` (F-10), the reserved
  names (ADR-0010 rule 8) and the kind catalog. Unknown kinds and broken references are errors
  with provenance.
- `CommandTree.find(words) -> Resolution(command, remaining words)`: the exact path first, then
  the format-1 fallback of F-09 (depth-first, in definition order).
- `KindCatalog` holds the built-in kinds of ADR-0011 rule 5 with their schemas; PLAN-0007 adds
  plugin kinds.
- Add `src/tests/contract/adapters/current.py` with `load_tree` and `resolve` backed by the new
  loader functions, `IMPLEMENTS` listing the deliberate changes the tree code implements (C-02,
  C-03 and C-06), and register it in `ADAPTERS`.

**Acceptance criteria**

- [ ] `uv run pytest src/tests/contract/test_trees.py -q` passes for both adapters.
- [ ] `uv run pytest src/tests/unit/commands/test_tree.py -q` passes, with tests for each
      lookup rule and each marker.

### PLAN-0006-T08: Render templates and parameters

```yaml
status: todo
depends_on: [PLAN-0006-T05]
agent: implementer
```

- `src/flex_cli/commands/render.py`:
  - format-2 templates (ADR-0011 rule 7): shell context with `shlex.quote` and `| raw`,
    argument-vector context (a whole-item placeholder becomes one argument, or one per value
    with `multiple`), and text context;
  - `check_template(template, names) -> list[str]`, returning the unknown names, used at load
    time;
  - format-1 command strings: `$name`, `${name}` and `$$`; an unknown name raises
    `ConfigurationError` suggesting `$$name` (C-07); mappings render as `key value` pairs and
    lists as words;
  - `render_command(spec, values, extra_args) -> ProcessCall` for `exec` and `shell` commands:
    placeholders, then the rendered parameters that no placeholder uses (with `render`, rule 6),
    then the pass-through arguments.
- Add `render` to `adapters/current.py` and list C-07 in its `IMPLEMENTS`.

**Acceptance criteria**

- [ ] `uv run pytest src/tests/contract/test_rendering.py -q` passes for both adapters.
- [ ] Tests in `src/tests/unit/commands/test_render.py` show that a value containing `'`, `"`,
      `$(...)` and a newline reaches a `shell` command as one literal word.

### PLAN-0006-T09: Build typed settings

```yaml
status: todo
depends_on: [PLAN-0006-T05]
agent: implementer
```

- `src/flex_cli/core/settings.py`: frozen dataclasses `Settings`, `AppSettings`,
  `InteractiveSettings`, `PluginSettings` and `OutputSettings` with the keys named in ADR-0011
  rule 13 and ADR-0012 (`default_command`, `interactive.confirm`, `output.color`, `input`).
  `load_settings(section: Mapping, environ: Mapping[str, str], overrides: Mapping) ->
  (Settings, warnings)`.
- Environment variables: `FLEX_CLI_<SECTION>_<KEY>` for known keys only. Other `FLEX_CLI_*`
  variables, such as `FLEX_CLI_EXE` and `FLEX_CLI_DEBUG`, are ignored without a warning.
  Booleans accept `1`, `true`, `yes`, `on` and `0`, `false`, `no`, `off`. Unknown keys in
  configuration files are warnings (ADR-0010 rule 12).
- `src/flex_cli/commands/builtin/config.yaml` (format 2): the defaults of
  `src/lcli/config/commands.yml` (`app.code: lcli`, `app.figlet_font: bubble`, the welcome,
  help and header messages, the space separator) and the deprecated `helper` group of C-10.

**Acceptance criteria**

- [ ] `uv run pytest src/tests/unit/core/test_settings.py -q` passes, including the precedence
      of file, environment variable and override for one key.
- [ ] A test asserts that `FLEX_CLI_EXE=x` produces no warning.

### PLAN-0006-T10: Load the configuration in one call

```yaml
status: todo
depends_on: [PLAN-0006-T02, PLAN-0006-T04, PLAN-0006-T07, PLAN-0006-T08, PLAN-0006-T09]
agent: implementer
```

- `src/flex_cli/commands/loader.py`: `load_configuration(paths, *, environ, options, kinds) ->
  LoadedConfiguration(settings, tree, provenance, sources, warnings, errors)`. It wires
  discovery, the format readers, merging, the cache, the tree and the settings. Errors are
  collected, not raised, so that the user interface can keep the built-in commands working
  (ADR-0010 rule 5).
- Integration tests in `src/tests/integration/test_configuration_loader.py`: all layers
  together; includes; a plugin subdirectory; legacy directories with their deprecation
  warnings; an invalid file (the errors are collected and the tree is empty); `FLEX_CLI_CONFIG_PATH`
  and `extra_dirs`; a warm cache.
- Measure the warm path: a test counts `load_yaml` calls and expects none on the second load.

**Acceptance criteria**

- [ ] `uv run pytest src/tests/integration/test_configuration_loader.py -q` passes, including
      the test that the second load reads no YAML.
- [ ] `uv run pytest src/tests/unit/core src/tests/unit/commands --cov=src/flex_cli/core
      --cov=src/flex_cli/commands --cov-report=term-missing` reports at least 90%.
- [ ] `make test` and `make lint` pass.

## Validation

1. `make test` and `make lint` pass.
2. `uv run pytest src/tests/contract/test_trees.py src/tests/contract/test_rendering.py -q`
   passes for both adapters, including the cases built from the gitw sample.
3. Editing a command file and loading again shows the change at once (R-26), while an
   unchanged second load reads no YAML.

## Risks

- **Subtle merge differences between formats.** Format-1 files keep their original keys until
  the tree is built, and the golden cases compare both implementations.
- **Startup time.** Discovery stats every file on each run. Keep it to `os.scandir` calls, and
  measure with the warm-path test.
- **Schema drift between the readers and the documentation.** The schemas are the source of
  truth; Phase 5 generates the reference documentation from them.
