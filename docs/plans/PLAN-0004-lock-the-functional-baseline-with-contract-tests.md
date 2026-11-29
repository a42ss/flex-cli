---
id: PLAN-0004
title: Lock the functional baseline with contract tests
status: approved
owner: georgebabarus
created: 2026-11-29
updated: 2026-11-29
adrs: [ADR-0009]
depends_on: [PLAN-0003]
approval:
  by: georgebabarus
  date: 2026-11-29
  digest: "sha256:34adb95caa38662c6e9e69f20e9a4b69d4095c79b3984e4d882c8d5e237a5698"
---

# PLAN-0004: Lock the functional baseline with contract tests

## Context

Phase 4 of the [roadmap](../roadmap.md) replaces Fire, the `cmd` shell, blessings and pinject,
and moves `lcli`, `flex_framework` and `flex_ansible` into the `flex_cli` layers.
[ADR-0009](../architecture/decisions/ADR-0009-functional-baseline-for-the-architecture-consolidation.md)
lists the 52 user-visible features of flex-cli 0.3.7 (F-01 to F-52) with their dispositions,
and requires a contract test for every kept or changed feature before its code moves.

The current suite (PLAN-0003, 80% coverage) mostly characterizes internal classes:
`LcliPrompt` in `src/tests/integration/test_interactive_navigation.py`, `CommandCollection` in
`src/tests/unit/test_lcli_config.py`, Fire objects in
`src/tests/integration/test_fire_snapshots.py` and `BashEmulatorFlexAware` in
`src/tests/unit/test_shell_emulator.py`. Those tests go away with the code they test. Only a few
tests run the programs the way users do (`src/tests/integration/test_cli_smoke.py`).

## Goals

- Every feature of ADR-0009 whose disposition isn't Drop has at least one contract test in
  `src/tests/contract/`, and `test_inventory.py` enforces it.
- Golden cases (YAML data files) describe command trees, rendered commands and interactive
  sessions, so that later plans can check a new implementation against the same data by adding
  an adapter.
- For each deliberate change whose target ADR-0009 specifies precisely (C-02, C-03, C-04, C-05,
  C-07, C-08, C-12, C-14 and C-19), a strict xfail test asserts the target.
- The contract suite takes less than 90 seconds on a developer machine.
- Production code doesn't change.

## Non-goals

- Fixing defects R-26 to R-38. The tests pin today's behavior; the fixes come with the
  deliberate changes in later plans.
- Removing or rewriting the PLAN-0003 tests.
- Docker-based tests inside `make test`, and Windows.

## Approach

Layout:

```text
src/tests/contract/
  conftest.py            workspace, cli, fake executables and pty_session fixtures
  inventory.py           reads ADR-0009 and finds the feature ids used by the tests
  test_inventory.py
  adapters/__init__.py   ADAPTERS: the implementations that golden cases run against
  adapters/legacy.py     the only contract module that imports lcli or flex_framework
  cases/tree/*.yaml      configuration files in, neutral command tree out
  cases/render/*.yaml    command, variables and answers in, shell command out
  cases/interactive/*.yaml  input lines in, commands run and output out
  test_*.py
```

Conventions for every task:

- **Marker.** `@pytest.mark.feature("F-NN", ...)`, registered in `pyproject.toml`. Golden case
  files list their ids under `features:`.
- **Black-box runs.** Tests run the installed console scripts from the virtual environment
  (`Path(sys.executable).parent / "lcli"`). `HOME`, every `XDG_*` variable and the cwd point
  into `tmp_path`, `PATH` is the fake-executables directory, the virtual environment's `bin`
  and `/usr/bin:/bin`, with `NO_COLOR=1`, `PYTHONWARNINGS=ignore`, `stdin=subprocess.DEVNULL`
  and a timeout. Output assertions use `stdout + stderr` where Fire prints help on stderr.
- **Fake executables** replace `git`, `docker-compose`, `ansible-playbook`, `./deploy` and
  others. They append one JSON line (`name`, `argv`, `cwd`, and selected environment
  variables) to `calls.jsonl`, print the configured stdout and stderr, and exit with the
  configured status.
