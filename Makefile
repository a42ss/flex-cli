COVERAGE_PERCENTAGE := 63
VERSION = $(shell uv run python -c "from importlib.metadata import version; print(version('flex-cli'))")

.DEFAULT_GOAL := help

.PHONY: help setup test lint format typecheck security check build docs clean
help:
	@echo "Available targets:"
	@echo "  help         list available targets"
	@echo "  setup        sync all uv dependency groups"
	@echo "  test         run pytest with coverage reports and the 63% floor"
	@echo "  lint         run isort, Black, Flake8, mypy and Bandit"
	@echo "  format       apply isort and Black formatting"
	@echo "  typecheck    run mypy"
	@echo "  security     run Bandit"
	@echo "  check        run tests, lint and spec validation"
	@echo "  build        build the wheel and source distribution"
	@echo "  docs         build the documentation site"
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
	uv run isort --profile=black --check-only src
	uv run black --check src --diff
	uv run flake8 --ignore=W503,E501,E203 src
	uv run mypy src --ignore-missing-imports
	uv run bandit -r src -c pyproject.toml

format: setup
	uv run isort --profile=black src
	uv run black src

typecheck: setup
	uv run mypy src --ignore-missing-imports

security: setup
	uv run bandit -r src -c pyproject.toml

check: test lint specs-check

build: setup
	@echo "Building flex-cli $(VERSION)"
	uv build

docs: setup
	uv run sphinx-build -b html docs/source docs/build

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
