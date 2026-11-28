# Baseline review: flex-cli (2026-11-28)

- **Scope:** the whole repository at commit `4a23dc8` (version 0.3.7): source, packaging, CI,
  docs.
- **Method:** code reading; imports, CLIs and tests run on Python 3.9.6 and 3.12.13; `make
  install_all`, `make test` and `make lint` run with the locked toolchain (Poetry 1.6.1, black
  24.2.0, flake8 5.0.4, mypy 1.8.0, bandit 1.7.7); an extra scan with ruff 0.17; wheels built
  through both `pip` and Poetry; GitHub repository state checked with `gh`.
- **Purpose:** the factual baseline for the [roadmap](../roadmap.md) and its plans. The finding
  ids (R-NN) are referenced from plans.

## Executive summary

flex-cli is a promising developer-productivity tool. It turns ad-hoc scripts into documented,
discoverable CLIs (YAML command DSL, Fire mode, an interactive mode with completion) and wraps
per-project shell environments, such as proxying commands into docker-compose containers. The
ideas are sound. Layered configuration, schema-validated configs, typed errors with exit codes
and dependency injection all show good architectural intent.

The implementation is not release-quality yet:

1. **The default install is broken.** `lcli` crashes unless the optional `ansible` extra is
   installed (R-01). Once it is installed, a mis-registered builder crashes Fire mode for
   common configs (R-25).
2. **Declared support is wrong.** The package claims Python 3.8+, but `flex-cli` needs 3.10+
   (R-02). The proxy scripts need bash 4+, so they fail on stock macOS (R-11). `pip install .`
   builds a different distribution from the one published to PyPI (R-04).
3. **Failures are reported as success.** Wrapped commands and unexpected errors exit with code 0
   (R-03).
4. **Unsafe shell handling.** User arguments are interpolated into `shell=True` commands with
   naive quoting (R-07, R-08), and the relevant bandit checks are globally disabled (R-10).
5. **Little safety net for change.** 7 tests (3 are placeholders), 12% coverage, a red lint
   gate, non-blocking CI lint and several stale or duplicate pipelines (R-20 to R-23).
6. **Two half-merged architectures.** The legacy `lcli` app and the newer
   `flex_cli`/`flex_framework` stack depend on each other in both directions, with dead and
   shadowed modules and global mutable state (R-13 to R-17). Two core dependencies are
   unmaintained (R-19).

The fastest path to a professional project: stabilize (fix R-01 to R-08, R-11 to R-13 and R-25, and make CI truthful),
build a test safety net, then consolidate the architecture. All of it runs through the
spec-driven agent workflow ([ADR-0002](../architecture/decisions/ADR-0002-spec-driven-agent-implemented-development.md)).

## Maturity scorecard

| Area | Today | Target |
| --- | --- | --- |
| Correctness of default install | Broken (R-01, R-04, R-25) | `pip install flex-cli` works for every entry point |
| Supported platforms and versions | Declared 3.8+, works on 3.10+; macOS bash proxies broken | Declared = tested: Python 3.11–3.14 on Linux and macOS |
| Tests | 7 tests, 12% coverage, no CLI tests | Unit, integration and CLI tests; at least 80% coverage on core |
| Static analysis | Lint red; CI lint non-blocking; old linters | One blocking gate (ruff, mypy, bandit) in CI and locally |
| Security | Shell injection risks; bandit rules skipped | Safe subprocess policy, no global skips, CodeQL on |
| Packaging and release | Two divergent builds; release ignores the tag | One PEP 621 build; tag-driven, trusted publishing |
| Architecture | Two coupled stacks, dead code, globals | One product, layered core, plugin boundary |
| Docs | README plus partial Sphinx with lorem ipsum | User guide, reference, architecture docs, ADRs |
| Process | Ad hoc | Spec-driven: approved plans, agent implementation, human review |

## What is implemented

