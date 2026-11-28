---
id: PLAN-0001
title: Stabilize the baseline
status: approved
owner: georgebabarus
created: 2026-11-28
updated: 2026-11-28
adrs: [ADR-0003]
depends_on: []
approval:
  by: georgebabarus
  date: 2026-11-28
  digest: "sha256:bab7cea670b55504e9f34d070fc9acd184f2f390b5817e04c2283e7622392499"
---

# PLAN-0001: Stabilize the baseline

## Context

The [baseline review](../reviews/2026-11-28-baseline-review.md) found:

- the default install is broken (R-01, R-25);
- declared Python support, packaging and versioning are wrong (R-02, R-04, R-05);
- failures exit with code 0 (R-03);
- `flex-cli --version` starts a shell (R-06);
- shell handling is unsafe (R-07, R-08), and the proxies fail on macOS (R-11);
- the codebase carries dead code (R-13) and latent bugs (R-12);
- the lint gate and CI don't give a trustworthy signal (R-21, R-22, R-23).

Every later phase, and every agent-implemented task, depends on a working product and truthful
quality gates, so this plan comes first. It deliberately keeps the existing toolchain (Poetry
1.6.1, black, isort, flake8, mypy, bandit). Modernizing it is PLAN-0002.

## Goals

- `pip install .` and the published wheel are the same `flex-cli` distribution, with the
  `flex-cli`, `lcli` and `fcli` commands, and `lcli` works without the `ansible` extra.
- `lcli` exits non-zero when a wrapped command or the tool itself fails.
- The declared Python support (3.11 or newer, [ADR-0003](../architecture/decisions/ADR-0003-supported-python-versions.md))
  is tested in CI on 3.11 and 3.12.
- `make lint` and `make test` pass locally and are blocking in CI.
- Review findings R-01 to R-06, R-07 (proxy arguments), R-08, R-11, R-12, R-13 and R-25 are
  resolved.

## Non-goals

- Replacing Poetry, black, isort or flake8, and adding Python 3.13–3.15 to CI. Both are PLAN-0002.
- Restructuring packages, replacing pinject or moving files on disk (ADR-0005, ADR-0007,
  ADR-0008).
- Making every subprocess call follow ADR-0006. This plan only fixes proxy argument quoting and
  the shell-based filesystem operations.
- Upgrading dependencies that no task names (for example pyfiglet or fire).
- The Jenkins pipelines (`.jenkins/`), and any Dockerfile change beyond its base image.

## Approach

Make small, independent fixes inside the existing structure, each with a regression test. The
order is:

1. make the gates usable (T01);
2. fix the product (T02–T11);
3. remove misleading tooling (T12);
4. make CI blocking (T13);
5. lock in the gains with smoke tests and a coverage floor (T14).

Conventions for every task:

- **CLIs in tests.** Run them as subprocesses with `HOME` and the cwd set to `tmp_path`,
  `PYTHONPATH` set to the repository's `src`, stdin closed and a timeout. Never start an
  interactive shell.
- **The `Input` singleton.** `flex_framework.console.input.Input` is process-wide. Tests that
  construct it must reset it (`monkeypatch.delattr(Input, "instance", raising=False)`) and set
  `sys.argv`.
- **A missing optional dependency.** Simulate it with `monkeypatch.setitem(sys.modules,
  "ansible", None)`, or in a subprocess run `sys.modules["ansible"] = None` before importing
  `lcli`.
- **Lock files.** Refresh them with the Poetry 1.6.1 in `venv/`, using `--no-update`.

## Tasks

### PLAN-0001-T01: Repair the format target and make the lint gate pass

```yaml
status: done
depends_on: []
agent: implementer
```

The `format` target in `Makefile` calls `$(VENV)/bin/isort` and `$(VENV)/bin/black`, which don't
exist because the tools live in the Poetry-managed environment. The targets `lint`, `lint_fix` and
`format` depend on the undefined variable `$(INSTALL_STAMP)`. And `src/flex_framework/shell/bash.py`
isn't black-formatted, so `make lint` stops before flake8, mypy and bandit run.

