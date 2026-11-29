"""Domain model for spec documents: plans, their tasks, and ADRs."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

PLANS_DIR = Path("docs/plans")
ADRS_DIR = Path("docs/architecture/decisions")
AGENTS_DIR = Path(".github/agents")
TEMPLATES_DIR = Path("docs/templates")
CONFIG_FILE = Path("docs/specs.config.yaml")

PLAN = "plan"
ADR = "adr"

PLAN_ID_RE = re.compile(r"^PLAN-\d{4}$")
ADR_ID_RE = re.compile(r"^ADR-\d{4}$")
TASK_ID_RE = re.compile(r"^PLAN-\d{4}-T\d{2}$")

PLAN_STATUSES = ("draft", "review", "approved", "done", "abandoned")
ADR_STATUSES = ("draft", "proposed", "accepted", "rejected", "deprecated", "superseded")
TASK_STATUSES = ("todo", "in-progress", "done", "blocked")

# Statuses whose content is sealed by an approval digest.
PLAN_SEALED_STATUSES = ("approved", "done")
ADR_SEALED_STATUSES = ("accepted", "deprecated", "superseded")

# Fields that may change after approval without invalidating the seal.
MUTABLE_FRONT_KEYS = frozenset({"status", "updated", "approval", "superseded_by"})
MUTABLE_TASK_KEYS = frozenset({"status", "blocked_reason"})

REQUIRED_FRONT_KEYS = ("id", "title", "status", "owner", "created", "updated")
TASK_META_KEYS = frozenset({"status", "depends_on", "agent", "blocked_reason"})
DEFAULT_AGENT = "implementer"

PLAN_REQUIRED_SECTIONS = (
    "Context",
    "Goals",
    "Non-goals",
    "Approach",
    "Tasks",
    "Validation",
    "Risks",
)
ADR_REQUIRED_SECTIONS = ("Context", "Decision", "Consequences")


@dataclass
class Section:
    title: str
    line: int
    text: str


@dataclass
class Task:
    id: str
    title: str
    plan_id: str
    line: int
    meta: dict[str, Any] = field(default_factory=dict)
    meta_error: str | None = None
    # 0-based indexes (opening fence, closing fence) of the metadata block in the file.
    meta_span: tuple[int, int] | None = None
    body: str = ""
    acceptance_criteria: list[str] = field(default_factory=list)

    @property
    def status(self) -> str:
        return str(self.meta.get("status", "todo"))

    @property
    def depends_on(self) -> list[str]:
        return _as_str_list(self.meta.get("depends_on"))

    @property
    def agent(self) -> str:
        return str(self.meta.get("agent") or DEFAULT_AGENT)

    @property
    def blocked_reason(self) -> str | None:
        reason = self.meta.get("blocked_reason")
        return str(reason) if reason else None


@dataclass
class Document:
    kind: str
    path: Path
    text: str
    front: dict[str, Any]
    front_error: str | None
    front_end_line: int
    h1: str | None
    h1_line: int
    sections: list[Section]
    tasks: list[Task]
    malformed_task_headings: list[Section] = field(default_factory=list)

    @property
    def id(self) -> str:
        return str(self.front.get("id", ""))

    @property
    def title(self) -> str:
        return str(self.front.get("title", ""))

    @property
    def status(self) -> str:
        return str(self.front.get("status", ""))

    @property
    def sealed(self) -> bool:
        statuses = PLAN_SEALED_STATUSES if self.kind == PLAN else ADR_SEALED_STATUSES
        return self.status in statuses

    def section(self, title: str) -> Section | None:
        for section in self.sections:
            if section.title.lower() == title.lower():
                return section
        return None

    def list_field(self, key: str) -> list[str]:
        return _as_str_list(self.front.get(key))


@dataclass
class Repo:
    root: Path
    approvers: list[str]
    agents: set[str]
    documents: list[Document]
    plans: dict[str, Document]
    adrs: dict[str, Document]
    tasks: dict[str, Task]
    load_issues: list[Issue]

    def find(self, doc_id: str) -> Document | None:
        return self.plans.get(doc_id) or self.adrs.get(doc_id)

    def plan_of(self, task: Task) -> Document:
        return self.plans[task.plan_id]


@dataclass(frozen=True)
class Issue:
    severity: str
    path: str
    line: int
    message: str

    @property
    def is_error(self) -> bool:
        return self.severity == "error"

    def format(self) -> str:
        return f"{self.path}:{self.line}: {self.severity}: {self.message}"


def _as_str_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return [str(item) for item in value]
    return [str(value)]
