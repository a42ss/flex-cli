---
id: PLAN-0010
title: Move the shell environment into flex_cli.shell
status: approved
owner: georgebabarus
created: 2026-11-29
updated: 2026-11-29
adrs: [ADR-0005, ADR-0006, ADR-0007, ADR-0008, ADR-0009, ADR-0012]
depends_on: [PLAN-0008]
approval:
  by: georgebabarus
  date: 2026-11-29
  digest: "sha256:a3736eecd1c582720662800bf02a63e58990afd4b53bfd922b5f70f58bea816c"
---

# PLAN-0010: Move the shell environment into flex_cli.shell

## Context

`flex-cli` starts a per-project bash session with environment files, project `bin/`
directories, container and alias proxies, and a reload loop (F-40 to F-49 in
[ADR-0009](../architecture/decisions/ADR-0009-functional-baseline-for-the-architecture-consolidation.md)).
The code is in `src/flex_framework/shell/` (`bash.py`, `proxy.py`, the scripts
`bash_proxy_symlink` and `bash_alias_symlink`, and `.bashrc`), reached through the pinject
handlers in `src/flex_cli/handler/` and the `-handler` option of the `Input` singleton.

Problems to fix on the way, each listed as a deliberate change in ADR-0009:

- the session starts through `shell=True` with `--init-file <(echo ...)`, and the proxy handler
  runs the target with `shell=True` (ADR-0006);
- the proxy cache directory is computed from the cwd at import time (R-16);
- a failing proxied command exits 0 and hides its stderr (R-34, C-19);
- exit codes are dropped by the session, by an interrupted proxy and by the standalone
  executable (R-35, C-14);
- extra arguments run only their first word (R-39, C-18);
- the reload hooks call commands that the package doesn't ship (R-36, C-20).

## Goals

- `flex-cli shell` and `flex-cli proxy` are built-in commands implemented in `flex_cli.shell`,
  without `shell=True`.
- The `flex-cli` console script runs `flex_cli.ui.cli:main`, and the legacy forms `-handler`,
  `-cwd`, `-cex` and `flex-cli <words>` keep working with a deprecation warning.
- The contract tests for F-35, F-36 and F-40 to F-49 pass against the new `flex-cli`, including
  the targets of C-14, C-18, C-19 and C-20.
- The proxy scripts still run on bash 3.2.

## Non-goals

- zsh or fish sessions, and Windows (Phase 5 decides platform support).
- Changing the environment-file conventions (`.env`, `env/<name>/`) or making the session use
  the project root instead of the cwd: the session keeps using the cwd, as F-40 to F-45
  describe.
- The Python API shims for `bin/stack`-style scripts (PLAN-0011).

## Approach

```text
src/flex_cli/shell/
  environment.py   detection, environment files, PATH entries, the session environment
  proxies.py       proxy links and snapshots
  proxy.py         run_proxy(): the target of the proxy scripts
  session.py       run_session(): the bash session and the reload loop
  scripts/flex_proxy, scripts/flex_alias, scripts/flex.bashrc
src/flex_cli/ui/builtins/shell.py, proxy.py
```

`flex_cli.shell` imports only `flex_cli.core`. Every process starts through
`flex_cli.core.process` with an argument vector. The new scripts are new files: the legacy
session keeps using the scripts in `src/flex_framework/shell/` until T05 switches the console
script, so users never run a mix of old and new code.

PLAN-0009 and this plan can run in parallel. Both touch `.bashrc` and the contract suite's `cli`
fixture, so merge `main` into the plan branch before each task, as AGENTS.md requires.

## Tasks

### PLAN-0010-T01: Move environment loading into flex_cli.shell

```yaml
status: todo
depends_on: []
agent: implementer
```

`src/flex_cli/shell/environment.py`, with no state computed at import time:

- `read_env_file(path, base_env) -> dict[str, str]`: source the file with bash in a clean
  environment (`env -i bash --noprofile --norc -c 'set -o allexport; source "$1"; set +o
  allexport; printenv' bash <file>`) and return the variables that differ from bash's own
  environment, as `BashEmulatorFlexAware.read_environment_variables` does.