- Make `format` run isort and black through `$(POETRY) run`, with the same options as `lint_fix`.
- Change the `$(INSTALL_STAMP)` prerequisites to `$(INSTALL_FLAG)`.
- Run `make format` and commit the resulting formatting change.

**Acceptance criteria**

- [ ] `make format` exits 0.
- [ ] `make lint` exits 0, and its output shows isort, black, flake8, mypy and bandit all ran.
- [ ] Under `src/`, `git diff --stat main` lists only `src/flex_framework/shell/bash.py`, and that
      change is formatting only.
- [ ] `make test` passes.

### PLAN-0001-T02: Make the Ansible integration optional and fix its builder registration

```yaml
status: done
depends_on: [PLAN-0001-T01]
agent: implementer
```

`src/lcli/command/__init__.py` imports `flex_ansible` (and therefore `ansible`) unconditionally,
so `lcli` can't start without the `ansible` extra (R-01). It also registers the wrapper class
`AnsibleWrapper` instead of its builder `AnsibleWrapper._Builder`, and registers `WrappersBuilder`
twice. As a result `CommandBuilderFactory.create` raises `AttributeError` instead of
`BuilderException` for entries no builder handles, and Fire mode crashes (R-25,
`src/lcli/app_mode/fire.py:158`).

- Import `flex_ansible` inside a guard and register `AnsibleWrapper._Builder` only when the
  import succeeds. Catch `ModuleNotFoundError` only when its `name` is `ansible` or starts with
  `ansible.`, and re-raise anything else.
- Register each builder exactly once.
- In `src/lcli/__main__.py`, print the `ModuleNotFoundError` message to stderr and name the
  missing module (`error.name`). When the module is `ansible`, suggest
  `pip install "flex-cli[ansible]"`.

**Acceptance criteria**

- [ ] With `ansible` not importable, `python -m lcli -- --help` exits 0, and its output starts with
      `NAME` and contains `lcli`.
- [ ] Given a project config `./.lcli/commands.yml` with a `cli` entry directly under a `group`
      (an entry no builder handles), `python -m lcli -d -- --help` exits 0. The entry is skipped
      with a logged warning.
- [ ] When `ansible` is importable (stub modules in `sys.modules`), the `ansible_wrapper` builder
      is registered.
- [ ] Each builder class appears exactly once in `CommandBuilderFactory._builders_available`.
- [ ] These tests pass whether or not `ansible` is installed in the test environment.

### PLAN-0001-T03: Propagate failures as non-zero exit codes in lcli

```yaml
status: done
depends_on: [PLAN-0001-T02]
agent: implementer
```

R-03 has three parts:

- `CommandRunner.__call__` (`src/lcli/command/subprocess.py`) ignores the return code of
  `implicit` and `bash-script` commands.
- `lcli.__main__.main` catches every exception and returns normally.
- In interactive mode, `LcliPrompt._invoke_command` re-runs a command through the shell when any
  exception occurs (`src/lcli/app_mode/interactive.py:332-339`).

Changes:

- Add `CommandFailedError(CommandException)` with a `returncode` attribute to
  `src/lcli/command/exceptions.py`. `CommandRunner` raises it when an `implicit` or `bash-script`
  command exits non-zero. The `list` and `json` output modes keep their current behavior.
- In `src/lcli/__main__.py`:

  | Outcome | Exit code |
  | --- | --- |
  | `CommandFailedError` | Its `returncode` |
  | Unexpected exception | 1, with the message on stderr |
  | Missing module | 1 |
  | `KeyboardInterrupt` | 130 |

- In `src/lcli/app_mode/interactive.py`, catch `CommandFailedError` before the generic handlers,
  print `With errors (exit code N)` and keep the session running. Never fall back to
  `_invoke_shell` for it.

