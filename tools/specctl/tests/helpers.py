from collections.abc import Iterable, Sequence
from pathlib import Path

from tools.specctl.model import Repo
from tools.specctl.parser import load_repo

REPO_ROOT = Path(__file__).resolve().parents[3]


def adr_text(
    adr_id: str = "ADR-0001", status: str = "proposed", title: str = "Use widgets"
) -> str:
    return f"""---
id: {adr_id}
title: {title}
status: {status}
owner: alice
created: 2026-01-01
updated: 2026-01-01
---

# {adr_id}: {title}

## Context

Widgets are needed.

## Decision

We will use widgets.

## Consequences

More widgets.
"""


def task_block(
    task_id: str,
    title: str = "Do the thing",
    status: str = "todo",
    depends_on: Iterable[str] = (),
    agent: str = "implementer",
    criteria: Sequence[str] = ("`make test` passes.",),
    extra_meta: str = "",
) -> str:
    deps = "[" + ", ".join(depends_on) + "]"
    items = "\n".join(f"- [ ] {criterion}" for criterion in criteria)
    return f"""### {task_id}: {title}

```yaml
status: {status}
depends_on: {deps}
agent: {agent}
{extra_meta}```

Change the thing in `src/module.py`.

**Acceptance criteria**

{items}
"""


def plan_text(
    plan_id: str = "PLAN-0001",
    status: str = "review",
    adrs: Iterable[str] = (),
    depends_on: Iterable[str] = (),
    tasks: Sequence[str] = (),
    title: str = "Improve widgets",
) -> str:
    if not tasks:
        tasks = (
            task_block(f"{plan_id}-T01", "First step"),
            task_block(f"{plan_id}-T02", "Second step", depends_on=[f"{plan_id}-T01"]),
        )
    return f"""---
id: {plan_id}
title: {title}
status: {status}  # a human comment that must survive edits
owner: alice
created: 2026-01-01
updated: 2026-01-01
adrs: [{", ".join(adrs)}]
depends_on: [{", ".join(depends_on)}]
---

# {plan_id}: {title}

## Context

Widgets are slow.

## Goals

- Faster widgets.

## Non-goals

- Gadgets.

## Approach

Cache widget lookups.

## Tasks

{chr(10).join(tasks)}
## Validation

Run `make test`.

## Risks

- Stale cache; mitigated by TTL.
"""


class SpecRepo:
    def __init__(self, root: Path) -> None:
        self.root = root

    def write_plan(self, text: str, slug: str = "plan") -> Path:
        plan_id = text.split("id: ", 1)[1].split("\n", 1)[0].strip()
        path = self.root / "docs/plans" / f"{plan_id}-{slug}.md"
        path.write_text(text, encoding="utf-8")
        return path

    def write_adr(self, text: str, slug: str = "adr") -> Path:
        adr_id = text.split("id: ", 1)[1].split("\n", 1)[0].strip()
        path = self.root / "docs/architecture/decisions" / f"{adr_id}-{slug}.md"
        path.write_text(text, encoding="utf-8")
        return path

    def load(self) -> Repo:
        return load_repo(self.root)
