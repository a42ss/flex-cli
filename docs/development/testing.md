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