- **Golden cases.** One YAML file per case with `features`, inputs and `expect`. An adapter
  turns the inputs into results for one implementation; `adapters/legacy.py` is the adapter
  for today's code. A neutral tree entry is `{path, description, runnable, params}`, sorted by
  path. Neutral trees exclude names that start with `-`, the reserved management commands of
  ADR-0010 rule 8 and the `h` method (D-04). Expectations are written by hand; a failing case
  prints the actual result as YAML. A case whose result changes with a deliberate change adds
  `expect_after: {C-NN: <expectations>}`. Each adapter module declares the deliberate changes it
  implements in `IMPLEMENTS` (empty for the legacy adapter), and the test uses the
  `expect_after` entry of every change the adapter implements.
- **Deliberate changes.** A test that pins behavior that a C-NN will change has a
  `# Changes with C-NN` comment. When ADR-0009 specifies the target precisely, a separate test
  asserts the target and is marked `@pytest.mark.xfail(strict=True, reason="C-NN: ...")`.
- **Interactive sessions in a pseudo-terminal.** The `pty_session` fixture starts a program on
  a pseudo-terminal (`pty.openpty()` and `subprocess.Popen(..., start_new_session=True)`),
  sends lines and waits for a regular expression with a timeout. It sets
  `TERM=xterm-256color` and `PROMPT_TOOLKIT_NO_CPR=1` and strips ANSI escape sequences before
  matching. These tests are skipped on platforms without `pty`.
- **Inventory check.** `inventory.py` parses the rows `| F-NN | ... | <disposition> |` of
  ADR-0009's inventory tables. It finds feature ids in `src/tests/contract/**/*.py` by parsing
  the code with `ast` (calls of `pytest.mark.feature` and `feature`), and in
  `src/tests/contract/cases/**/*.yaml`. `PENDING` in `inventory.py` lists the ids that don't
  have a test yet; each task removes the ids it covers.

| Task | Features |
| --- | --- |
| T02 | F-01 to F-06 |
| T03 | F-08 to F-11, F-16, F-18, F-19 |
| T04 | F-12 to F-15, F-20 to F-27; running F-16 and F-19 |
| T05 | F-07, F-17, F-28 to F-34 |
| T06 | F-35, F-36, F-39 |
| T07 | F-40 to F-49 |
| T08 | F-50 to F-52 |

## Tasks

### PLAN-0004-T01: Add the contract-test harness and the inventory check

```yaml
status: done
depends_on: []
agent: implementer
```

- Create `src/tests/contract/__init__.py` and `src/tests/contract/conftest.py` with:
  - `workspace`: a temporary home with the `XDG_*` variables, a cwd `work/` and a `fakebin/`
    directory. Methods: `user_config(path, text)` writes below `home/.config/.lcli/`,
    `project_config(path, text)` below `work/.lcli/`, `project_file(path, text, mode=None)`
    below `work/`, `fake_executable(name, stdout="", stderr="", exit_code=0)`, `calls()`
    (the parsed `calls.jsonl`) and `env()` (the environment described in the Approach).
  - `cli(program, *args, input=None, env=None, cwd=None, timeout=60)`, which returns
    `CliResult(returncode, stdout, stderr)` and fails with a clear message when the console
    script doesn't exist.
  - `pty_session(program, *args, env=None, cwd=None)`: a context manager with
    `send(line)`, `expect(pattern, timeout=10) -> str` and `close() -> int`.
- Create `src/tests/contract/inventory.py` and `src/tests/contract/test_inventory.py`. `PENDING`
  starts with every id whose disposition isn't Drop. The tests check that:
  - every such id is covered by a test or pending;
  - no pending id is covered (a stale entry);
  - every id used by a test exists in ADR-0009 and isn't dropped.

  Unit-test the parser and the scanner with an inline table and synthetic test files in
  `tmp_path`.
- Create `src/tests/contract/adapters/__init__.py` with `ADAPTERS = {"legacy": legacy}` and an
  `adapter` fixture parametrized over `ADAPTERS`, and a helper that selects a case's
  expectations from `expect` and `expect_after` according to the adapter's `IMPLEMENTS`.