**Acceptance criteria**

- [ ] Given `./.lcli/commands.yml` with a `wrapper` entry `demo` (`args.wrapper: base_wrapper`,
      shaped like `src/lcli/config/samples/commands/gitw.yml`) whose `cli` subcommand `fail` runs
      `exit 3`, `python -m lcli -d demo fail` exits with status 3. A subcommand that runs `true`
      exits with 0. Both are subprocess tests.
- [ ] Unit tests on `lcli.__main__.main`, with the application patched, show that an exception
      prints the error to stderr and exits 1, and that `KeyboardInterrupt` exits 130.
- [ ] A unit test on `LcliPrompt._invoke_command`, with a runner stub that counts calls, shows a
      failing configured command runs exactly once and the prompt continues.
- [ ] The README documents that `lcli` exits with the wrapped command's exit code.

### PLAN-0001-T04: Declare Python 3.11 or newer and test it in CI

```yaml
status: done
depends_on: [PLAN-0001-T01]
agent: implementer
```

Implement [ADR-0003](../architecture/decisions/ADR-0003-supported-python-versions.md) with the
current toolchain (R-02).

- In `pyproject.toml`, set `python = ">=3.11,<4.0"`. Refresh `poetry.lock` with
  `venv/bin/poetry lock --no-update`, then re-export the requirements files with `make freeze`.
- In `.github/workflows/python-package.yml`, set the matrix to `["3.11", "3.12"]`.
- In `Dockerfile`, set the default `PYTHON_VERSION` to `3.12-slim`.
- State the supported versions in `README.md`.

**Acceptance criteria**

- [ ] `pyproject.toml` declares `python = ">=3.11,<4.0"`, and `venv/bin/poetry check --lock`
      exits 0.
- [ ] The metadata of a wheel built with `make build` contains `Requires-Python: >=3.11,<4.0`.
- [ ] The Build workflow's matrix is exactly 3.11 and 3.12.
- [ ] `make test` passes on Python 3.11 and on 3.12. For example, recreate the environment with
      `make clean && make install_all SYSTEM_PYTHON="$(uv python find 3.11)"`, running
      `uv python install 3.11` first if needed.
- [ ] The Dockerfile's default `PYTHON_VERSION` is `3.12-slim`, and the README states that
      Python 3.11 or newer is required.

### PLAN-0001-T05: Use a single source for the package version

```yaml
status: done
depends_on: [PLAN-0001-T04]
agent: implementer
```

`src/flex_cli/__init__.py` hard-codes `0.1.35`, while the package is `0.3.7`. `make build` only
updates `pyproject.toml` and `src/lcli/__init__.py` (R-05).

- Make `src/flex_cli/__init__.py` re-export `__version__` from `lcli`.
- Add a unit test asserting that `flex_cli.__version__`, `lcli.__version__` and
  `[tool.poetry].version` in `pyproject.toml` (read with `tomllib`) are all equal.

**Acceptance criteria**

- [ ] `PYTHONPATH=src python -c "import flex_cli, lcli; print(flex_cli.__version__, lcli.__version__)"`
      prints the same version twice, matching `pyproject.toml`.
- [ ] The new test fails when any of the three values differs. Verify by temporarily changing one.
- [ ] No new file needs a manual version bump: `make build` keeps the test green.

### PLAN-0001-T06: Make flex-cli --version print the version and drop the no-op --flush-cache flag

```yaml
status: done
depends_on: [PLAN-0001-T05]
agent: implementer
```

`--version` and `--flush-cache` are parsed but never used. `flex-cli --version` falls through to
the default handler and starts an interactive bash session (R-06).

- In `FlexCli.launch` (`src/flex_cli/application/flex_cli.py`), when `--version` is given,
  return `CliResponse(0, f"flex-cli {__version__}")` before routing to a handler.
- Remove the unused `--flush-cache` argument from `src/flex_framework/console/input.py`.

**Acceptance criteria**

