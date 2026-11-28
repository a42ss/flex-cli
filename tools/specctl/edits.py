"""Formatting-preserving edits of spec documents.

specctl only rewrites the specific lines it owns (front matter keys and task metadata
keys) so that human formatting and wording stay untouched.
"""

from __future__ import annotations

import json
import re
from typing import List, Optional

import yaml

from .parser import FENCE_OPEN_RE, SpecctlError, closes_fence, fence_mask


SAFE_PLAIN_RE = re.compile(r"[A-Za-z0-9][\w .,/()+-]*")
TRAILING_COMMENT_RE = re.compile(r"\s+#.*$")


def yaml_scalar(value: str) -> str:
    """Render a string as a YAML scalar, quoting it only when needed."""
    if SAFE_PLAIN_RE.fullmatch(value) and not value.endswith(" "):
        try:
            if yaml.safe_load(f"k: {value}") == {"k": value}:
                return value
        except yaml.YAMLError:
            pass
    return json.dumps(value, ensure_ascii=False)


def _trailing_comment(line: str) -> str:
    value = line.partition(":")[2]
    if '"' in value or "'" in value:
        return ""
    match = TRAILING_COMMENT_RE.search(value)
    return match.group(0) if match else ""


def _front_end(lines: List[str]) -> int:
    if not lines or lines[0].strip() != "---":
        raise SpecctlError("document has no YAML front matter")
    for index in range(1, len(lines)):
        if lines[index].strip() == "---":
            return index
    raise SpecctlError("document has unterminated YAML front matter")


def _value_end(lines: List[str], index: int, end: int) -> int:
    """Return the index after the last line of the YAML value of the key at `index`.

    Indented continuation lines belong to the value, including blank lines inside block
    scalars. Blank lines after the last indented line don't.
    """
    stop = cursor = index + 1
    while cursor < end and (
        not lines[cursor].strip() or lines[cursor][:1] in (" ", "\t")
    ):
        if lines[cursor].strip():
            stop = cursor + 1
        cursor += 1
    return stop


def _replace_key(
    lines: List[str], start: int, end: int, key: str, new_lines: Optional[List[str]]
) -> bool:
    """Replace (or delete, if new_lines is None) a top-level key and its whole value.

    A trailing comment on a single-line value is kept when the replacement is one line.
    """
    key_re = re.compile(rf"^{re.escape(key)}\s*:")
    for index in range(start, end):
        if key_re.match(lines[index]):
            stop = _value_end(lines, index, end)
            replacement = list(new_lines or [])
            if len(replacement) == 1 and stop == index + 1:
                replacement[0] += _trailing_comment(lines[index])
            lines[index:stop] = replacement
            return True
    return False


def set_front_lines(text: str, key: str, new_lines: Optional[List[str]]) -> str:
    lines = text.split("\n")
    end = _front_end(lines)
    if not _replace_key(lines, 1, end, key, new_lines) and new_lines:
        lines[end:end] = new_lines
    return "\n".join(lines)


def set_front_value(text: str, key: str, rendered: str) -> str:
    return set_front_lines(text, key, [f"{key}: {rendered}"])


def set_task_value(text: str, task_id: str, key: str, rendered: Optional[str]) -> str:
    """Set (or remove, if rendered is None) a key in a task's ```yaml metadata block."""
    lines = text.split("\n")
    mask = fence_mask(lines, _front_end(lines) + 1)
    heading_re = re.compile(rf"^###\s+{re.escape(task_id)}:\s")
    for index, line in enumerate(lines):
        if mask[index] or not heading_re.match(line):
            continue
        cursor = index + 1
        while cursor < len(lines) and not lines[cursor].strip():
            cursor += 1
        opening = FENCE_OPEN_RE.match(lines[cursor]) if cursor < len(lines) else None
        if not opening or opening.group("info").lower() not in ("yaml", "yml"):
            raise SpecctlError(f"{task_id}: metadata block not found")
        close = cursor + 1
        while close < len(lines) and not closes_fence(
            lines[close], opening.group("fence")
        ):
            close += 1
        if close >= len(lines):
            raise SpecctlError(f"{task_id}: unterminated metadata block")
        new_lines = None if rendered is None else [f"{key}: {rendered}"]
        if not _replace_key(lines, cursor + 1, close, key, new_lines) and new_lines:
            lines[close:close] = new_lines
        return "\n".join(lines)
    raise SpecctlError(f"task {task_id} not found")
