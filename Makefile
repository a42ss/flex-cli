COVERAGE_PERCENTAGE := 80
VERSION = $(shell uv run python -c "from importlib.metadata import version; print(version('flex-cli'))")
IMAGE ?= flex-cli:local
JENKINS_TEST_IMAGE := gradle:8.14.3-jdk21@sha256:21bd311ed01360c189b8870c6b6e988199ff10f72d445d02fb39d3cff9da91d7

.DEFAULT_GOAL := help

.PHONY: help setup test lint format typecheck security check build docs clean docker-build docker-test docker-package release-check jenkins-check
help:
	@echo "Available targets:"
	@echo "  help         list available targets"
	@echo "  setup        sync all uv dependency groups"
	@echo "  test         run pytest with coverage reports and the $(COVERAGE_PERCENTAGE)% floor"
	@echo "  lint         run Ruff, import-linter, mypy and Bandit"
	@echo "  format       apply Ruff import sorting and formatting"
	@echo "  typecheck    run mypy"
	@echo "  security     run Bandit"
	@echo "  check        run tests, lint and spec validation"
	@echo "  build        build the wheel and source distribution"
	@echo "  docs         build the documentation site"
	@echo "  docker-build build the local Docker image (flex-cli:local)"
	@echo "  docker-test  run offline smoke tests for IMAGE=$(IMAGE)"
	@echo "  docker-package build and verify portable images for both architectures"
	@echo "  release-check validate a v-prefixed tag against the project version"
	@echo "  jenkins-check run Jenkinsfile contract tests in the pinned Gradle/JDK container"
	@echo "  clean        remove generated environments and build/test output"
	@echo "  specs-check  validate plans and ADRs"
	@echo "  specs-list   list plans and ADRs with status and progress"
	@echo "  specs-next   show the next ready task [PLAN=PLAN-NNNN]"
	@echo "  specs-show   show a task brief, plan or ADR: ID=<id>"
	@echo "  specs-task   change a task status: ID=<task> STATUS=<status> [REASON=\"...\"]"
	@echo "  specs-new    scaffold a draft: KIND=<plan|adr> TITLE=\"...\""
	@echo "  specs-approve HUMANS ONLY: ID=<id> BY=<github-handle>"

setup:
	uv sync --all-groups

test: setup
	uv run pytest --cov-report html --cov-report xml --cov-report term-missing --cov-fail-under $(COVERAGE_PERCENTAGE) --cov=src/flex_cli --cov=src/flex_framework --cov=src/lcli

lint: setup
	uv run ruff check src tools
	uv run ruff format --check src tools
	uv run lint-imports
	uv run mypy
	uv run bandit -r src tools -c pyproject.toml

format: setup
	uv run ruff check --select I --fix src tools
	uv run ruff format src tools

typecheck: setup
	uv run mypy

security: setup
	uv run bandit -r src tools -c pyproject.toml

check: test lint specs-check

build: setup
	@echo "Building flex-cli $(VERSION)"
	uv build

docs: setup
	uv run sphinx-build -b html docs/source docs/build

docker-build:
	docker build -t flex-cli:local .

docker-test:
	docker run --rm --network none --entrypoint /bin/sh "$(IMAGE)" -ec 'test "$$(id -u)" -ne 0 && test -w "$$HOME" && test -w /workspace && flex-cli --version && lcli -- --help && fcli -- --help && ansible-playbook --version'

jenkins-check:
	docker run --rm \
		--volume "$(CURDIR)/.jenkins:/workspace:ro" \
		--workdir /workspace/tests \
		"$(JENKINS_TEST_IMAGE)" \
		gradle --no-daemon --project-cache-dir /tmp/gradle-project-cache test

docker-package: setup
	@set -eu; \
	mkdir -p dist; \
	for arch in amd64 arm64; do \
		image="flex-cli:$(VERSION)-linux-$$arch"; \
		archive="dist/flex-cli-$(VERSION)-linux-$$arch.tar"; \
		docker buildx build --platform "linux/$$arch" --target runtime \
			--tag "$$image" --output "type=docker,dest=$$archive" .; \
		docker load --input "$$archive"; \
		$(MAKE) --no-print-directory docker-test IMAGE="$$image"; \
	done; \
	manifest="dist/flex-cli-$(VERSION)-SHA256SUMS"; \
	shasum -a 256 dist/flex-cli-$(VERSION)-linux-*.tar > "$$manifest"; \
	shasum -a 256 --check "$$manifest"

release-check:
	@[ -n "$$RELEASE_TAG" ] || { echo 'usage: make release-check TAG=<v-prefixed-version>'; exit 2; }
	@uv run python -m tools.release

clean:
	rm -rf .venv .coverage .mypy_cache build dist .pytest_cache htmlcov coverage.xml docs/build
	find . -type d -name "__pycache__" -prune -exec rm -rf {} +

# Spec-driven development: see docs/development/ai-workflow.md.
SPECCTL ?= uv run --no-project --with pyyaml python -m tools.specctl

# Arguments reach specctl through the environment, unexpanded: `$`, backticks and quotes in
# values such as REASON or TITLE are never interpreted by make or the shell.
export SPECS_ID := $(value ID)
export SPECS_STATUS := $(value STATUS)
export SPECS_REASON := $(value REASON)
export SPECS_KIND := $(value KIND)
export SPECS_TITLE := $(value TITLE)
export SPECS_BY := $(value BY)
export SPECS_PLAN := $(value PLAN)
export RELEASE_TAG := $(value TAG)

.PHONY: specs-check specs-list specs-next specs-show specs-task specs-new specs-approve
specs-check:
	@$(SPECCTL) validate

specs-list:
	@$(SPECCTL) list

specs-next:
	@$(SPECCTL) next $(if $(SPECS_PLAN),--plan "$$SPECS_PLAN")

specs-show:
	@[ -n "$$SPECS_ID" ] || { echo 'usage: make specs-show ID=<PLAN-NNNN[-TNN]|ADR-NNNN>'; exit 2; }
	@$(SPECCTL) show "$$SPECS_ID"

specs-task:
	@[ -n "$$SPECS_ID" ] && [ -n "$$SPECS_STATUS" ] || { echo 'usage: make specs-task ID=<PLAN-NNNN-TNN> STATUS=<todo|in-progress|done|blocked> [REASON="..."]'; exit 2; }
	@$(SPECCTL) task "$$SPECS_ID" --status "$$SPECS_STATUS" $(if $(SPECS_REASON),--reason "$$SPECS_REASON")

specs-new:
	@[ -n "$$SPECS_KIND" ] && [ -n "$$SPECS_TITLE" ] || { echo 'usage: make specs-new KIND=<plan|adr> TITLE="..."'; exit 2; }
	@$(SPECCTL) new "$$SPECS_KIND" "$$SPECS_TITLE"

specs-approve:
	@[ -n "$$SPECS_ID" ] && [ -n "$$SPECS_BY" ] || { echo 'usage: make specs-approve ID=<PLAN-NNNN|ADR-NNNN> BY=<github-handle>  (humans only)'; exit 2; }
	@$(SPECCTL) approve "$$SPECS_ID" --by "$$SPECS_BY"
