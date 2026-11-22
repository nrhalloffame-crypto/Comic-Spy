"""Split Markdown into short passages an agent can cite by a stable ID.

A passage is one section (heading plus its text). Long sections are split on paragraph breaks into
pieces of about TARGET_CHARS. Each passage gets a ref such as ``playbook:choose-the-format`` and the agent
stages it belongs to, read from the section's heading path ("Agent 2 Script and Storyboard" -> script).
Build notes (repository integration, pilots) are skipped: they're for whoever builds the system, not rules
for the agents.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field

TARGET_CHARS = 1100
MAX_CHARS = 1600
SKIP_HEADINGS = re.compile(r"^(Integrate|Repository|Related project documents|First build|Pilot )", re.IGNORECASE)

# Agent groups, matched against the heading path; a passage with no match applies to every stage.
STAGE_GROUPS: dict[str, tuple[str, ...]] = {
    "research": ("research",),
    "script": ("script",),
    "production": ("animatic", "render", "images"),
    "editorial": ("editorial_animatic", "editorial_final"),
    "publishing": ("publish", "reporting"),
    "merchandising": ("merchandising",),
}
_GROUP_PATTERNS = [
    ("research", r"\bAgent 1\b|Research and Fact"),
    ("script", r"\bAgent 2\b|Script and Storyboard"),
    ("production", r"\bAgent 3\b|Video Production"),
    ("editorial", r"\bAgent 4\b|Editorial Quality"),
    ("publishing", r"\bAgent 5\b|Publishing and Growth"),
    ("merchandising", r"\bAgent 6\b|Affiliate and Merchandising"),
]

# Which agent group each job stage belongs to (summaries and lessons use the stage names).
STAGE_TO_GROUP = {stage: group for group, stages in STAGE_GROUPS.items() for stage in stages}
STAGE_TO_GROUP["memory"] = "lead"


@dataclass(frozen=True)
class Passage:
    ref: str
    heading: str
    body: str
    stages: tuple[str, ...] = field(default=())

    @property
    def sha256(self) -> str:
        return hashlib.sha256(f"{self.heading}\n{self.body}".encode()).hexdigest()


def slug(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", text.lower().replace("’", "").replace("'", "")).strip("-")
    return s[:60].rstrip("-") or "section"


def stages_for(path: list[str]) -> tuple[str, ...]:
    joined = " / ".join(path)
    for group, pattern in _GROUP_PATTERNS:
        if re.search(pattern, joined, re.IGNORECASE):
            return STAGE_GROUPS[group]
    return ()


def _pieces(body: str) -> list[str]:
    if len(body) <= MAX_CHARS:
        return [body]
    out, cur = [], ""
    for para in re.split(r"\n\s*\n", body):
        para = para.strip()
        if not para:
            continue
        if cur and len(cur) + len(para) + 2 > TARGET_CHARS:
            out.append(cur)
            cur = ""
        while len(para) > MAX_CHARS:   # one huge paragraph or table: hard cut on a line break if possible
            cut = para.rfind("\n", 0, MAX_CHARS)
            cut = cut if cut > TARGET_CHARS // 2 else MAX_CHARS
            if cur:
                out.append(cur)
                cur = ""
            out.append(para[:cut].strip())
            para = para[cut:].strip()
        cur = f"{cur}\n\n{para}" if cur else para
    if cur:
        out.append(cur)
    return out


def split_markdown(text: str, prefix: str) -> list[Passage]:
    """Passages for one Markdown file. ``prefix`` starts every ref (``playbook``, ``workflow``)."""
    sections: list[tuple[list[str], list[str]]] = []
    path: list[str] = []
    levels: list[int] = []
    lines: list[str] = []
    in_code = False
    for line in text.splitlines():
        if line.strip().startswith("```"):
            in_code = not in_code
        m = None if in_code else re.match(r"^(#{1,3})\s+(.+?)\s*#*\s*$", line)
        if m:
            sections.append((list(path), lines))
            level, title = len(m.group(1)), m.group(2).strip()
            while levels and levels[-1] >= level:
                levels.pop()
                path.pop()
            levels.append(level)
            path.append(title)
            lines = []
        else:
            lines.append(line)
    sections.append((list(path), lines))

    out: list[Passage] = []
    seen: dict[str, int] = {}
    for sec_path, sec_lines in sections:
        body = "\n".join(sec_lines).strip()
        if not body or not sec_path:
            continue
        if any(SKIP_HEADINGS.match(h) for h in sec_path):
            continue
        heading = " › ".join(sec_path[-2:]) if len(sec_path) > 1 else sec_path[0]
        stages = stages_for(sec_path)
        base = f"{prefix}:{slug(sec_path[-1])}"
        for i, piece in enumerate(_pieces(body)):
            ref = base if i == 0 else f"{base}-{i + 1}"
            n = seen.get(ref, 0)
            seen[ref] = n + 1
            if n:
                ref = f"{ref}~{n + 1}"
            out.append(Passage(ref, heading, piece, stages))
    return out