- Register the marker `feature(*ids): the ADR-0009 features a contract test covers` in
  `pyproject.toml`.
- Add a "Contract tests" section to `docs/development/testing.md`: purpose, layout, marker, fake
  executables, golden cases, pseudo-terminal sessions, `PENDING`, and ADR-0009's rule for
  changing contract tests.

**Acceptance criteria**

- [ ] `uv run pytest src/tests/contract -q` passes.
- [ ] A unit test in `test_inventory.py` shows that a synthetic test file using
      `feature("F-99")` makes the check fail with a message naming `F-99`.
- [ ] `grep -rlE "^(from|import) (lcli|flex_framework|flex_ansible|fire)" src/tests/contract`
      prints only `src/tests/contract/adapters/legacy.py`.
- [ ] `make test` and `make lint` pass.

### PLAN-0004-T02: Pin configuration layering, validation and the cache

```yaml
status: done
depends_on: [PLAN-0004-T01]
agent: implementer
```

Black-box tests in `src/tests/contract/test_configuration.py`:

- **F-01:** a command defined in the user layer and redefined in the project layer: help shows
  the project's description, and running it calls the project's fake executable. The
  package's `helper` group is still listed.
- **F-02:** `lcli <name> ...` runs a command from `commands/<name>.yml`, and `commands.yml`
  overrides a key of the same command. Strict xfail tests for the C-02 target: a command defined
  in `commands/other.yml` runs with `lcli <command>`, a file in `commands/sub/` is loaded, and a
  `.yaml` file is loaded.
- **F-03:** a project file adds a child to a wrapper defined in the user layer (both children
  are listed); `available_groups` in the project replaces the user's list.
- **F-04:** an invalid file exits 1, and the output contains `Configuration error`, the key path
  and the file path. Strict xfail tests for the C-03 target: the exit code is 2, the message
  contains `<file>:<line>`, and a wrapper without `args.wrapper` is a validation error (R-27).
- **F-05:** after an edit, `-d` shows the new behavior, and so does a run without `-d` after
  `lcli helper cache_clear`; a run without `-d` before clearing shows the old behavior
  (`# Changes with C-04`). Strict xfail for C-04: the edit is visible at once without `-d`.
- **F-06:** a `function` command whose target lives in `./.lcli/localtool.py`, and one whose
  module is in the cwd, both run. Strict xfail for C-05: without trust, running them exits 2
  with `flex-cli trust` in stderr, and they run after `flex-cli trust <dir>`.

**Acceptance criteria**

- [ ] F-01 to F-06 are no longer in `PENDING`, and `uv run pytest
      src/tests/contract/test_configuration.py -q` passes, with the strict xfail tests
      reported as `xfailed`.
- [ ] `uv run pytest src/tests/contract/test_configuration.py --durations=0` reports less than
      30 seconds in total.

### PLAN-0004-T03: Describe the command tree with golden cases

```yaml
status: done
depends_on: [PLAN-0004-T01]
agent: implementer
```

- Add `src/tests/contract/cases/tree/*.yaml`. A case has `features`, `user` and `project`
  (relative file path to file text, format 1), `expect.tree` (neutral entries) and optionally
  `expect.resolve` (input path to resolved command path). Cases:
  - the package defaults only (`helper groups`, `helper commands`, `helper cache_clear`);
  - the gitw sample, copied from `src/lcli/config/samples/commands/gitw.yml` because D-05
    moves the samples;
  - `src/tests/fixtures/configs/wrapper_with_params.yml`, copied;
  - the `groups` group merged into its parent next to a nested group of another name;
  - transparent lookup: a path whose first word names a command nested in a group (F-09);
  - `available_groups` and `available_commands`, with and without `all`;
  - `cli_code` renaming;
  - Python objects: the Git tool, and a `function` target exposing a class with a nested class.
- Add `load_tree(workspace, case)` and `resolve(workspace, case, path)` to
  `adapters/legacy.py`. Build the `lcli.app.App` in-process (as the `lcli_app` fixture in
  `src/tests/conftest.py` does), then walk `Fire.get_available_commands([])`: `ManualWrapper`
  groups, the `CommandRunner` attributes of wrappers (their documentation and parameter names),
  and the public methods and nested classes of Python objects (with `inspect`).
