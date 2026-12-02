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
POSTED = REPO_ROOT / "data" / "packaging" / "posted.yaml"   # titles of Shorts uploaded by hand, outside releases


@cache
def _data() -> dict:
    return yaml.safe_load(CARDS.read_text(encoding="utf-8")) if CARDS.is_file() else {"status": "missing"}


def approved() -> bool:
    return _data().get("status") == "approved"


def cards(include_proposed: bool = False) -> list[dict]:
    """The cards in force. A card with its own `status: proposed` waits for the owner's approval (PK-08..PK-12)."""
    every = _data().get("cards") or []
    return every if include_proposed else [c for c in every if c.get("status", "approved") == "approved"]


def card_on(card_id: str) -> bool:
    return approved() and any(c["id"] == card_id for c in cards())


HYPE = ("amazing", "insane", "crazy", "ultimate", "secret", "shocking", "unbelievable", "mind-blowing", "mindblowing")


def opening(title: str) -> str:
    """A title's shape: its first two words, lowercased, punctuation dropped ('Flash has', 'why did')."""
    words = re.findall(r"[A-Za-z0-9'#-]+", title.lower())
    return " ".join(words[:2])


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


def recent_titles_text(recent: list[str]) -> str:
    """The channel's latest titles for Agent 2 (PK-09), newest first."""
    if not card_on("PK-09") or not recent:
        return ""
    return "CHANNEL'S RECENT TITLES (newest first; don't reuse an opening that is on a third of them):\n" + \
        "\n".join(f"- {t}" for t in recent[:10])


def review_check() -> dict[str, str]:
    """Agent 4's rubric line, added once the cards are approved."""
    if not approved():
        return {}
    checks = " ".join(f"[{c['id']}] {c['agent4']}" for c in cards())
    return {"packaging_delivered": f"The titles and frames follow the packaging cards: {checks}"}


def _core(name: str) -> str:
    return re.sub(r"\s*\(.*?\)", "", name).strip()


def title_problems(titles: list[str], character: str | None, recent: list[str] | None = None) -> list[str]:
    """Code checks once approved: length, no hashtags, the character's name in the first 40 characters; with
    PK-09/PK-10 approved, the channel's title shapes (recent: its last titles, newest first) and hype words."""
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
    if card_on("PK-10"):
        for i, t in enumerate(titles, 1):
            hype = [w for w in HYPE if re.search(rf"\b{re.escape(w)}\b", t.lower())]
            if hype:
                out.append(f"title {i} uses hype words ({', '.join(hype)}); use a name, number or date (PK-10)")
            caps = [w for w in re.findall(r"[A-Za-z]{2,}", t) if w.isupper()]
            if len(caps) > 2:
                out.append(f"title {i} has {len(caps)} ALL-CAPS words; two at most (PK-10)")
    last = [t for t in (recent or []) if t][:10]
    if card_on("PK-09") and len(last) >= 3:
        counts: dict[str, int] = {}
        for t in last:
            counts[opening(t)] = counts.get(opening(t), 0) + 1
        for i, t in enumerate(titles, 1):
            shape = opening(t)
            if counts.get(shape, 0) * 3 >= len(last):
                out.append(f"title {i} opens '{shape}…' like {counts[shape]} of the channel's last {len(last)} titles; "
                           "use a different opening (PK-09)")
    return out


def recent_titles(conn, limit: int = 10) -> list[str]:
    """The channel's latest titles, newest first: approved releases plus Shorts the owner uploaded by hand."""
    rows = conn.execute("""SELECT metadata_snapshot->>'title', created_at FROM releases
                           WHERE metadata_snapshot ? 'title' ORDER BY created_at DESC LIMIT %s""", (limit,)).fetchall()
    dated = [(str(r[1])[:10], r[0]) for r in rows if r[0]]
    if POSTED.is_file():
        for p in (yaml.safe_load(POSTED.read_text(encoding="utf-8")) or {}).get("posted") or []:
            if p.get("title"):
                dated.append((str(p.get("date", "")), p["title"]))
    seen, out = set(), []
    for _, t in sorted(dated, key=lambda x: x[0], reverse=True):
        if t not in seen:
            seen.add(t)
            out.append(t)
    return out[:limit]
