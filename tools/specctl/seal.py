"""Approval seal: a digest over the immutable content of a spec document.

Approving a plan or ADR records this digest in its front matter. Any later change to
sealed content changes the digest, which the validator reports as an error.

Sealed content is everything except the mutable fields (MUTABLE_FRONT_KEYS and
MUTABLE_TASK_KEYS). Front matter and task metadata are compared as parsed YAML, so their
formatting may change. The rest of the body is compared as exact text, whitespace
included; only line endings and blank lines at its start and end are normalized.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
from typing import Any, Dict, List, Tuple

from .model import MUTABLE_FRONT_KEYS, MUTABLE_TASK_KEYS, Document


def compute_digest(document: Document) -> str:
    front = {
        key: value
        for key, value in document.front.items()
        if key not in MUTABLE_FRONT_KEYS
    }
    lines = document.text.split("\n")

    replacements: Dict[int, Tuple[int, str]] = {}
    for task in document.tasks:
        if task.meta_span is None or task.meta_error:
            continue
        start, end = task.meta_span
        immutable = {
            key: value
            for key, value in task.meta.items()
            if key not in MUTABLE_TASK_KEYS
        }
        replacements[start] = (end, "task-meta " + _canonical_json(immutable))

    body: List[str] = []
    index = max(document.front_end_line, 0)
    while index < len(lines):
        if index in replacements:
            end, canonical = replacements[index]
            body.append(canonical)
            index = end + 1
            continue
        body.append(lines[index])
        index += 1
    while body and not body[-1].strip():
        body.pop()
    while body and not body[0].strip():
        body.pop(0)

    payload = _canonical_json(front) + "\n" + "\n".join(body) + "\n"
    return "sha256:" + hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _canonical_json(value: Any) -> str:
    return json.dumps(_canonical(value), sort_keys=True, ensure_ascii=False)


def _canonical(value: Any) -> Any:
    """Convert parsed YAML into JSON-compatible data with string keys only."""
    if isinstance(value, dict):
        return {_canonical_key(key): _canonical(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_canonical(item) for item in value]
    if isinstance(value, (dt.date, dt.datetime)):
        return value.isoformat()
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    return repr(value)


def _canonical_key(key: Any) -> str:
    return key if isinstance(key, str) else f"!{type(key).__name__}:{key!r}"