| Component | Capabilities | State |
| --- | --- | --- |
| `lcli` (`src/lcli/`) | Fire mode exposing a hierarchy of YAML-configured commands. Interactive `cmd` shell with completion, figlet banner and shortcuts. Command types `cli`, `group`, `wrapper`, `lcli`, `function`, `bash-script`. Parameter wizards (prompt_toolkit dialogs). Config layering (package, `~/.config/.lcli`, `./.lcli`) with JSON-schema validation and a shelve cache. Git helper tools. | Works only with the `ansible` extra installed (R-01) |
| `flex-cli` (`src/flex_cli/`) | Handler router selected by `-handler`. Bash emulator: interactive bash with per-environment `.env` files (`env/<name>/`), project `bin/` on `PATH`, reload and switch via exit code 115, container and alias proxies generated from `FLEX_BASH_PROXY_META`. Shell proxy (docker-compose exec). Standalone executable. Debug handler. | Python 3.10+ only (R-02); proxies need bash 4+ (R-11) |
| `flex_framework` (`src/flex_framework/`) | pinject object graph configured from a `params` dict. `Config`/`Deployment` models with path access and deep merge. YAML reader with schema validation. `Input` (argparse). `HandlerRouter`. File loggers. `FileDiscovery` with permission checks. `CliResponse` with exit codes. | Partially used; contains dead code (R-13) |
| `flex_ansible` (`src/flex_ansible/`) | Exposes playbook plays (tagged with `vars.lcli`) as `lcli` commands | Hard dependency of `lcli` (R-01); hard-coded tags |
| Tooling | Makefile (Poetry), Dockerfile, GitHub Actions (build, CodeQL, publish, coverage comment), Jenkinsfiles, tox, Azure Pipelines, invoke tasks | Partly stale or duplicated (R-22, R-23) |

## Findings

Severity: **Critical**: the default user experience is broken. **High**: a security risk, a
broken major feature, or misleading release artifacts. **Medium**: a correctness or
maintainability risk. **Low**: hygiene.

### Correctness and packaging

| Id | Sev | Finding | Evidence |
| --- | --- | --- | --- |
| R-01 | Critical | `lcli` cannot start without the optional `ansible` extra. Every invocation prints "Module dependencies are not met: No module named 'ansible'" and suggests installing `requirements.txt`, which doesn't contain ansible. | `src/lcli/command/__init__.py:1` imports `src/flex_ansible/command/wrapper/ansible.py:3`; `ansible` is an extra in `pyproject.toml`. Reproduced on 3.12. |
| R-02 | High | Declared `python = "^3.8"`, but runtime-evaluated PEP 604 annotations and `glob(root_dir=)` need 3.10+. On 3.9, importing `flex_cli.__main__` raises `TypeError`. CI tests 3.8–3.10 but no test imports these modules, so CI stays green. | `pyproject.toml:27`; `src/flex_framework/console/otput.py:7`; `src/flex_framework/application/__init__.py:15`; `src/flex_cli/application/__init__.py:29`; `src/flex_framework/shell/bash.py:118`; `.github/workflows/python-package.yml:19` |
| R-03 | High | Failures exit with code 0. `CommandRunner` drops the return code of `implicit` commands, and `lcli.__main__.main` catches every exception and returns normally. In interactive mode, any exception during a configured command falls back to re-running it through the shell, so a command can run twice. | `src/lcli/command/subprocess.py:68-71`; `src/lcli/__main__.py:36-42`; `src/lcli/app_mode/interactive.py:332-339` |
| R-04 | High | Two divergent builds. `pyproject.toml` has no `[build-system]`, so `pip install .` (README, `./install`) builds via `setup.py` a distribution named **`lcli`**, tagged `py2.py3`, with only the `lcli` script and without `python-dotenv` or `setuptools`. The Poetry build published to PyPI is `flex-cli` with three scripts, but ships the stub package `types-PyYAML` as a runtime dependency. `setuptools` is a runtime dependency only because pyfiglet 0.8 imports `pkg_resources` without declaring it, and recent setuptools releases (84.2.1 checked) no longer ship `pkg_resources`, so `lcli -- --help` fails in such environments. | `setup.py:9,25-34,51-55`; `setup.cfg:5`; `pyproject.toml:26-40` (`types-PyYAML` line 33, `setuptools` line 38); pyfiglet `__init__.py:11`; wheels built and inspected |
| R-05 | Medium | The version has two sources. `flex_cli.__version__` is `0.1.35` while the package is `0.3.7`; `make build` only updates `src/lcli/__init__.py`. | `src/flex_cli/__init__.py:1`; `src/lcli/__init__.py:1`; `Makefile` (`build`) |
| R-06 | Medium | `flex-cli --version` and `--flush-cache` are parsed but never used. `--version` falls through to the default handler and starts an interactive bash session. | `src/flex_framework/console/input.py:60-67`; `src/flex_cli/application/flex_cli.py:37-46` |
| R-12 | Low | Latent bugs: `["SYS" "HOME" "CWD"]` (missing commas: one string); `Dict[str, str]()` raises `TypeError` when called; the builtin `exit()` is used instead of `sys.exit()`. | `src/flex_cli/etc/env.py:17`; `src/flex_framework/logger.py:36`; `src/flex_framework/console/otput.py:28`; `src/flex_framework/api/application.py:24`; `src/flex_framework/application/__init__.py:82` |
| R-25 | High | The Ansible builder is registered incorrectly. `register_builder(AnsibleWrapper)` registers the wrapper class instead of `AnsibleWrapper._Builder`. Fire mode relies on `BuilderException` to skip entries no builder handles, but the factory now raises `AttributeError` (`command_type`), so any config with such an entry (for example a `cli` command directly under a group) crashes Fire mode. `WrappersBuilder` is also registered twice. | `src/lcli/command/__init__.py:12-14`; `src/lcli/command/builders.py:70-86`; `src/lcli/app_mode/fire.py:158`; reproduced with a stub `ansible` package |

