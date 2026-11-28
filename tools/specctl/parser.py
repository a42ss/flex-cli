"""Parse spec Markdown documents and load the repository's set of specs."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import yaml

from .model import (
    ADR,
    ADRS_DIR,
    AGENTS_DIR,
    CONFIG_FILE,
    PLAN,
    PLANS_DIR,
    Document,
    Issue,
    Repo,
    Section,
    Task,
)


FENCE_OPEN_RE = re.compile(r"^ {0,3}(?P<fence>`{3,}|~{3,})\s*(?P<info>[^`\s]*)")
HEADING_RE = re.compile(r"^(?P<hashes>#{1,6})\s+(?P<text>.*\S)\s*$")
TASK_HEADING_RE = re.compile(r"^(?P<id>PLAN-\d{4}-T\d{2}):\s+(?P<title>\S.*)$")
ACCEPTANCE_RE = re.compile(
    r"^\s*(?:\*\*acceptance criteria:?\*\*:?|#{4,6}\s+acceptance criteria:?)\s*$",
    re.IGNORECASE,
)
LIST_ITEM_RE = re.compile(r"^(?:[-*+]|\d+[.)])\s+(?:\[[ xX]\]\s+)?(?P<text>.*\S)\s*$")


class SpecctlError(Exception):
    """Raised for unrecoverable usage errors (missing root, unknown ids, ...)."""


class _StrictLoader(yaml.SafeLoader):
    """A SafeLoader that rejects duplicate mapping keys.

    PyYAML silently keeps the last of two equal keys, while specctl's line edits change
    the first one. Rejecting duplicates keeps both views of a document identical.
    """


def _construct_unique_mapping(loader: _StrictLoader, node: yaml.MappingNode) -> Any:
    seen = set()
    for key_node, _value_node in node.value:
        if key_node.tag == "tag:yaml.org,2002:merge":
            continue
        key = loader.construct_object(key_node, deep=True)
        try:
            duplicate = key in seen
        except TypeError:
            continue
        if duplicate:
            raise yaml.constructor.ConstructorError(
                "while constructing a mapping",
                node.start_mark,
                f"found duplicate key {key!r}",
                key_node.start_mark,
            )
        seen.add(key)
    return loader.construct_mapping(node, deep=True)


_StrictLoader.add_constructor(
    yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _construct_unique_mapping
)


def load_yaml(text: str) -> Any:
    loader = _StrictLoader(text)
    try:
        return loader.get_single_data()
    finally:
        loader.dispose()


def yaml_problem(exc: yaml.YAMLError) -> str:
    problem = getattr(exc, "problem", None)
    mark = getattr(exc, "problem_mark", None)
    if problem and mark is not None:
        return f"{problem} (line {mark.line + 1} of the block)"
    if problem:
        return str(problem)
    return _first_line(exc)


def find_root(start: Path) -> Path:
    current = start.resolve()
    for candidate in (current, *current.parents):
        if (candidate / CONFIG_FILE).is_file():
            return candidate
    raise SpecctlError(
        f"could not find {CONFIG_FILE} in {current} or any parent directory; "
        "run specctl from inside the repository or pass --root"
    )


def fence_mask(lines: List[str], start: int = 0) -> List[bool]:
    """Mark lines that belong to fenced code blocks (fence lines included)."""
    mask = [False] * len(lines)
    fence: Optional[str] = None
    for index in range(start, len(lines)):
        line = lines[index]
        if fence is None:
            match = FENCE_OPEN_RE.match(line)
            if match:
                fence = match.group("fence")
                mask[index] = True
        else:
            mask[index] = True
            if closes_fence(line, fence):
                fence = None
    return mask


def closes_fence(line: str, fence: str) -> bool:
    stripped = line.strip()
    return (
        len(stripped) >= len(fence)
        and set(stripped) == {fence[0]}
        and len(line) - len(line.lstrip(" ")) <= 3
    )


def split_front_matter(
    lines: List[str],
) -> Tuple[Dict[str, Any], Optional[str], int]:
    """Return (front matter, error, index of the closing '---' line or -1)."""
    if not lines or lines[0].strip() != "---":
        return {}, "missing YAML front matter (the file must start with '---')", -1
    for index in range(1, len(lines)):
        if lines[index].strip() == "---":
            raw = "\n".join(lines[1:index])
            try:
                loaded = load_yaml(raw)
            except yaml.YAMLError as exc:
                return {}, f"invalid YAML front matter: {yaml_problem(exc)}", index
            if loaded is None:
                loaded = {}
            if not isinstance(loaded, dict):
                return {}, "front matter must be a YAML mapping", index
            return loaded, None, index
    return {}, "unterminated YAML front matter (missing closing '---')", -1


def parse_document(kind: str, path: Path, text: str) -> Document:
    text = text.replace("\r\n", "\n")
    lines = text.split("\n")
    front, front_error, front_end = split_front_matter(lines)
    body_start = front_end + 1
    mask = fence_mask(lines, body_start)

    headings: List[Tuple[int, int, str]] = []
    for index in range(body_start, len(lines)):
        if mask[index]:
            continue
        match = HEADING_RE.match(lines[index])
        if match:
            headings.append((index, len(match.group("hashes")), match.group("text")))

    h1, h1_line = None, 0
    for index, level, heading_text in headings:
        if level == 1:
            h1, h1_line = heading_text, index + 1
            break

    level2 = [
        (index, heading_text) for index, level, heading_text in headings if level == 2
    ]
    sections: List[Section] = []
    tasks: List[Task] = []
    malformed: List[Section] = []
    for position, (index, heading_text) in enumerate(level2):
        end = level2[position + 1][0] if position + 1 < len(level2) else len(lines)
        sections.append(
            Section(
                heading_text, index + 1, "\n".join(lines[index + 1 : end]).strip("\n")
            )
        )
        if kind == PLAN and heading_text.lower() == "tasks":
            task_headings = [
                (h_index, h_text)
                for h_index, level, h_text in headings
                if level == 3 and index < h_index < end
            ]
            for t_position, (t_index, t_text) in enumerate(task_headings):
                t_end = (
                    task_headings[t_position + 1][0]
                    if t_position + 1 < len(task_headings)
                    else end
                )
                task = _parse_task(
                    str(front.get("id", "")), t_text, t_index, t_end, lines, mask
                )
                if task is None:
                    malformed.append(Section(t_text, t_index + 1, ""))
                else:
                    tasks.append(task)

    return Document(
        kind=kind,
        path=path,
        text=text,
        front=front,
        front_error=front_error,
        front_end_line=front_end + 1,
        h1=h1,
        h1_line=h1_line,
        sections=sections,
        tasks=tasks,
        malformed_task_headings=malformed,
    )


def _parse_task(
    plan_id: str,
    heading_text: str,
    heading_index: int,
    end: int,
    lines: List[str],
    mask: List[bool],
) -> Optional[Task]:
    match = TASK_HEADING_RE.match(heading_text)
    if not match:
        return None
    task = Task(
        id=match.group("id"),
        title=match.group("title").strip(),
        plan_id=plan_id,
        line=heading_index + 1,
    )

    cursor = heading_index + 1
    while cursor < end and not lines[cursor].strip():
        cursor += 1
    body_start = cursor
    opening = FENCE_OPEN_RE.match(lines[cursor]) if cursor < end else None
    if opening and opening.group("info").lower() in ("yaml", "yml"):
        close = cursor + 1
        while close < end and not closes_fence(lines[close], opening.group("fence")):
            close += 1
        if close >= end:
            task.meta_error = "unterminated ```yaml metadata block"
        else:
            task.meta_span = (cursor, close)
            body_start = close + 1
            try:
                loaded = load_yaml("\n".join(lines[cursor + 1 : close]))
            except yaml.YAMLError as exc:
                task.meta_error = f"invalid YAML in metadata block: {yaml_problem(exc)}"
            else:
                if loaded is None:
                    loaded = {}
                if isinstance(loaded, dict):
                    task.meta = loaded
                else:
                    task.meta_error = "metadata block must be a YAML mapping"
    else:
        task.meta_error = (
            "missing ```yaml metadata block directly below the task heading"
        )

    task.body = "\n".join(lines[body_start:end]).strip("\n")
    task.acceptance_criteria = _acceptance_criteria(lines, mask, body_start, end)
    return task


def _acceptance_criteria(
    lines: List[str], mask: List[bool], start: int, end: int
) -> List[str]:
    for index in range(start, end):
        if mask[index] or not ACCEPTANCE_RE.match(lines[index]):
            continue
        items: List[str] = []
        for line_index in range(index + 1, end):
            line = lines[line_index]
            if mask[line_index] or not line.strip():
                continue
            item = LIST_ITEM_RE.match(line)
            if item and not line[:1].isspace():
                items.append(item.group("text"))
            elif line[:1].isspace() and items:
                continue
            else:
                break
        return items
    return []


def load_repo(root: Path) -> Repo:
    issues: List[Issue] = []
    approvers = _load_approvers(root, issues)
    agents_dir = root / AGENTS_DIR
    agents = (
        {path.name[: -len(".agent.md")] for path in agents_dir.glob("*.agent.md")}
        if agents_dir.is_dir()
        else set()
    )

    documents: List[Document] = []
    for kind, directory, prefix in (
        (PLAN, PLANS_DIR, "PLAN-"),
        (ADR, ADRS_DIR, "ADR-"),
    ):
        absolute = root / directory
        if not absolute.is_dir():
            continue
        for path in sorted(absolute.glob("*.md")):
            if path.name.lower() == "readme.md":
                continue
            relative = path.relative_to(root)
            if not path.name.startswith(prefix):
                issues.append(
                    Issue(
                        "warning",
                        relative.as_posix(),
                        1,
                        f"ignored: {kind} files must be named {prefix}NNNN-<slug>.md",
                    )
                )
                continue
            documents.append(
                parse_document(kind, relative, path.read_text(encoding="utf-8"))
            )

    plans: Dict[str, Document] = {}
    adrs: Dict[str, Document] = {}
    tasks: Dict[str, Task] = {}
    for document in documents:
        if not document.id:
            continue
        registry = plans if document.kind == PLAN else adrs
        if document.id in registry:
            issues.append(
                Issue(
                    "error",
                    document.path.as_posix(),
                    1,
                    f"duplicate id {document.id} (also defined in "
                    f"{registry[document.id].path.as_posix()})",
                )
            )
            continue
        registry[document.id] = document
        for task in document.tasks:
            if task.id in tasks:
                issues.append(
                    Issue(
                        "error",
                        document.path.as_posix(),
                        task.line,
                        f"duplicate task id {task.id}",
                    )
                )
                continue
            tasks[task.id] = task

    return Repo(
        root=root,
        approvers=approvers,
        agents=agents,
        documents=documents,
        plans=plans,
        adrs=adrs,
        tasks=tasks,
        load_issues=issues,
    )


def _load_approvers(root: Path, issues: List[Issue]) -> List[str]:
    path = root / CONFIG_FILE
    location = CONFIG_FILE.as_posix()
    if not path.is_file():
        issues.append(Issue("error", location, 1, "missing spec policy file"))
        return []
    try:
        data = load_yaml(path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as exc:
        issues.append(Issue("error", location, 1, f"invalid YAML: {yaml_problem(exc)}"))
        return []
    approvers = data.get("approvers") if isinstance(data, dict) else None
    if not isinstance(approvers, list) or not approvers:
        issues.append(
            Issue(
                "error",
                location,
                1,
                "'approvers' must be a non-empty list of GitHub handles",
            )
        )
        return []
    return [str(approver).lstrip("@") for approver in approvers]


def _first_line(exc: Exception) -> str:
    return (
        str(exc).strip().splitlines()[0] if str(exc).strip() else exc.__class__.__name__
    )