- [ ] `python -m flex_cli --version` prints `flex-cli <version>` and exits 0 without starting bash.
      Test it as a subprocess with `HOME` and the cwd in a temp dir, stdin closed and a
      10-second timeout.
- [ ] `python -m flex_cli --help` no longer lists `--flush-cache`.
- [ ] Tests cover both.

### PLAN-0001-T07: Build one distribution from pyproject.toml

```yaml
status: done
depends_on: [PLAN-0001-T02, PLAN-0001-T04]
agent: implementer
```

`pip install .` builds a different distribution (`lcli`) from the one published to PyPI
(`flex-cli`), because `pyproject.toml` has no `[build-system]` (R-04). The project links also
point to an old repository name (R-24).

- Add to `pyproject.toml`:

  ```toml
  [build-system]
  requires = ["poetry-core>=1.7,<2"]
  build-backend = "poetry.core.masonry.api"
  ```

- Delete `setup.py`, `setup.cfg` and `MANIFEST.in`. Only setuptools read them, and pytest
  already ignores the settings in `setup.cfg`.
- Move `types-PyYAML` from the runtime dependencies to the `build` group.
- Keep `setuptools` as a runtime dependency, with a comment explaining that pyfiglet 0.8 imports
  `pkg_resources` (it goes away when PLAN-0002 upgrades pyfiglet).
- Point `repository` and `homepage` to `https://github.com/a42ss/flex-cli`.
- Refresh the lock with `venv/bin/poetry lock --no-update`.
- Update `./install` and the README installation section (`pip install .` and
  `pip install ".[ansible]"`).

**Acceptance criteria**

- [ ] `python -m pip wheel . --no-deps -w <tmp>` builds `flex_cli-<version>-py3-none-any.whl`.
- [ ] That wheel's `entry_points.txt` defines `flex-cli`, `lcli` and `fcli`. Its `METADATA`
      requires `python-dotenv` and `setuptools`, but not `types-PyYAML`.
- [ ] The wheel contains `flex_framework/shell/.bashrc`, `lcli/config/schema/commands.json`, and
      the executable files `flex_framework/shell/bash_proxy_symlink` and
      `flex_framework/shell/bash_alias_symlink`.
- [ ] In a fresh virtualenv with `HOME` set to a temp dir, `pip install <wheel>` followed by
      `lcli -- --help` and `flex-cli --help` both exit 0.
- [ ] `setup.py`, `setup.cfg` and `MANIFEST.in` no longer exist. `venv/bin/poetry check --lock`,
      `make lint` and `make test` pass.
- [ ] The README and `./install` describe only commands that work.

### PLAN-0001-T08: Remove dead and shadowed code

```yaml
status: todo
depends_on: [PLAN-0001-T01]
agent: implementer
```

Several modules are never imported or are duplicated (R-13).

- Delete:
  - `src/flex_framework/application.py` (shadowed by the `application/` package);
  - `src/flex_cli/command/wrapper.py` and `src/flex_ansible/command/wrapper.py` (empty, and
    shadowed by packages of the same name);
  - `src/lcli/command/envirnement.py` (empty);
  - the placeholder test `src/tests/unit/test_x.py`.
- In `src/flex_framework/config/__init__.py`, import `Config` from `.model` instead of redefining
  it. Keep `Config`, `Deployment`, `ConfigException`, `dict_merge` and `ObjectManagerSpec`
  importable from `flex_framework.config`.

**Acceptance criteria**

- [ ] None of the five files exist.
- [ ] `grep -rn "^class Config\b" src/flex_framework` matches only
      `src/flex_framework/config/model.py`.
- [ ] `PYTHONPATH=src python -c "from flex_framework.config import Config, Deployment, ConfigException, dict_merge, ObjectManagerSpec; from flex_framework.config.reader import ConfigReader"`
      succeeds, and `flex_framework.config.Config is flex_framework.config.model.Config`.
