"""Exact editor edits on a storyboard: replace text word for word, everywhere it appears.

Art directions are never touched, so an approved panel image stays valid for the new revision (its art
direction is unchanged). Every edit must match at least once.
"""
from __future__ import annotations

from typing import Any

PROTECTED_KEYS = {"illustration_direction", "claim_id", "claim_ids", "beat_id", "panel_id", "episode_code",
                  "schema_version", "brief_revision_id", "format_id", "references_used"}


class EditError(ValueError):
    pass


def apply_edits(content: dict, edits: list[dict]) -> tuple[dict, list[int]]:
    """Returns (edited copy, replacements per edit)."""
    counts = []
    out: Any = content
    for e in edits:
        find, replace = e.get("find", ""), e.get("replace", "")
        if not find.strip():
            raise EditError("an edit needs text to find")
        n = [0]

        def walk(node: Any, key: str | None = None) -> Any:
            if isinstance(node, dict):
                return {k: (v if k in PROTECTED_KEYS else walk(v, k)) for k, v in node.items()}
            if isinstance(node, list):
                return [walk(v, key) for v in node]
            if isinstance(node, str) and find in node:
                n[0] += node.count(find)
                return node.replace(find, replace)
            return node

        out = walk(out)
        if not n[0]:
            raise EditError(f"text not found in the storyboard: {find!r}")
        counts.append(n[0])
    return out, counts
