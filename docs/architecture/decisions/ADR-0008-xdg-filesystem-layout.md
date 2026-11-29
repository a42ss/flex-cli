---
id: ADR-0008
title: XDG-compliant filesystem layout
status: accepted
owner: georgebabarus
created: 2026-11-28
updated: 2026-11-29
supersedes: []
approval:
  by: georgebabarus
  date: 2026-11-29
  digest: "sha256:13b189d03a53d28d99f165db3a83cb645de8641ec325e1541ae02a1f59820f89"
---

# ADR-0008: XDG-compliant filesystem layout

## Context

flex-cli writes to at least five locations (R-17):

- `~/.config/.lcli/cache` (a cache inside a config directory)
- `~/.config/.lcli/log`
- `~/.flex-cli/log`
- `~/.config/flex-cli` and `~/.cache/flex-cli`
- `./.flex-cli/` and `./.lcli/`

The Sphinx documentation describes yet other paths, and the declared configuration `locations`
setting is unused. Users can't predict where configuration lives or what is safe to delete.

## Decision

1. **User-level directories follow the XDG Base Directory specification on Linux and macOS.**
   The `XDG_*` variables are honored and default as follows. Windows uses `platformdirs`
   defaults.

   | Purpose | Location | Default |
   | --- | --- | --- |
   | Configuration | `$XDG_CONFIG_HOME/flex-cli/` | `~/.config/flex-cli/` |
   | Cache | `$XDG_CACHE_HOME/flex-cli/` | `~/.cache/flex-cli/` |
   | State and logs | `$XDG_STATE_HOME/flex-cli/` (logs in `log/`) | `~/.local/state/flex-cli/` |
   | System configuration | `/etc/flex-cli/` and the entries in `$XDG_CONFIG_DIRS` | |

2. **Project level.** `<project>/.flex-cli/config/` holds project configuration (committed), and
   `<project>/.flex-cli/cache/` holds project cache (git-ignored). The project root is the
   nearest directory, walking up from the cwd, that contains `.flex-cli/`.
3. **Precedence**, from lowest to highest: built-in defaults, system, user, project, environment
   variables (`FLEX_CLI_*`), command-line flags.
4. **Legacy locations** (`~/.config/.lcli`, `~/.flex-cli`, `./.lcli`) are still read, with a
   deprecation warning, for two minor releases. `flex-cli doctor --migrate` moves their content
   to the new locations.
5. **Nothing is created on disk before it is needed.** Deleting the cache directory is always
   safe.

## Consequences

- Locations are predictable and documented, cleanup is easy, and dotfile managers work as users
  expect.
- Migration code and documentation are needed, and existing users see deprecation warnings for
  a while.
- Compliance: a single paths module in `flex_cli.core` is the only place that computes these
  locations, and tests cover it with `XDG_*` and `HOME` overrides.

## Alternatives considered

- **Native macOS locations** (`~/Library/Application Support/...`, the `platformdirs` default).
  Correct for GUI apps, but surprising for a developer CLI. Most comparable tools, such as git and
  gh, use `~/.config` on macOS.
- **Keep the current locations.** Inconsistent, undocumented, and mixes cache with
  configuration.
