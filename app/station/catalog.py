"""What the station knows about the six agents, independent of the database."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Agent:
    num: int
    key: str
    name: str
    role: str
    stages: tuple[str, ...]
    hands_off_to: str
    provider: str          # whose credits a run spends
    notes_reach: str       # how the agent uses the editor's notes


AGENTS: tuple[Agent, ...] = (
    Agent(1, "research", "Research & fact-checking",
          "Finds the movie scene and the comic page, records exact timestamps, issues and pages, and flags "
          "anything it can't verify for your first-hand check.",
          ("research",), "Agent 2 · Script", "Anthropic + Firecrawl",
          "Your notes lead its briefing the next time it researches this Short."),
    Agent(2, "script", "Script & storyboard",
          "Writes Kristen's narration, the numbered panels, the title options and the thumbnail frame, "
          "following the approved cards.",
          ("script",), "Agent 3 · Video", "Anthropic",
          "Once a storyboard exists, Run sends your notes as a rewrite request; before that they lead its "
          "first briefing."),
    Agent(3, "video", "Video production",
          "Draws the panels, then builds the animatic and the finished Short: images, Kristen's voice, captions "
          "and motion.",
          ("animatic", "render"), "Agent 4 · Editorial", "Google Cloud",
          "Your notes go into the next panel drawings."),
    Agent(4, "editorial", "Editorial quality & rights",
          "Watches the animatic and the final cut, grades them against every rule, and sends failures back to "
          "the agent responsible.",
          ("editorial_animatic", "editorial_final"), "You · Approvals", "Google Cloud",
          "Your notes lead its briefing the next time it reviews a final cut."),
    Agent(5, "publishing", "Publishing & growth",
          "Uploads approved Shorts privately and reports 7-day results. The only part that holds the YouTube "
          "sign-in.",
          ("publish", "reporting", "memory"), "Memory & lessons", "Free (YouTube quota)",
          "Agent 5 follows fixed rules (always private), so notes are kept for the record."),
    Agent(6, "merch", "Affiliate & merchandising",
          "Finds the comics and products behind each Short and writes affiliate copy. Not live yet: it records "
          "'no product match' until Milestone 4.",
          ("merchandising",), "Agents 2, 4 and 5", "Free for now",
          "Agent 6 isn't live yet, so notes are kept for when it is."),
)

BY_NUM = {a.num: a for a in AGENTS}
AGENT_OF_STAGE = {s: a.num for a in AGENTS for s in a.stages}

STAGE_LABELS = {
    "research": "Research the scene and the comic",
    "script": "Write narration and storyboard",
    "animatic": "Build the animatic",
    "render": "Render the final cut",
    "editorial_animatic": "Review the animatic",
    "editorial_final": "Review the final cut",
    "publish": "Upload as private",
    "reporting": "7-day results report",
    "memory": "File lessons and summary",
    "merchandising": "Find products and write copy",
}

# Job status -> step state shown in the UI.
STEP_STATE = {
    "succeeded": "done",
    "claimed": "active",
    "queued": "queued",
    "retry_wait": "queued",
    "blocked": "blocked",
    "exhausted": "blocked",
    "cancelled": "todo",
    None: "todo",
}


def step_state(job_status: str | None) -> str:
    return STEP_STATE.get(job_status, "todo")


def agent_status(states: list[str]) -> str:
    """One badge for the agent from its steps (blocked beats working beats queued beats done)."""
    for s in ("blocked", "active", "queued"):
        if s in states:
            return s
    if states and all(s == "done" for s in states):
        return "done"
    if "done" in states:
        return "partial"
    return "todo"


# Who should act on a blocked job, in words.
OWNER_WORDS = {
    "lead": "you (lead)", "editor": "you (editor)", "channel_owner": "you (channel owner)",
    "operator": "you (operator)", "research": "Agent 1", "script": "Agent 2", "production": "Agent 3",
    "editorial": "Agent 4", "publishing": "Agent 5", "merchandising": "Agent 6",
}