- [ ] `make lint` and `make test` pass.

### PLAN-0001-T09: Fix latent correctness bugs

```yaml
status: todo
depends_on: [PLAN-0001-T01]
agent: implementer
```

Three latent bugs (R-12):

- In `src/flex_cli/etc/env.py`, write `"locations": ["SYS", "HOME", "CWD"]` (the missing commas
  produce one concatenated string).
- In `src/flex_framework/logger.py`, when `LoggerFactory.create` receives no `data`, use
  `self.get_logger_config("application")` instead of calling `Dict[str, str]()`, which raises
  `TypeError`.
- Replace the builtin `exit(...)` with `sys.exit(...)` in `src/flex_framework/console/otput.py`,
  `src/flex_framework/api/application.py` and `src/flex_framework/application/__init__.py`.

**Acceptance criteria**

- [ ] A test asserts `params["configuration"]["locations"] == ["SYS", "HOME", "CWD"]`.
- [ ] A test calls `LoggerFactory(Deployment({"logger": {}})).create()` with `HOME` in a temp dir,
      and gets a `Logger` that writes under that directory.
- [ ] A test shows `CliResponse(3).send_response()` raises `SystemExit` with code 3 when
      `builtins.exit` is removed (`monkeypatch.delattr(builtins, "exit")`).
- [ ] No call to the builtin `exit()` remains in `src/flex_framework`.
- [ ] `make lint` and `make test` pass.

### PLAN-0001-T10: Harden argument quoting and filesystem operations in the shell layer

```yaml
status: todo
depends_on: [PLAN-0001-T01]
agent: implementer
```

Proxy arguments are wrapped in double quotes before running with `shell=True` (R-07), and the
cache cleanup and symlink creation shell out (R-08).

- In `SimpleShellProxy.get_arguments` (`src/flex_framework/shell/proxy.py`), quote each argument
  with `shlex.quote`.
- In `BashEmulatorFlexAware.clean_cache_directory` (`src/flex_framework/shell/bash.py`), use
  `shutil.rmtree(path, ignore_errors=True)` instead of `os.system("rm -rf ...")`.
- In `BashEmulatorFlexAware.init_bash_proxy_commands`, create the symlinks with `os.symlink`
  instead of running `ln -s` through the shell.
- Note for tests: `Const.FLEX_BASH_PROXY_DIR` is computed from `os.getcwd()` at import time (R-16,
  addressed later by ADR-0007), so patch it.

**Acceptance criteria**

- [ ] With `sys.argv[1:]` set to `a b`, `$HOME`, `"q"`, a backtick-quoted `id` and `it's`,
      `SimpleShellProxy.execute("printf '<%s>\n'")` prints each of the five arguments literally,
      wrapped in `<` and `>`, one per line.
- [ ] `clean_cache_directory` removes a cache directory whose path contains a space and a `;`,
      and leaves a sibling directory untouched.
- [ ] Given a `FLEX_BASH_PROXY_META` JSON with one container proxy and one alias,
      `init_bash_proxy_commands` creates both symlinks, pointing to `bash_proxy_symlink` and
      `bash_alias_symlink`, without calling `subprocess` (patched to fail the test if called).
- [ ] `grep -nE "os.system|ln -s" src/flex_framework/shell/bash.py` finds nothing, and
      `make lint` and `make test` pass.
- [ ] The README notes that proxy arguments are now passed literally, with no shell expansion of
      `$VAR` or backticks.

### PLAN-0001-T11: Make the proxy scripts portable to bash 3.2 and argument-safe

```yaml
status: todo
depends_on: [PLAN-0001-T01]
agent: implementer
```

`src/flex_framework/shell/bash_proxy_symlink` and `bash_alias_symlink` use the bash 4 syntax
`${VAR^^}`, which fails with "bad substitution" on macOS's bash 3.2 (R-11). The alias script also
runs `bash -c "${CMD} $*"`, which re-splits arguments (R-07).

