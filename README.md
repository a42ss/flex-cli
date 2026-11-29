# Introduction

[![PyPI version](https://img.shields.io/pypi/v/flex-cli.svg)](https://pypi.org/project/flex-cli)
[![Build Status](https://github.com/a42ss/flex-cli/actions/workflows/ci.yml/badge.svg)](https://github.com/a42ss/flex-cli/actions/workflows/ci.yml)
[![CodeQL](https://github.com/a42ss/flex-cli/actions/workflows/codeql-analysis.yml/badge.svg?branch=main)](https://github.com/a42ss/flex-cli/actions/workflows/codeql-analysis.yml)
[![CII Best Practices](https://bestpractices.coreinfrastructure.org/projects/6480/badge)](https://bestpractices.coreinfrastructure.org/projects/6480)
[![Docs badge](https://img.shields.io/badge/docs-latest-brightgreen.svg)](https://flex-cli.readthedocs.io/en/latest)
[![Chat badge](https://img.shields.io/badge/chat-IRC-brightgreen.svg)](https://github.com/a42ss/flex-cli/discussions)
[![License](https://img.shields.io/badge/license-MIT-brightgreen.svg)](https://flex-cli.readthedocs.io/en/latest)



Local development productivity tools meant to smooth and ease developers day to day work.
It is meant to be cross-platform but for now is tested using MacOs and Ubuntu

## This are few examples

* unified command line interfaces for multiple cli tools
* interactive command line mode

  - this act as an interactive wrapper on top of existing cli tools
  - also allow extending the existing cli tools with auto-completion, input enhanced wizard or description
  - allow switching between command namespaces in the same terminal

* Implement custom CLI tools using Python, fully integrate with all LCLI tool features:
  - just write some code class or function and configure them to be wired in application

* use Fire to auto document Python objects, so all you should do is to focus on business logic

# Features

## Fire mode

In fire mode the application allow user to configure a hierarchy of objects that fit its needs for various project.
The user can navigate and execute the hierarchy using Fire library by Google.
"Python Fire is a library for automatically generating command line interfaces (CLIs) from absolutely any Python object."
https://github.com/google/python-fire

## Interactive mode

Most often during the development process developers are using various tools for various projects.
The interactive mode purpose is to improve productivity by offering auto-completion details on the spot.
This is implemented on top of python cmd package: https://docs.python.org/3/library/cmd.html

# Getting Started

Python 3.11 or newer is required.

## Installation process

Install the base package from the repository root:

```bash
python3 -m pip install .
```

To include the optional Ansible integration:

```bash
python3 -m pip install ".[ansible]"
```

## Software dependencies

This is a Python package available as MIT License and is depending on following packages:

* fire https://github.com/google/python-fire/releases
* pinject https://github.com/google/pinject/releases
* PyYAML
* prompt_toolkit
* pyfiglet
* blessings
* jsonschema

## Latest releases

- V-0.2.2 - First released version.

## API references

# Build and Test

## Development setup

Install [uv](https://docs.astral.sh/uv/getting-started/installation/) if needed, then synchronize
the development environment from the repository root:

```bash
make setup
```

## Build

```bash
make build
```

## Python checks

`make check` runs the Python-only gates: tests, lint/type/security checks, and spec validation.
It does not require Docker or Jenkins. Run the test and lint gates separately with:

```bash
make test
make lint
```

## Optional Docker and Jenkins checks

Docker checks require Docker Engine and Buildx. They are separate from `make check`:

```bash
make docker-build
make docker-test IMAGE=flex-cli:local
```

For versioned Docker-loadable archives for both supported Linux architectures, run
`make docker-package` and see the [container packaging guide](docs/development/containers.md).
The image runs as a non-root user and does not include your workspace or configuration. Mount only
the workspace or configuration you need; the Docker socket is not mounted:

The default command displays help and exits without prompting:

```bash
docker run --rm --network none flex-cli:local
```

```bash
docker run --rm --network none \
  --mount "type=bind,src=$PWD,dst=/workspace" \
  flex-cli:local flex-cli --help
```

`make jenkins-check` runs mocked Jenkins pipeline contracts in a pinned test container. It
requires Docker, but does not require a Jenkins controller; see the
[optional Jenkins guide](docs/development/jenkins.md).

## Release channels

GitHub Actions publishes every valid release to TestPyPI first. Prereleases remain on TestPyPI;
final releases are promoted to PyPI only after the TestPyPI installation and smoke tests pass.
See the [release guide](docs/development/releasing.md) for validation, Trusted Publishing setup,
and recovery steps.

# Use cases

[<img src="https://img.youtube.com/vi/L9orYXE1nlU/hqdefault.jpg" width="50%">](https://youtu.be/L9orYXE1nlU)

# Usage

When `lcli` runs a configured command, its exit status is propagated. In interactive mode, a
failed command reports its exit code and the prompt remains available.

Shell proxy arguments are passed literally; `$VAR` and backticks are not expanded.

## Configuration

# Author

[George Babarus](https://github.com/georgebabarus)

# Contribute

Feel free to contribute to this project and make developer life essayer:
- by submitting new ideas as a github issue [here](https://github.com/a42ss/flex-cli/issues/new)
- by making pull request with specific bug fixes
- for new features or architectural change please contact [George Babarus](https://github.com/georgebabarus) to avoid double work on any way.

## Development process

This project is developed by AI agents from human-approved plans and architecture decisions:

- Set up development dependencies with `make setup`.
- Install the Git hooks with `uvx pre-commit install`; run them manually with
  `uvx pre-commit run --all-files`.
- [docs/development/ai-workflow.md](docs/development/ai-workflow.md): how specs are written,
  approved and implemented.
- [AGENTS.md](AGENTS.md): instructions for AI coding agents.
- [docs/roadmap.md](docs/roadmap.md): where the project is heading, with the
  [baseline review](docs/reviews/2026-11-28-baseline-review.md) behind it.
- [docs/architecture/overview.md](docs/architecture/overview.md): the architecture and its
  decision records.

# Useful links

* https://mypy.readthedocs.io/en/latest/generics.html#generics
* https://code-maven.com/interactive-shell-with-cmd-in-python
* https://www.journaldev.com/16140/python-system-command-os-subprocess-call
* https://stackoverflow.com/questions/3262569/validating-a-yaml-document-in-python
* https://github.com/oclif/oclif#-cli-types
* https://medium.com/the-z/getting-started-with-oclif-by-creating-a-todo-cli-app-b3a2649adbcf
* https://opensource.com/article/17/5/4-practical-python-libraries
