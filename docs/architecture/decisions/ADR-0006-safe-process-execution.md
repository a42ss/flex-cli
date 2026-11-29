---
id: ADR-0006
title: Safe process execution
status: accepted
owner: georgebabarus
created: 2026-11-28
updated: 2026-11-29
supersedes: []
approval:
  by: georgebabarus
  date: 2026-11-29
  digest: "sha256:c467ba9b2fa18da1fdd8a08a8bd5d27724166f72254e5707e0d5a471debb3a27"
---

# ADR-0006: Safe process execution

## Context

flex-cli runs other programs as its core job, but does it unsafely and inconsistently:

- user arguments are wrapped in `"..."` and run with `shell=True` (R-07);
- `os.system("rm -rf " + path)` and `ln -s` run through the shell (R-08);
- child exit codes are dropped (R-03);
- the cwd and config directories are added to `sys.path`, so classes named in configuration can
  be imported from untrusted directories (R-09).

Meanwhile the bandit rules that would flag these patterns are globally disabled (R-10).

## Decision

1. **One execution module.** All subprocess execution goes through a single module (target
   `flex_cli.core.process`). It offers argument-vector execution (`shell=False`) with explicit
   `cwd`, `env`, output capture and a result that carries the return code.
2. **Shell only for user-authored shell code.** A shell runs only when the user's configuration
   deliberately contains shell code (for example `bash-script` commands or shell-style command
   strings). The snippet runs as `[shell, "-c", snippet, name, *arguments]`:
   - runtime arguments are passed as positional parameters (`"$@"`), never spliced into the
     snippet;
   - any value that must be interpolated is quoted with `shlex.quote`.
3. **No shell for filesystem work.** No `os.system`, and no shelling out to `rm`, `ln`, `mkdir`
   or similar. Use `pathlib`, `shutil` and `os`.
4. **Exit codes propagate.** A failing child makes the CLI exit with the child's code (or 1 if
   unknown). An interrupted run exits with 130. Unexpected errors exit 1 with a message on stderr.
5. **Explicit code loading.** Classes referenced from configuration resolve only from installed
   packages and plugin entry points ([ADR-0005](ADR-0005-single-product-layered-architecture.md)).
   The cwd and config directories are not added to `sys.path` implicitly. Project-local Python
   extensions need an explicit, documented opt-in in the project configuration, and the loaded
   paths are shown in verbose output.
6. **Scanning stays on.** Bandit rules B602, B603, B604, B605 and B607 are enabled. Justified
   exceptions use inline `# nosec <rule>` comments with a reason, never global skips.

## Consequences

- Arguments can't inject shell code, behavior is predictable, and scripts can rely on exit codes.
- Behavior changes, documented in the release notes: `$VAR` and backticks in arguments are passed
  literally, and project-local Python code needs an opt-in.
- Compliance: ruff `S` rules and bandit in CI, plus tests for quoting and exit-code propagation.

## Alternatives considered

- **Keep `shell=True` with ad hoc quoting** (the status quo). Unsafe and inconsistent.
- **Third-party process libraries** (`sh`, `plumbum`). Extra dependencies for something the
  standard library does well.
- **Forbid shell code entirely.** Breaks the product's purpose of wrapping existing scripts and
  shell one-liners.