### Security and portability

| Id | Sev | Finding | Evidence |
| --- | --- | --- | --- |
| R-07 | High | Shell injection and quoting bugs. Proxy arguments are wrapped in `"..."` and run with `shell=True`, so arguments containing `"`, `$` or backticks are interpreted by the shell. The alias proxy runs `bash -c "${CMD} $*"`. `lcli` builds command strings from wizard answers. | `src/flex_framework/shell/proxy.py:37-41,54-60`; `src/flex_framework/shell/bash_alias_symlink:14`; `src/lcli/command/subprocess.py` |
| R-08 | High | `os.system("rm -rf " + path)` on an unquoted, cwd-derived path, and `ln -s` run through the shell. Paths containing spaces or metacharacters break, and the delete can hit the wrong target. | `src/flex_framework/shell/bash.py:176,200-221` |
| R-09 | Medium | The cwd and config directories are appended to `sys.path`, and handler or builder classes are resolved by name from configuration (`pydoc.locate`). Running in an untrusted directory can import attacker-controlled modules. This is intended for local plugins but is neither documented nor restricted. | `src/flex_framework/application/__init__.py:104`; `src/lcli/__main__.py:63`; `src/lcli/app.py:113-114`; `src/flex_framework/loader.py`; `src/lcli/command/builders.py:28` |
| R-10 | Medium | Bandit skips B602, B605, B603, B301, B403 and B404 globally, so the scan reports 0 issues by construction. The exclude path `src/test` doesn't exist (it should be `src/tests`). The config cache uses `shelve` (pickle). | `pyproject.toml` `[tool.bandit]`; `src/lcli/cache.py:39,60` |
| R-11 | High | The proxy scripts use bash 4+ syntax (`${VAR^^}`). macOS ships bash 3.2, where the scripts fail with "bad substitution", although the README claims macOS support. | `src/flex_framework/shell/bash_proxy_symlink:19-22`; `src/flex_framework/shell/bash_alias_symlink:11`; reproduced with bash 3.2.57 |

### Architecture and maintainability

