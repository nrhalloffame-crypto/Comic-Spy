"""Synthetic, clearly labeled stage outputs for tests and the Section 1 trace.

Nothing here is research. Every claim, locator and line says FIXTURE so it can never be
mistaken for verified evidence. Fixture providers are refused outside local/test
environments by app.config.
"""
from __future__ import annotations

import re

from app.config import Settings
from app.contracts.handoffs import ResearchBrief, Storyboard

FIXTURE_CLEARANCE = "fixture:synthetic-test-asset"

# Kristen references used by the fixture animatic/final (approved poses from the Content Guide).
KRISTEN_POSES = ("walking_toward_camera", "inspecting_clue", "reading_comic", "adjusting_glasses",
                 "resting_crossed_paws")


def playbook_version(settings: Settings) -> str:
    text = settings.playbook_path.read_text(encoding="utf-8")
    m = re.search(r"\*\*Version\s+([0-9.]+)", text)
    if not m:
        raise RuntimeError(f"cannot read the playbook version from {settings.playbook_path}")
    return m.group(1)


def research_brief(code: str, slate_number: int, character: str, film: str, clip_url: str,
                   comic_lead: str) -> ResearchBrief:
    claim = f"{code}-C01"
    return ResearchBrief.model_validate({
        "episode_code": code, "slate_number": slate_number, "character": character, "status": "verified",
        "claims": [{
            "claim_id": claim,
            "statement": f"FIXTURE claim for {code}; not research.",
            "kind": "observation", "status": "verified",
            "screen": {"film": film, "release_or_cut": "FIXTURE cut", "source_url": clip_url,
                       "timestamp_start": "0:00", "timestamp_end": "0:01"},
            "comic": {"title": f"FIXTURE · {comic_lead}"[:120], "issue": "FIXTURE", "continuity": "other",
                      "page": "FIXTURE"},
            "screen_shows": "FIXTURE screen evidence", "comic_shows": "FIXTURE comic evidence",
        }],
        "supported_comparison": "FIXTURE comparison used to trace the pipeline.",
        "lesson_note": "FIXTURE: no research lesson.",
    })


def storyboard(code: str, slate_number: int, playlist: str, brief_revision_id: int, version: str) -> Storyboard:
    claim = f"{code}-C01"

    def panel(pid, purpose, **extra):
        base = {"panel_id": pid, "purpose": purpose, "illustration_direction": "FIXTURE direction",
                "framing": "9:16 centered", "hold_seconds": 1.0, "transition": "cut"}
        return {**base, **extra}

    def beat(bid, pid, start, end, **extra):
        base = {"beat_id": bid, "panel_id": pid, "short": {"start": start, "end": end},
                "voiceover": "FIXTURE line", "graphic_instructions": "FIXTURE original graphic",
                "layout": "full frame"}
        return {**base, **extra}

    return Storyboard.model_validate({
        "episode_code": code, "slate_number": slate_number, "revision": 1, "playlist": playlist,
        "screen_release": "FIXTURE cut", "comic_issue": "FIXTURE", "comic_continuity": "other",
        "format_id": "F02", "playbook_version": version, "target_duration": 25,
        "brief_revision_id": brief_revision_id,
        "panels": [
            panel("P1", "question", kristen_line="FIXTURE question?", kristen_pose="walking_toward_camera"),
            panel("P2", "screen_setup", claim_ids=[claim], reconstruction_label="Illustrated reconstruction",
                  source_labels=["Screen · FIXTURE"]),
            panel("P3", "comic_evidence", claim_ids=[claim], reconstruction_label="Illustrated reconstruction",
                  source_labels=["Comic · FIXTURE"]),
            panel("P4", "comparison_reveal", claim_ids=[claim], hold_seconds=3),
            panel("P5", "character_payoff", kristen_line="FIXTURE payoff.", kristen_pose="resting_crossed_paws"),
        ],
        "beats": [beat("B01", "P1", 0, 3), beat("B02", "P2", 3, 8, claim_ids=[claim]),
                  beat("B03", "P3", 8, 14, claim_ids=[claim]), beat("B04", "P4", 14, 20, claim_ids=[claim]),
                  beat("B05", "P5", 20, 25)],
        "editorial": {"hook": "FIXTURE hook", "narration": "FIXTURE narration", "payoff": "FIXTURE payoff",
                      "title_options": [f"FIXTURE {code} title A", f"FIXTURE {code} title B"]},
        "evidence": [{"claim_id": claim, "script_line": "FIXTURE line", "kind": "observation",
                      "source_ref": f"brief:{brief_revision_id}#{claim}"}],
        "status": "ready_for_production",
        "lesson_note": "FIXTURE: no script lesson.",
    })
