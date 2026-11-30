# Testing

The tests pin down today's behavior so that refactorings can be done safely: a change in
behavior fails a test, and a deliberate change becomes a visible test update. This guide is for
humans and agents.

```bash
make test                                     # the whole suite with the coverage floor
uv run pytest src/tests/unit/test_lcli.py -q  # one file
uv run pytest -m "not shell"                  # select by marker
```

## Layout

| Path | Contents |
| --- | --- |
| `src/tests/unit/` | Tests of one module, mostly in-process |
| `src/tests/integration/` | Tests across several layers: real CLI subprocesses, the in-process lcli `App`, the bootstrapped flex-cli object graph |
| `src/tests/contract/` | Contract tests of the ADR-0009 features (see [Contract tests](#contract-tests)) |
| `src/tests/conftest.py` | Shared fixtures for every test under `src/tests/` |
| `src/tests/fixtures/configs/` | Command configs used as test input |
| `src/tests/fixtures/snapshots/` | Golden files (see [Snapshot tests](#snapshot-tests)) |
| `tools/specctl/tests/` | Tests of the spec tooling |

Test files are named `test_*.py` and use pytest functions with plain `assert`. Write one behavior
per test and type-hint test functions so that mypy checks them.

## Markers

Every new test module sets markers with `pytestmark` or decorators. `--strict-markers` is on by
default, so a misspelled marker fails the run.

| Marker | Use it for |
| --- | --- |
| `unit` | Fast in-process tests of one module, with no subprocesses |
| `integration` | Tests that run a CLI or several layers together, often in a subprocess |
| `shell` | Tests that start a real, non-interactive shell such as `bash` |
| `feature(*ids)` | Contract tests: the ADR-0009 features a test covers (see [Contract tests](#contract-tests)) |

## Shared fixtures

`src/tests/conftest.py` provides:

| Fixture | What it does |
| --- | --- |
| `isolated_home` | Points `HOME`, every `XDG_*` base directory and the cwd into `tmp_path`. Returns the home (`tmp_path / "home"`); the cwd is `tmp_path / "work"`. Use it for anything that writes under `~` or the cwd. |
| `argv` | Returns `set_argv(*arguments)`, which sets `sys.argv`. The original list is restored even if the code under test changes it in place. |
| `reset_singletons` | Autouse. Every test starts without the `Input` singleton or a cached pinject object graph (`ObjectManagerFactory.object_manager`, `api.factory.Factory.object_manager`). |
| `no_interactive_shell` | Autouse. Fails the test if it starts an interactive shell through `subprocess` (`bash -i`, `--init-file`, or a shell without `-c` or a script). |
| `snapshot` | Returns `check(text, name)`, which compares text with a golden file. |
| `lcli_app` | Returns `create(*arguments, commands=None)`, which builds an in-process lcli `App` in the isolated home. `commands` is YAML text written to `.lcli/commands.yml`. Terminal styling is off, and the App's global side effects are undone after the test. |

Other global state still needs care: restore `sys.path` with
`monkeypatch.setattr(sys, "path", list(sys.path))` when the code appends to it, and remove log
handlers that the code adds to named loggers (see the fixtures in
`src/tests/integration/test_handler_routing.py`). Run the suite in random order to find
order-dependent tests. `pytest-randomly` isn't a project dependency, so add it for the run:

```bash
uv run --with pytest-randomly pytest -p randomly
```

## Characterization tests and findings

Most tests characterize current behavior, including its quirks. When a test pins behavior that
looks wrong, it says so with a `# Finding: ...` comment or an xfail reason, and the finding is
recorded for a follow-up plan. Don't fix it in the same change: the fix needs its own plan, and the
test changes with the fix.

- **Quirk without a documented contract:** assert what happens today, for example
  `pytest.raises(AttributeError)`, and add a `# Finding:` comment.
- **Bug that breaks a documented contract** (for example an explicit `raise ConfigException` that
  crashes with `TypeError` first): assert the documented behavior and mark the test
  `@pytest.mark.xfail(raises=TypeError, strict=True, reason="Finding: ...")`. Fixing the bug turns
  the test into a strict XPASS failure, so the fix must remove the mark.
- **Invalid sample configs** are strict xfails with the validation error as the reason; see
  `src/tests/unit/test_lcli_config_samples.py`.

## Snapshot tests

Snapshot ("golden") tests compare output with files that are reviewed and committed under
`src/tests/fixtures/snapshots/`. The Fire-mode snapshots in
`src/tests/integration/test_fire_snapshots.py` record, for three representative command configs
(the built-in defaults, `src/lcli/config/samples/commands/gitw.yml` and
`src/tests/fixtures/configs/wrapper_with_params.yml`):

- the command tree that `Fire.get_available_commands` builds (`fire/<config>.tree.json`), and
- the output of `lcli -- --help` (`fire/<config>.help.txt`).

A snapshot test fails when the output changes, for example when a command description in one of
the configs changes. Snapshots are small and deterministic: JSON keys are sorted, and they hold no
timestamps, absolute paths or object addresses.

Use the `snapshot` fixture for new snapshot tests: `snapshot(actual_text, "<area>/<name>")`.

### Regenerate snapshots

Regenerating snapshots is an explicit step whose result is reviewed like any other code change:

1. Make the intended change, then run the tests with `UPDATE_SNAPSHOTS=1`, which writes the
   current output to the golden files instead of comparing it:

   ```bash
   UPDATE_SNAPSHOTS=1 make test
   ```

   To regenerate only some snapshots, select their tests:

   ```bash
   UPDATE_SNAPSHOTS=1 uv run pytest src/tests/integration/test_fire_snapshots.py
   ```

2. Review the diff with `git diff src/tests/fixtures/snapshots/`. Every changed line must be
   explained by the intended change.
3. Run `make test` without `UPDATE_SNAPSHOTS` and commit the updated snapshots together with the
   change that caused them.

A missing snapshot fails its test with a message that names the file; create it the same way.

## Testing the CLIs safely

- **In-process** tests are fast and measure coverage directly. Build an lcli `App` with the
  `lcli_app` fixture, then drive `Fire(app)` or `LcliPrompt(app, ...)`. The flex-cli object graph
  is bootstrapped from `flex_cli.etc.env.params` in `test_handler_routing.py`.
- **Subprocess** tests check what users see. Run `[sys.executable, "-m", "lcli", ...]` with the
  `isolated_home` fixture, `PYTHONPATH` set to `src`, `stdin=subprocess.DEVNULL`, a `timeout`,
  `capture_output=True` and `check=False`. Fire prints help to stderr, so check
  `stdout + stderr`. For exact comparisons, set `NO_COLOR=1` and `PYTHONWARNINGS=ignore` so that
  colors and interpreter warnings can't change the output.
- **Never start a real shell or command runner from interactive-mode tests.** Stub
  `CommandRunner.__call__`, `LcliPrompt._invoke_shell` and the screen clear, and make
  `subprocess.Popen` fail the test, as `test_interactive_navigation.py` does.
- `flex-cli` without `--help`, `--version` or `-handler` starts an interactive bash session. The
  `no_interactive_shell` guard fails such a test instead of hanging.

## Testing shell scripts and the shell emulator

- Start shells non-interactively only: `bash -c '...'` or `bash script`, with
  `stdin=subprocess.DEVNULL`. Mark these tests `shell`.
- `BashEmulatorFlexAware.Const.FLEX_BASH_PROXY_DIR` is computed from the cwd at import time.
  Point it into the test's cwd with `monkeypatch.setattr` before calling methods that clean or
  create the cache directory.
- Remove inherited `FLEX_*` variables (for example when the tests run inside a flex-cli shell) and
  stub `execute` to test `emulate_bash`; see `src/tests/unit/test_shell_emulator.py`.

## Contract tests

[ADR-0009](../architecture/decisions/ADR-0009-functional-baseline-for-the-architecture-consolidation.md)
lists the user-visible features of flex-cli 0.3.7 (F-01 to F-52) and what Phase 4 does with each:
keep it, change it as a deliberate change (C-NN) describes, or drop it (D-NN). Before the code
behind a feature is moved or rewritten, the feature needs a contract test in `src/tests/contract/`.
Contract tests observe behavior from the outside, so that a rewrite doesn't change them: through
the console scripts, files and the recorded calls of fake executables, or through golden cases
that an adapter runs against each implementation. The characterization tests above exercise
internal classes and go away with them.

```bash
uv run pytest src/tests/contract -q
```

### Contract test layout

| Path below `src/tests/contract/` | Contents |
| --- | --- |
| `conftest.py` | The `workspace`, `cli`, `pty_session` and `adapter` fixtures |
| `harness.py` | The classes behind the fixtures; import them to type-hint tests |
| `inventory.py` | Reads the inventory of ADR-0009, finds the feature ids that the tests use, and holds `PENDING` |
| `test_inventory.py` | The inventory check |
| `adapters/` | `ADAPTERS`, the implementations that golden cases run against, and `expectations()` |
| `adapters/legacy.py` | The adapter for today's code |
| `shell_words.py` | `shell_words()`, which splits a shell command line into words where `/bin/sh` does, for comparing command lines |
| `cases/tree/*.yaml` | Golden cases: configuration files in, neutral command tree out |
| `cases/render/*.yaml` | Golden cases: command, variables and answers in, shell command out |
| `cases/interactive/*.yaml` | Golden cases: input lines in, commands run and output out |
| `test_*.py` | The contract tests, and the tests of the harness |

`adapters/legacy.py` is the only contract module that imports `lcli`, `flex_framework`,
`flex_ansible` or `fire`.

### The feature marker

Mark each contract test with the ids of the features it covers, as a decorator, in `pytestmark`
or in `pytest.param(..., marks=...)`:

```python
@pytest.mark.feature("F-12", "F-13")
def test_variables_reach_the_command(workspace: Workspace, cli: Cli) -> None: ...
```

Golden cases list their ids under `features:`. The inventory check parses the test code instead
of importing it, so pass the ids as string literals to `pytest.mark.feature(...)`, or to an alias
named `feature` (`feature = pytest.mark.feature`). A test of user-visible behavior that ADR-0009
doesn't list gets no marker but a `# Gap:` comment, and the task reports the gap (ADR-0009,
decision 7).

### Running programs

The `workspace` fixture builds on `isolated_home`. Below `tmp_path`, `home/` is `HOME`, `work/` is
the cwd of the test and of the programs it runs, and `fakebin/` holds the fake executables. These
methods write files, dedenting the text so that triple-quoted strings can follow the test's
indentation, and return their paths:

| Method | Writes |
| --- | --- |
| `user_config(path, text)` | `home/.config/.lcli/<path>` |
| `project_config(path, text)` | `work/.lcli/<path>` |
| `project_file(path, text, mode=None)` | `work/<path>`, with `mode` such as `0o755` |
| `fake_executable(name, stdout="", stderr="", exit_code=0, *, directory=None)` | `fakebin/<name>`, or `work/<directory>/<name>` (see [Fake executables](#fake-executables)) |

`workspace.env()` is the environment of the programs that a test runs. Nothing is inherited from
the environment of the test run: `HOME` and every `XDG_*` variable point into `tmp_path`, `PATH` is
`fakebin/`, the virtual environment's `bin` and `/usr/bin:/bin`, `NO_COLOR=1` and
`PYTHONWARNINGS=ignore`. `SHELL`, `TERM` and the locale variables aren't set.

`cli(program, *args, input=None, env=None, cwd=None, timeout=60)` runs a console script of the
virtual environment (`lcli`, `fcli`, `flex-cli`) as a user would, or an executable given by a
path that contains a slash. It returns `CliResult(returncode, stdout, stderr)`; `result.output` is
`stdout + stderr`, for output such as Fire's help that goes to stderr. `env` updates
`workspace.env()` (a `None` value removes a variable), `cwd` is relative to `work/`, and stdin is
`/dev/null` unless `input` is given. The program runs in its own process group: when it doesn't
finish within `timeout` seconds, the whole group is killed and `CliTimeout` is raised, with the
group id in `pgid`. A missing console script fails the test with a hint to run `make setup`.

```python
from .harness import Cli, Workspace


@pytest.mark.feature("F-19")
def test_git_status_runs_git(workspace: Workspace, cli: Cli) -> None:
    workspace.project_config("commands.yml", GIT_TOOL)  # YAML text that exposes the Git tool
    workspace.fake_executable("git", stdout="nothing to commit\n")

    result = cli("lcli", "git", "status")

    assert result.returncode == 0, result.output
    assert [(call["name"], call["argv"]) for call in workspace.calls()] == [
        ("git", ["status"])
    ]
```

### Fake executables

Fake executables stand in for `git`, `docker-compose`, `ansible-playbook`, `./deploy` and other
programs, so that no contract test starts a real one. Each run of a fake appends one JSON object
to `calls.jsonl`, prints the configured `stdout` and `stderr`, and exits with `exit_code`.
`workspace.calls()` returns the runs, oldest first, as `{"name", "argv", "cwd", "env"}`: `argv`
holds the arguments as the fake received them (without the program), whatever spaces, quotes, `$`
or newlines they contain, and `env` holds `HOME`, `PATH` and the `FLEX_*` variables. Fakes in
`fakebin/` are found on `PATH`; `directory="."` writes the fake to `work/`, for a command that runs
`./deploy`. Writing a fake again replaces it.

### Golden cases

A golden case is one YAML file below `cases/<kind>/` with `features`, the inputs, and `expect`, the
expected results, written by hand. An adapter turns the inputs into results for one
implementation. Golden-case tests take the `adapter` fixture, which is parametrized over
`ADAPTERS`, so that every case runs against every implementation, and compare the results with
`expectations(case, adapter)` from `adapters`. A failing case prints the actual result as YAML.
Neutral command trees are lists of `{path, description, runnable, params}` entries sorted by path,
without names that start with `-`, the reserved management commands of ADR-0010 rule 8 and the
`h` method (D-04).

When a deliberate change alters the result of a case, the case adds the result after the change
under `expect_after`. Each adapter module declares the changes that its implementation has made
in `IMPLEMENTS`, which is empty for `adapters/legacy.py`. `expectations()` starts from `expect` and
takes the keys of the `expect_after` entry of every change that the adapter implements:

```yaml
features: [F-13]
expect:
  command: echo hello world
expect_after:
  C-07:
    command: echo 'hello world'
```

Tree cases (`cases/tree/`, run by `test_trees.py`) give `user` and `project`, relative paths
mapped to file text that is written below `home/.config/.lcli/` and `work/.lcli/`, and expect the
neutral `tree`. In an entry, `runnable` tells whether the command runs something rather than only
listing subcommands, and `params` lists the configured parameters of a command, or the parameters
of a Python callable. The optional `resolve` maps command paths, as typed after `lcli`, to the
tree path of the command that they reach, or `null`. In `adapters/legacy.py`, `build_app()` builds
lcli's `App` in-process from such files and restores the global state that lcli changes.

Render cases (`cases/render/`, run by `test_rendering.py`, whose docstring describes the format)
give `config`, the project's command file, the `command` path, the `answers` to the parameters
that are prompted for, `cli_values` given as `--<name> <value>`, `extra_args` such as
`["-", "now"]`, and `choices_output`, what the `choices_cmd` of a parameter prints. They expect
the `command` string passed to `/bin/sh -c`, its `cwd` relative to `work/`, the parameters that
were prompted for (`prompts`), the choices that each prompt offered (`offered`), and the
commands that listed choices (`choices_commands`). Commands are compared by their shell words
(`shell_words.py`): the blanks between words don't change what `/bin/sh` runs, so cases don't
pin them, but quotes and escapes do. In `adapters/legacy.py`, `render()` runs the command
through Fire in-process: the prompts answer from the case and record what their completer
offers, a `choices_cmd` is recorded instead of run, and `subprocess.Popen` records the call
instead of starting a process. `test_command_line.py` runs the real `lcli` with fake
executables, on a pseudo-terminal when a test answers a prompt or interrupts a command.

### Pseudo-terminal sessions

The `pty_session` fixture starts a program on a pseudo-terminal, for interactive mode. The program
runs in its own session with the terminal as its controlling terminal, `TERM=xterm-256color` and
`PROMPT_TOOLKIT_NO_CPR=1`; otherwise `program`, `env` and `cwd` work as for `cli`. Use the session
as a context manager:

```python
with pty_session("lcli", "-i") as session:
    session.expect("^> ")  # the prompt
    session.send("q")
    session.expect("Bye")
    assert session.close() == 0
```

- `send(line)` types the line and presses Enter; `send("\x03", end="")` presses Ctrl-C.
- `expect(pattern, timeout=10)` waits until the output matches the regular expression and returns
  the output since the previous match. ANSI escape sequences are removed and line ends are `\n`
  before matching. When the pattern doesn't appear in time, or the program ends first, the test
  fails and shows the output.
- `close(timeout=10)` waits for the program to exit and returns its exit code. A program that
  doesn't exit is killed with its process group, and so is a program that still runs when the
  `with` block ends.

Pseudo-terminal tests are slower and more fragile than golden cases: keep them few, wait for
explicit output instead of sleeping, and use generous timeouts. They are skipped where Python has
no `pty` module.

Interactive mode has both golden cases and pseudo-terminal tests. The golden cases in
`cases/interactive/`, run by `test_interactive.py`, carry most of the coverage, and the docstring
of `test_interactive.py` describes their format: a case gives the configuration, the arguments
after `lcli -i`, the input lines, the answers to the chooser of `/`, what configured commands
print or their exit codes, and texts to complete with Tab. It expects the final context, the
configured commands that ran, the command lines that ran through the shell (compared by their
shell words, as render cases compare commands), what the chooser offered, the completions, how
often the screen was cleared, and fragments of the transcript that must appear in order. In
`adapters/legacy.py`, `run_session()` runs lcli's `LcliPrompt` in-process, with stubs instead of
the shell, the screen clearing and the full-screen chooser. `test_interactive_pty.py` runs a few
sessions of the real `lcli -i` on a pseudo-terminal.

### PENDING and the inventory check

`test_inventory.py` reads the rows `| F-NN | ... | <disposition> |` of the inventory tables of
ADR-0009 and checks that:

- every feature that ADR-0009 keeps or changes has a contract test or is in `PENDING`, in
  `inventory.py`;
- no feature in `PENDING` has a contract test, and `PENDING` lists only features that are kept or
  changed;
- every feature id that a test uses is listed in ADR-0009 and isn't dropped;
- `PENDING` is empty.

`PENDING` started with every feature that isn't dropped, and the tasks of PLAN-0004 removed each
feature as they added its first contract test. Every feature has a contract test now, so `PENDING`
must stay empty: a feature added to the inventory comes with its contract test. Failures name the
ids, and where the tests use them.

### Changing a contract test

Contract tests pin the functional baseline. ADR-0009 (decision 3) allows a contract test's
expectations to change only in the task that implements a listed deliberate change (C-NN) or
removal (D-NN), and the commit message names it. A test that pins behavior that a deliberate
change will alter says so with a `# Changes with C-NN` comment. When ADR-0009 specifies the
target precisely, a separate test asserts it in advance and is marked
`@pytest.mark.xfail(strict=True, reason="C-NN: ...")`; the task that implements the change removes
the mark. Any other behavior change is a regression: the task blocks instead of updating the test
(AGENTS.md, rule 3).

Contract tests pin documented, user-visible behavior. They don't pin incidental artifacts, such
as the blanks in a command line or debug output, and what only the old framework does is marked
with the deliberate change that replaces it. A defect that contradicts a documented feature isn't
pinned either: a test asserts the documented behavior and is marked
`xfail(strict=True, reason="Finding: ...")` for the implementations that have the defect, as in
`test_rendering.py` and `test_interactive.py`. A golden case that would show such a defect leaves
that behavior out.

## Coverage floor

`make test` fails when total coverage is below `COVERAGE_PERCENTAGE` in the `Makefile` (80%). The
floor is the lowest total measured across the Python versions in the CI matrix, rounded down.
coverage.py counts statements differently from Python 3.14 on: when the floor was set, the suite
measured 81.46% on Python 3.11 to 3.13 and 80.93% on 3.14 and 3.15. Raise the floor when coverage
grows, measured the same way; never lower it to make a check pass.

## Bug fixes need a regression test

Every bug fix comes with a test that fails without the fix and passes with it. If the bug was
pinned by a characterization test or a strict xfail, update that test in the same change and
explain the behavior change in the commit message.