| Id | Sev | Finding | Evidence |
| --- | --- | --- | --- |
| R-13 | Medium | Dead and shadowed code. `flex_framework/application.py` (290 lines) is shadowed by the `application/` package. Empty `command/wrapper.py` modules are shadowed by packages of the same name. `lcli/command/envirnement.py` is empty. `Config` is duplicated verbatim. Placeholder interfaces (`do_something`) remain. | `src/flex_framework/application.py`; `src/flex_cli/command/wrapper.py`; `src/flex_ansible/command/wrapper.py`; `src/flex_framework/config/__init__.py:31-122` and `config/model.py:10-101`; `src/flex_framework/api/service.py` |
| R-14 | Medium | The two stacks are coupled in both directions: the framework imports `lcli`, `lcli` imports the framework, and the optional integration is imported by the core. | `src/flex_framework/api/command.py:3`; `src/lcli/app_mode/interactive.py:6`; `src/flex_ansible/command/wrapper/ansible.py:7-10` |
| R-15 | Medium | Global mutable state. `Input` is a process-wide singleton that rewrites `sys.argv`. `App` has mutable class-level defaults shared across instances. The object graph is stored on module classes. All of this makes isolated testing hard. | `src/flex_framework/console/input.py:14-18,72`; `src/lcli/app.py:40,51`; `src/flex_framework/object_manager.py:15,27`; `src/flex_framework/api/factory.py:13` |
| R-16 | Medium | Side effects at import time and graph-construction time. The proxy cache directory is computed from `os.getcwd()` when the class is defined. Loggers create directories and open files in `~/.flex-cli/log` while the DI graph is built. | `src/flex_framework/shell/bash.py:46-48`; `src/flex_framework/logger.py:90-104` |
| R-17 | Medium | The filesystem layout is inconsistent and not XDG-compliant: `~/.config/.lcli/{cache,log}`, `~/.flex-cli/log`, `~/.config/flex-cli`, `~/.cache/flex-cli`, `./.flex-cli/`. The docs describe yet other paths, and the declared `configuration.locations` is unused. | `src/lcli/app.py:67,95`; `src/flex_framework/logger.py:71`; `src/flex_framework/application/__init__.py:85-98`; `docs/source/architecture/configuration.rst` |
| R-18 | Low | Misspelled module names (`otput`, `conroller`, `exctptions`, `envirnement`) leak into imports. | `src/flex_framework/console/otput.py`; `src/flex_framework/api/conroller.py`; `src/lcli/input/exctptions.py` |
| R-19 | Medium | Unmaintained or outdated dependencies. pinject 0.14.1 was last released 2019-05-25 and blessings 1.7 on 2018-06-21. fire is pinned below 0.6 (latest 0.7.1). pyfiglet is pinned below 0.9 (latest 1.0.4), and 0.8 depends on `pkg_resources` (see R-04). | `pyproject.toml:29-40`; PyPI |

### Quality gates, CI and project hygiene

