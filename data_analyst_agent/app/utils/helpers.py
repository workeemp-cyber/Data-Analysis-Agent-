"""Small shared text and JSON-serialization helpers used across modules."""

from __future__ import annotations

import re
from typing import Any


def strip_markdown_fences(text: str) -> str:
    """Remove optional ```lang ... ``` markdown code fences around LLM output."""
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```[a-zA-Z]*\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned).strip()
    return cleaned


def to_json_safe(value: Any) -> Any:
    """Convert database driver values into JSON-serializable Python primitives."""
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(value)