- Replace each `${VAR^^}` with `$(printf '%s' "$VAR" | tr '[:lower:]' '[:upper:]')`. The indirect
  expansion `${!NAME}` already works in bash 3.2.
- In `bash_alias_symlink`, run `bash -c "${CURRENT_COMMAND_NAME} \"\$@\"" "$CURRENT_SCRIPT_NAME" "$@"`
  so that arguments arrive as positional parameters.
- Add pytest tests that execute each script through a symlink, using `/bin/bash` when it exists
  (bash 3.2 on macOS) and `bash` from `PATH` otherwise:
  - **Alias script.** A symlink `my-alias` with `FLEX_ALIAS_MY_ALIAS='printf "<%s>\n"'`.
  - **Proxy script.** A symlink `my-tool`; stub `flex-cli` and `docker-compose` executables on
    `PATH`, where the `flex-cli` stub prints its arguments one per line; and the variables
    `FLEX_CONTAINER_MY_TOOL=app`, `FLEX_CONTAINER_EXECUTABLE_MY_TOOL=tool` and
    `FLEX_SHELL_PROXY_ENV_NAME=test`.

**Acceptance criteria**

- [ ] `grep -n '\^\^' src/flex_framework/shell/bash_proxy_symlink src/flex_framework/shell/bash_alias_symlink`
      finds nothing.
- [ ] The alias test passes the arguments `a b`, `"q"` and `$HOME` through unchanged and prints
      `<a b>`, `<"q">` and `<$HOME>`.
- [ ] The proxy test shows the stub `flex-cli` receives `-handler flex/bash/proxy`, then `exec`,
      the container `app`, the executable `tool` and the original arguments, in order.
- [ ] Both tests pass with macOS `/bin/bash` 3.2 and with bash 5.

### PLAN-0001-T12: Remove obsolete and misleading tooling files

```yaml
status: todo
depends_on: [PLAN-0001-T07]
agent: implementer
```

Several files describe tooling that no longer exists or targets end-of-life Python versions
(R-22). The README and Sphinx pages tell users to run invoke tasks.

- Delete `tox.ini`, `azure-pipelines.yml`, `.github/workflows/python-package-conda.yml`,
  `.github/workflows/python-app.yml`, `tasks.py` and `TODO.md`.
- Remove `invoke` from the `build` dependency group and refresh the lock with
  `venv/bin/poetry lock --no-update`.
- In `README.md`, `docs/source/installing.rst` and `docs/source/contributing.rst`, replace the
  invoke instructions with Makefile targets (`make install_all`, `make test`, `make lint`,
  `make build`).
- In the README, remove the unused dependencies `tk` and `appJar` from the dependency list, and
  point the contribution link to `https://github.com/a42ss/flex-cli/issues/new`.

**Acceptance criteria**

- [ ] None of the six files exist.
- [ ] `git grep -nE "invoke (install|build|test|coverage)|tasks\.py|tox|azure-pipelines" -- README.md docs/source`
      finds nothing.
- [ ] `invoke` appears in neither `pyproject.toml` nor `poetry.lock`, and
      `venv/bin/poetry check --lock` passes.
- [ ] `make lint` and `make test` pass.

### PLAN-0001-T13: Make CI checks blocking and current

```yaml
status: todo
depends_on: [PLAN-0001-T04, PLAN-0001-T12]
agent: implementer
```

CI lint runs with `--exit-zero`, the actions are pinned at v2/v3, and CodeQL uses the deprecated
v2 action (R-21, R-23).

- In `.github/workflows/python-package.yml`:
  - use `actions/checkout@v7` and `actions/setup-python@v7`;
  - install with the same command developers use, `make install_all SYSTEM_PYTHON="$(which python)"`;
  - run `make lint` and `make test` as blocking steps;
  - remove the ad hoc flake8 steps and the deprecated `codecov/codecov-action@v2` step (PLAN-0002
    redesigns coverage reporting).