- Add `src/tests/contract/test_trees.py`, parametrized over adapters and cases.

**Acceptance criteria**

- [ ] At least 8 tree cases pass with the legacy adapter, and F-08 to F-11, F-16, F-18 and F-19
      are no longer in `PENDING`.
- [ ] Changing a command's description in one case's input, without updating `expect`, makes
      that case fail and print the actual tree.

### PLAN-0004-T04: Pin command rendering and the lcli command line

```yaml
status: blocked
depends_on: [PLAN-0004-T03]
agent: implementer
blocked_reason: "The F-15 test that a json command prints the parsed result can't be written, because the command schema only allows args.config.output list and rejects json when the configuration loads (exit 1, Configuration error), so a human must amend the task (pin the rejection or drop the json item) or correct F-15 in ADR-0009."
```

- Add `src/tests/contract/cases/render/*.yaml`. A case has `features`, `config` (format-1
  text), `command` (a path), `answers` (parameter to answer), `cli_values` (parameter to a value
  given as `--x`), `extra_args`, and `expect` with the string passed to `/bin/sh -c` and the
  working directory. Add `render(workspace, case)` to `adapters/legacy.py`: build the
  `CommandRunner` through the `App`, replace `ParametersReader.read` with the scripted answers
  and record the `subprocess.Popen` call instead of running it. Cases:
  - variables with `$name`, `${name}` and `$$`, and a mapping variable;
  - `output_format` with `$name` and `$value`, with and without quotes;
  - a `config` parameter that is required, and one that is missing;
  - `commands_prefix`;
  - pass-through arguments with `-` and with `--args`;
  - a value given on the command line, which is prompted for anyway today
    (`expect_after` for C-08);
  - an answer with spaces, inserted unquoted today (`expect_after` for C-07).
- Add `src/tests/contract/test_command_line.py`, black-box with fake executables:
  - **F-12:** `cwd`, and a `bash-script` command.
  - **F-13:** variables reach the executable's arguments.
  - **F-15:** `implicit` propagates exit code 3; a `list` command prints its lines; a `json`
    command prints the parsed result.
  - **F-16:** `lcli <command> double 3` on a `function` target prints `6`, and a method of an
    `lcli` tool runs.
  - **F-19:** `lcli git status` with the Git tool calls the fake `git status`.
  - **F-20:** `lcli` and `fcli` without arguments exit 0 and list names and descriptions.
  - **F-21:** a group path lists its children.
  - **F-22:** `-v` given after the command path; `--cwd <dir>`.
  - **F-23:** `lcli lcli helper commands` works like `lcli helper commands`.
  - **F-24:** words after `-` are appended to the command.
  - **F-26:** `lcli -- --help` exits 0; `lcli -- --completion` prints a script containing
    `# bash completion support for lcli`.
  - **F-27:** a failing command exits with its code; SIGINT sent to the process group of a
    running command makes `lcli` exit 130; a Python target raising `RuntimeError` makes it exit
    1 with `Unexpected error` on stderr.
- Strict xfail tests for the targets of C-07 (an answer with spaces reaches the executable as
  one argument), C-08 (`--message x` given: no prompt; a required value missing without a
  terminal exits 2) and C-12 (`--` pass-through arguments arrive literally).

**Acceptance criteria**

- [ ] At least 8 render cases pass with the legacy adapter.
- [ ] F-12 to F-15 and F-20 to F-27 are no longer in `PENDING`, and `uv run pytest
      src/tests/contract/test_command_line.py src/tests/contract/test_rendering.py -q`
      passes.
- [ ] No test in this task starts a real `git`, `docker-compose` or network command: the
      recorded calls in `calls.jsonl` account for every external command.

### PLAN-0004-T05: Pin interactive mode

```yaml
status: todo
depends_on: [PLAN-0004-T03]
agent: implementer
```