- `detect(cwd, environ) -> Detection(enabled, env_name, variables)`: F-40 and the environment
  name of F-41 (`FLEX_SHELL_ENV_NAME`, default `local`).
- `env_files(cwd, name)` and `local_path_entries(cwd)` (F-41, F-42).
- `build_session_environment(cwd, environ) -> dict[str, str]` (F-41, F-42).
- Port the environment tests of `src/tests/unit/test_shell_emulator.py` to
  `src/tests/unit/shell/test_environment.py`.

**Acceptance criteria**

- [ ] `uv run pytest src/tests/unit/shell/test_environment.py -q` passes.
- [ ] The import side-effect check of PLAN-0005 covers `flex_cli.shell.environment` and passes.

### PLAN-0010-T02: Generate the proxies and fix the proxy scripts

```yaml
status: todo
depends_on: [PLAN-0010-T01]
agent: implementer
```

- `src/flex_cli/shell/proxies.py`:
  - `generate_proxies(cache_bin, environ) -> ProxyResult(variables, reload_requested)`: the
    links and variables of F-43 and F-44, with `os.symlink` to the packaged scripts; an invalid
    `FLEX_BASH_PROXY_META` requests a reload, as today (F-47);
  - `write_snapshots(cache_bin, session_env, original_env)`: `.env`, `PATH-flex.env` and
    `PATH-original.env` in the format python-dotenv's `set_key` writes today (F-45).
- `src/flex_cli/shell/scripts/flex_proxy` and `flex_alias`, from the legacy scripts, with these
  changes:
  - the container proxy calls `flex-cli proxy --cwd "$FLEX_CWD" --executable
    "$FLEX_DOCKER_COMPOSE_EXE" -- exec --workdir "$FLEX_WORK_DIR" <container> <executable>
    "$@"` (C-18);
  - stderr is shown while the command runs and also captured for the retry check, without a
    race (for example `{ command 2>&1 1>&3 | tee "$log" >&2; } 3>&1` with `pipefail`);
  - the script exits with the command's status, and retries without `--workdir` only when that
    status isn't 0 and the captured stderr contains `no such file or directory` (C-19);
  - bash 3.2 syntax only.
- Tests in `src/tests/unit/shell/test_proxies.py`, and script tests with a fake `flex-cli`
  parametrized over `/bin/bash` and the `bash` on `PATH`, like `src/tests/unit/test_shell_scripts.py`.

**Acceptance criteria**

- [ ] `uv run pytest src/tests/unit/shell/test_proxies.py -q` passes, including: a fake command
      that exits 3 and writes to stderr makes the proxy exit 3 and show the message; the retry
      happens only for the missing-directory message; arguments with spaces, quotes and `$`
      arrive literally.
- [ ] The tests pass with bash 3.2 on macOS.

### PLAN-0010-T03: Implement flex-cli proxy

```yaml
status: todo
depends_on: [PLAN-0010-T01]
agent: implementer
```

- `src/flex_cli/shell/proxy.py`: `run_proxy(executable, args, *, cwd, environ) -> int`. Remove the
  entries of `FLEX_SHELL_PROXY_LOCAL_PATH` from `PATH` (F-49), then run `[executable, *args]` in
  `cwd` through `flex_cli.core.process`, without a shell, so arguments arrive literally (F-43).
  Ctrl-C exits 130 (C-14).
- `src/flex_cli/ui/builtins/proxy.py`: `flex-cli proxy [--cwd DIR] --executable EXE [-- ARGS...]`,
  hidden from the help listing and described in the user documentation.

**Acceptance criteria**

- [ ] `uv run pytest src/tests/unit/shell/test_proxy.py -q` passes, including the `PATH`
      cleanup, the exit status of the target and the interrupted case (130).

### PLAN-0010-T04: Implement flex-cli shell with the reload loop

```yaml
status: todo
depends_on: [PLAN-0010-T02, PLAN-0010-T03]
agent: implementer
```