- In `.github/workflows/codeql-analysis.yml`, use `actions/checkout@v7` and
  `github/codeql-action/init@v4` and `analyze@v4`, with `build-mode: none` for Python, and remove
  the Autobuild step.

**Acceptance criteria**

- [ ] `python-package.yml` installs with `make install_all`, runs `make lint` and `make test` on
      Python 3.11 and 3.12, and contains no `--exit-zero`.
- [ ] Neither workflow file references a `@v2` or `@v3` action.
- [ ] Every workflow file parses:
      `python -c "import sys, yaml; [yaml.safe_load(open(p)) for p in sys.argv[1:]]" .github/workflows/*.yml`
      exits 0.
- [ ] The workflow's steps succeed locally: `make install_all SYSTEM_PYTHON=<python3.12>`, then
      `make lint`, then `make test`.

### PLAN-0001-T14: Add smoke tests and a coverage floor

```yaml
status: todo
depends_on: [PLAN-0001-T02, PLAN-0001-T03, PLAN-0001-T06, PLAN-0001-T07, PLAN-0001-T08, PLAN-0001-T09, PLAN-0001-T10, PLAN-0001-T11]
agent: implementer
```

Nothing currently stops import-time and entry-point regressions like R-01 and R-02 (R-20).

- Add `src/tests/unit/test_imports.py`. It imports every module of `lcli`, `flex_cli` and
  `flex_framework` (via `pkgutil.walk_packages`), and of `flex_ansible` only when `ansible` is
  importable.
- Add `src/tests/integration/test_cli_smoke.py`. It runs `python -m lcli -- --help`,
  `python -m flex_cli --help` and `python -m flex_cli --version` as subprocesses (`HOME` and the
  cwd in a temp dir, stdin closed, timeout) and asserts exit code 0 and the expected output.
- In the Makefile `test` target, add `--cov lcli`. Set `COVERAGE_PERCENTAGE` to the total coverage
  measured after this task, rounded down to an integer.

**Acceptance criteria**

- [ ] The import test passes now, and fails when a module raises on import. Verify by
      temporarily adding a module that raises.
- [ ] The smoke tests pass and finish in under 30 seconds.
- [ ] `make test` measures `lcli`, `flex_cli` and `flex_framework`, and fails when the total
      coverage drops below `COVERAGE_PERCENTAGE`.
- [ ] `make lint` passes.

## Validation

1. In a clean clone, `make install_all SYSTEM_PYTHON="$(uv python find 3.11)"`, `make lint`,
   `make test` and `make specs-check` all pass. Repeat with Python 3.12.
2. In a fresh virtualenv, with `HOME` set to a temp dir:
   - after `pip install .`, the commands `lcli -- --help`, `fcli -- --help` and
     `flex-cli --version` work;
   - after `pip install ".[ansible]"`, the Ansible wrapper builder is registered.
3. On macOS, the proxy-script tests pass with `/bin/bash` 3.2.
4. After merging (human steps):
   - the Build workflow is green on 3.11 and 3.12;
   - re-enable CodeQL in the repository's Actions settings (it was disabled for inactivity) and
     confirm it runs on v4.
5. The next project review marks R-01 to R-06, R-07 (proxy arguments), R-08, R-11 to R-13 and
   R-25 as resolved.

## Risks

- **Lock refreshes change transitive versions.** Use `--no-update` and review the `poetry.lock`
  diff in the pull request.
- **Behavior changes can affect users' scripts:** exit codes now propagate, proxy arguments are
  passed literally, and `--flush-cache` is gone. Document them in the README and release them as
  0.4.0.
- **Raising the Python floor drops 3.8–3.10 users.** ADR-0003 records the decision; announce it in
  the release notes.
- **Subprocess-based tests can be slow or flaky.** Use timeouts and an isolated `HOME`, and no
  network access.
- **Interactive mode is hard to test end to end.** T03 covers it with a unit test that uses a
  stub runner.