- Add `src/tests/contract/cases/interactive/*.yaml`. A case has `features`, `config`, `start`
  (the arguments after `-i`), `input` (lines), `choose` (answers for the `/` chooser) and
  `expect`: the commands that ran, the fallback command lines, the final context and output
  fragments.
- Add `run_session(workspace, case)` to `adapters/legacy.py`. It builds `LcliPrompt` with the
  stubs used in `src/tests/integration/test_interactive_navigation.py` (a recording command
  runner, a recording `_invoke_shell`, no screen clearing, scripted `AskQuestions`) and feeds
  the lines with `onecmd`.
- Cases cover:
  - **F-07:** the `app_code` prefix, `app_help_message` on `?`, `cli_info_ignore`, and
    `cli_executable_path` with `cli_executable_name` in the fallback;
  - **F-17:** a Python tool's `cli_info` items in the prompt;
  - **F-29 to F-34:** every shortcut, empty lines, input with arguments, the "not run again"
    rule, and the result printing.
- Add `src/tests/contract/test_interactive_pty.py` with pseudo-terminal sessions of `lcli -i`:
  - `/ deploy`, then `rollback`, calls the fake `./deploy rollback`; `q` prints `Bye`, and
    the exit code is 0;
  - a failing command prints `With errors (exit code 3)`, and the next command still runs;
  - `lcli -i deploy` starts in the `deploy` context.

**Acceptance criteria**

- [ ] At least 8 interactive cases pass with the legacy adapter, and F-07, F-17 and F-28 to
      F-34 are no longer in `PENDING`.
- [ ] `for i in 1 2 3 4 5; do uv run pytest src/tests/contract/test_interactive_pty.py -q ||
      exit 1; done` passes five times in a row.

### PLAN-0004-T06: Pin the flex-cli application

```yaml
status: done
depends_on: [PLAN-0004-T01]
agent: implementer
```

Black-box tests in `src/tests/contract/test_flex_cli.py`:

- **F-35:** `flex-cli --version` prints `flex-cli <version>`; `flex-cli --help` lists
  `-handler`, `-cwd` and `-cex`; `flex-cli -handler flex/bash/proxy -cwd <dir> -cex <fake> a
  "b c"` calls the fake executable with the arguments `a` and `b c` in `<dir>`.
- **F-36:** a proxied fake that exits 7 makes `flex-cli` exit 7; `-handler flex/bash` exits 254
  with `Unable to find the requested handler`. Strict xfail for the C-14 target: an
  interrupted proxy exits 130.
- **F-39:** after a `flex-cli` run, `~/.flex-cli/log/profiler.log` exists; after `lcli -v
  helper commands`, `~/.config/.lcli/log/lcli.log` contains `start`.

No test may start the shell session (no test runs `flex-cli` without `-handler` or
`--version` here).

**Acceptance criteria**

- [ ] F-35, F-36 and F-39 are no longer in `PENDING`, and `uv run pytest
      src/tests/contract/test_flex_cli.py -q` passes.

### PLAN-0004-T07: Pin the shell session and the proxies

```yaml
status: done
depends_on: [PLAN-0004-T01]
agent: implementer
```

Add `src/tests/contract/test_shell_session.py` (markers `integration` and `shell`). A project
fixture has `.env` with `FLEX_CLI=1`, `env/.env`, `env/local/.env`, `env/local/extra.env`,
`env/.env.template`, `env/.bashrc`, `bin/` and `bin/stack/`. A fake `docker-compose` is on
`PATH`, and so is the real `lcli`, which the reload hooks call. Run `flex-cli` with
`FLEX_FIRST_COMMAND` set to commands that write what the session sees to files and then
`exit 0`, with `stdin=subprocess.DEVNULL`:

- **F-40:** without `FLEX_CLI`, the plain bash doesn't run `FLEX_FIRST_COMMAND`, and no
  `.flex-cli/cache/bin` is created.
- **F-41:** the variables of the env files, and their precedence.
- **F-42:** the order of the `PATH` entries, and the two exported variables.
- **F-43:** a proxy runs `docker-compose exec --workdir <dir> <container> <executable>
  <arguments>`; `CWD` in `FLEX_WORK_DIR`; the retry without `--workdir` when the fake prints
  `no such file or directory` and fails; arguments with spaces, quotes and `$` arrive literally.