- `src/flex_cli/shell/session.py`: `run_session(cwd, environ, command=None) -> int`, where
  `command` is a list of words.
  - Without flex-cli enabled (F-40): run `["bash", "-i"]`, or `["bash", "-i", "-c",
    shlex.join(command)]` when a command is given, and return its status (C-14).
  - Otherwise loop: clean `<cwd>/.flex-cli/cache/bin`, build the environment (T01), generate the
    proxies and snapshots (T02), write `<cwd>/.flex-cli/cache/bin/init.bash` (source
    `~/.bashrc` when it exists, export `PATH`, source the packaged `flex.bashrc`) and run
    `["bash", "--init-file", <init.bash>, "-i", "-O", "expand_aliases"]`, followed by
    `["-c", shlex.join(command)]` when a command is given (C-18). Exit status 115 prints the
    reload message and loops; any other status is returned (C-14).
- `src/flex_cli/shell/scripts/flex.bashrc`, from the legacy `.bashrc`, with the hooks of C-20:
  `flex-cli cache clear` instead of `lcli helper cache_clear`; completion written with
  `flex-cli completion bash`; `lcli string ...` run only when `./env/bash_proxy_meta.json`
  exists and `lcli string --help` succeeds; the `lcli lproject` completion only when
  `lcli lproject --help` succeeds.
- `src/flex_cli/ui/builtins/shell.py`: `flex-cli shell [-- COMMAND...]`.

**Acceptance criteria**

- [ ] `uv run pytest src/tests/unit/shell/test_session.py -q` passes, with `bash` replaced by a
      recording fake for the loop, the 115 reload and the returned status.
- [ ] `git grep -n "shell=True\|<(" -- src/flex_cli/shell` prints nothing.

### PLAN-0010-T05: Switch flex-cli to the new interface

```yaml
status: todo
depends_on: [PLAN-0010-T04]
agent: implementer
```

- Point the `flex-cli` console script in `pyproject.toml` to `flex_cli.ui.cli:main`, and make
  `src/flex_cli/__main__.py` call it.
- Extend `src/flex_cli/ui/legacy_argv.py` with the `flex-cli` forms of ADR-0012 rule 4:
  `-handler flex/bash/emulator` becomes `shell`; `-handler flex/bash/proxy -cwd X -cex Y ARGS`
  becomes `proxy --cwd X --executable Y -- ARGS`; `-handler flex/bash/standalone` exits 2 with
  a hint to the D-02 migration notes; `flex-cli <words>` whose first word is neither an option
  nor a command becomes `shell -- <words>`. All of them print a deprecation warning.
- In the contract suite, `flex-cli` now runs the new interface for every test; remove the
  `legacy` implementation of the `cli` fixture. The C-14, C-18, C-19 and C-20 tests no longer
  expect a failure, and the F-39 test for `flex-cli` expects the log in
  `$XDG_STATE_HOME/flex-cli/log/` (C-01).
- Add C-14, C-18, C-19 and C-20 to `docs/user/migrating-from-0.3.md`.

**Acceptance criteria**

- [ ] `uv run pytest src/tests/contract -q` passes, and no contract test for C-14, C-18, C-19
      or C-20 is still marked as an expected failure.
- [ ] `flex-cli -handler flex/bash/proxy -cwd /tmp -cex /bin/echo a "b c"` prints `a b c`, exits
      0 and prints one deprecation warning on stderr.
- [ ] `make test`, `make lint` and `make specs-check` pass, and `make docker-test` passes when
      Docker is available.

## Validation

1. `make test` and `make lint` pass, and no contract test for the shell's deliberate changes is
   still marked as an expected failure.
2. Manual check in a project with `FLEX_BASH_PROXY` and a docker-compose stack: `flex-cli`
   starts the session, a container proxy runs a failing command and returns its exit status
   with its error output, `flex_reload` restarts the session, and `exit 3` ends `flex-cli` with
   status 3.
3. `flex-cli shell -- composer install --no-dev` runs `composer` with both arguments inside the
   project environment.

## Risks

- **bash differences across versions.** The scripts keep bash 3.2 syntax, and the tests run on
  `/bin/bash` and on the `bash` found on `PATH`.
- **Users' sessions break if a proxy script and the program disagree.** The scripts are
  generated from the installed package on every session start, so they always match the
  program.
- **Merging with PLAN-0009.** See the Approach: merge `main` before each task.