| Id | Sev | Finding | Evidence |
| --- | --- | --- | --- |
| R-20 | High | Minimal test safety net. 7 tests: 3 are copied `str` examples, 1 asserts that `__version__` exists, 3 test `dict_merge`. Coverage is 12% for `flex_cli` and `flex_framework`, and `lcli` isn't measured. There are no CLI, integration or shell tests. | `src/tests/unit/test_x.py`; `src/tests/unit/test_lcli.py`; `make test` output |
| R-21 | Medium | Lint gate. `make lint` fails (black, `src/flex_framework/shell/bash.py`). `make format` calls `venv/bin/isort`, which doesn't exist. CI flake8 runs with `--exit-zero`. The locked flake8 5.0.4 and pycodestyle 2.9 mis-parse Python 3.12 f-strings. | `Makefile` (`format`, `lint`); `.github/workflows/python-package.yml:37-38` |
| R-22 | Medium | Toolchain sprawl and drift: Poetry 1.6.1 locally, 1.6 in CI and 1.2 in the publish job; `setup.py` and six exported requirements files (`requirements/dev.txt` is empty); stale `tasks.py`; `tox.ini` (py27–py35, `src/lproject`); `azure-pipelines.yml` (py2.7–3.7, `master`); a conda workflow without `environment.yml`; a duplicate `python-app.yml`; an ignored pytest config in `setup.cfg` (`--cov=codebase.code`); `MANIFEST.in` pointing at missing files. The `[virtualenvs]` table in `pyproject.toml` is ignored, so `make install` creates two environments. The Dockerfile uses an EOL base image and `COPY ... ~/.config/...`, which doesn't expand `~`. | repository root files; `.github/workflows/`; `Dockerfile` |
| R-23 | High | The CI and release pipeline isn't trustworthy. Actions are pinned at v2/v3; CodeQL uses the deprecated v2 action and is disabled for inactivity. The publish job passes `FullSemVer`, which the Makefile ignores, so the release tag doesn't set the published version. Publishing uses a long-lived PyPI token. The coverage-comment workflow doesn't match the Build workflow. Dependabot covers pip only, and 6 of its PRs are stale. `main` has no branch protection. | `.github/workflows/*.yml`; `.github/dependabot.yml`; GitHub API |
| R-24 | Low | Metadata and docs drift. `pyproject.toml` links to `a42ss/lcli`, the README contribution link points to `georgebabarus/lcli`, and the README lists dependencies that aren't used (tk, appJar). The Sphinx docs contain lorem-ipsum theme demo pages (`customization/demo.rst`, `junk.rst`). `TODO.md` is stale. There is no SECURITY.md, root CONTRIBUTING.md or CHANGELOG. | `pyproject.toml:14-15`; `README.md`; `docs/source/` |

## Quality gate baseline

| Gate | Command | Result on 2026-11-28 |
| --- | --- | --- |
| Tests | `make test` | 7 passed; coverage 12% (`flex_cli`, `flex_framework`) |
| Format | `make lint` (black) | Fails: 1 file |
| Lint | flake8 5.0.4, Makefile config | 0 issues (latest flake8: 9 E721) |
| Types | mypy 1.8.0 | Passes |
| Security | bandit 1.7.7 | 0 issues, with relevant rules skipped (R-10) |
| Broad scan | ruff 0.17 (E, F, W, B, UP, S, SIM, PL, RUF, PTH) | 309 findings, mostly modernization; 7 `S602` shell=True, 2 `S301` pickle |
| Python 3.9 | import smoke | `flex_cli` and `flex_framework` fail (R-02) |
| Default install | `python -m lcli` | Fails (R-01) |

## Strengths to keep

- A clear product idea: one documented, discoverable entry point over a team's daily scripts.
- A declarative command DSL with JSON-schema validation and layered configuration.
- Typed exceptions with error and exit codes. Explicit configuration and DI wiring in the
  newer stack.
- An existing docs site, CodeQL, Dependabot and Docker build as a starting point.

## Recommendations

Implemented as the phased [roadmap](../roadmap.md):

1. **Stabilize** (PLAN-0001): fix R-01 to R-08, R-11 to R-13 and R-25, make the lint gate green and
   CI truthful for the declared Python versions.
2. **Modernize the toolchain and CI** (PLAN-0002, [ADR-0004](../architecture/decisions/ADR-0004-packaging-and-toolchain.md)):
   one PEP 621 build, uv, ruff, blocking gates, trusted publishing (R-21 to R-23).
3. **Build a test safety net** (PLAN-0003): characterization and CLI tests before refactoring
   (R-20).
4. **Consolidate the architecture** ([ADR-0005](../architecture/decisions/ADR-0005-single-product-layered-architecture.md),
   [ADR-0006](../architecture/decisions/ADR-0006-safe-process-execution.md)): one product, a
   layered core, a plugin boundary, explicit composition, no globals, an XDG layout, safe process
   execution (R-09, R-14 to R-19).
5. **Product, docs and governance**: user docs, cross-platform support, release engineering and
   community files (R-24).
