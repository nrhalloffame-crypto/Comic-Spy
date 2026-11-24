"""Packaging cards: titles, the opening frame and the thumbnail frame (data/packaging/cards.yaml).

Owner's choice 2026-11-24: rules for naming and opening every Short, approved like the course cards. While the file
says `status: proposed` nothing here changes a Short; once approved, Agent 2 gets every card in its instructions
(pinned, not left to the briefing search), the script check enforces title length and the character's name, and
Agent 4 checks the titles are delivered.
"""
from __future__ import annotations

import re
from functools import cache

import yaml

from app.config import REPO_ROOT

CARDS = REPO_ROOT / "data" / "packaging" / "cards.yaml"


@cache
def _data() -> dict:
    return yaml.safe_load(CARDS.read_text(encoding="utf-8")) if CARDS.is_file() else {"status": "missing"}


def approved() -> bool:
    return _data().get("status") == "approved"


def cards() -> list[dict]:
    return _data().get("cards") or []


def max_title_chars() -> int:
    return int(_data().get("max_title_chars") or 55)


def script_text() -> str:
    """The cards as Agent 2 reads them, or '' while they await approval."""
    if not approved():
        return ""
    lines = ["PACKAGING (titles and the opening and reveal frames) — follow every card; cite them as rules:"]
    for c in cards():
        lines.append(f"[{c['id']}] {c['title']}: {c['principle']} Do: {c['agent2']} Wrong: {c['done_wrong']}")
    return "\n".join(lines)


def review_check() -> dict[str, str]:
    """Agent 4's rubric line, added once the cards are approved."""
    if not approved():
        return {}
    checks = " ".join(f"[{c['id']}] {c['agent4']}" for c in cards())
    return {"packaging_delivered": f"The titles and frames follow the packaging cards: {checks}"}


def _core(name: str) -> str:
    return re.sub(r"\s*\(.*?\)", "", name).strip()


def title_problems(titles: list[str], character: str | None) -> list[str]:
    """Code checks once approved: length, no hashtags, the character's name in the first 40 characters."""
    if not approved():
        return []
    out, limit = [], max_title_chars()
    for i, t in enumerate(titles, 1):
        if len(t) > limit:
            out.append(f"title {i} is {len(t)} characters; keep it at or under {limit} (PK-02)")
        if "#" in t:
            out.append(f"title {i} has a hashtag; hashtags go in the description (PK-02)")
    name = _core(character or "")
    if name:
        words = [w for w in re.split(r"[\s/]+", name) if len(w) > 2]
        hit = any(any(w.lower() in t[:40].lower() for w in words) for t in titles)
        if not hit:
            out.append(f"neither title names {name} in its first 40 characters (PK-01)")
    return out