- **F-44:** an alias proxy passes its arguments literally.
- **F-45:** calling a proxy from outside, after the session ended, uses the snapshots.
- **F-46:** `FLEX_CLI=true`, a variable set by `env/.bashrc`, and a function defined by a
  script in the completion directory are visible inside the session.
- **F-47:** `FLEX_FIRST_COMMAND` ending with `exit 115` starts a second session, and stdout
  contains `force reload`; `flex_reload` renders `env/.env.template` (skipped when `envsubst`
  is missing).
- **F-48:** the hooks clear the lcli cache directory and write
  `.flex-cli/cache/bin/bash_completion.d/lcli-bash-completion.sh`.
- **F-49:** the `PATH` that the fake `docker-compose` records has no `.flex-cli/cache/bin`.

Parametrize the proxy tests over `/bin/bash` and the `bash` found on `PATH`, as
`src/tests/unit/test_shell_scripts.py` does. Strict xfail tests for the C-19 target (a failing
proxied command makes the proxy exit with its status and shows its stderr) and for C-14
(`FLEX_FIRST_COMMAND='exit 4'` makes `flex-cli` exit 4).

**Acceptance criteria**

- [ ] F-40 to F-49 are no longer in `PENDING`, and `uv run pytest
      src/tests/contract/test_shell_session.py -q` passes on macOS with bash 3.2 and on Linux.
- [ ] Every session runs in its own process group with a timeout. A test whose session hangs
      (`FLEX_FIRST_COMMAND='sleep 600'`) is stopped by the timeout, after which
      `os.killpg(pgid, 0)` raises `ProcessLookupError`.

### PLAN-0004-T08: Pin integrations and close the inventory

```yaml
status: todo
depends_on: [PLAN-0004-T02, PLAN-0004-T04, PLAN-0004-T05, PLAN-0004-T06, PLAN-0004-T07]
agent: implementer
```

- **F-50:** with a stub `ansible` package on `PYTHONPATH` (built like the stubs in
  `src/tests/unit/test_lcli_command_registration.py`), a configuration whose
  `commands_wrappers` entry names the `flex_ansible` classes exposes the fixture plays;
  running one calls the fake `ansible-playbook` with the playbook, the inventory and today's
  hard-coded tags (`# Changes with C-21`). With `ansible` blocked by a `sitecustomize.py`,
  `lcli -- --help` exits 0.
- **F-51:** mark the bash-parametrized proxy tests of T07 with F-51 as well, and assert that
  `requires-python` in `pyproject.toml` is `>=3.11,<4`.
- **F-52:** parse the `docker-test` recipe of the `Makefile` and assert that it runs
  `flex-cli --version` and the help of `lcli` and `fcli`.
- Empty `PENDING` and make `test_inventory.py` require that it stays empty.

**Acceptance criteria**

- [ ] `PENDING` is empty and `uv run pytest src/tests/contract -q` passes.
- [ ] `uv run pytest src/tests/contract --durations=0` reports less than 90 seconds in total.
- [ ] `make test`, `make lint` and `make specs-check` pass.

## Validation

1. `make test` passes, and `uv run pytest src/tests/contract -q` reports no pending feature.
2. Each deliberate change with a precise target has a strict xfail test: `uv run pytest
   src/tests/contract -rx` lists xfail reasons for C-02, C-03, C-04, C-05, C-07, C-08, C-12,
   C-14 and C-19.
3. A spot check: changing one description in `src/lcli/config/commands.yml` makes at least one
   tree case and one black-box test fail.

## Risks

- **Pseudo-terminal tests are flaky.** Keep them few, wait for explicit output instead of
  sleeping, and use generous timeouts. The golden interactive cases carry most of the coverage.
- **Shell session tests depend on the machine's bash and tools.** Isolate `HOME`, `PATH` and the
  environment, use fake executables, and skip only the `envsubst` case when the tool is
  missing.
- **Golden cases encode legacy quirks.** That's intended: ADR-0009 lists what may change, and the
  `# Changes with C-NN` comments show where.
