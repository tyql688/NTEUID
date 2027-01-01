"""Fallback regex named-group extraction for GsCore / SayuCore events."""

from __future__ import annotations

import re
from typing import Any

_FORCE_PREFIXES = ("nte", "yh")


def _strip_prefix(text: str) -> str:
    stripped = text.strip()
    lower = stripped.lower()
    for prefix in _FORCE_PREFIXES:
        if lower.startswith(prefix):
            return stripped[len(prefix) :].strip()
    return stripped


def get_regex_dict(ev: Any, pattern: str) -> dict[str, Any]:
    """Return ev.regex_dict when populated, or fall back to matching ev.raw_text / ev.text."""
    regex_dict = getattr(ev, "regex_dict", None)
    if regex_dict:
        return regex_dict

    candidates: list[str] = []
    for attr in ("raw_text", "text"):
        val = getattr(ev, attr, None)
        if not isinstance(val, str) or not val.strip():
            continue
        cleaned = val.replace("|", "").strip() if attr == "text" else val.strip()
        for cand in (_strip_prefix(cleaned), cleaned):
            if cand and cand not in candidates:
                candidates.append(cand)

    compiled = re.compile(pattern)
    for cand in candidates:
        match = compiled.search(cand)
        if match:
            return match.groupdict()

    return {}
