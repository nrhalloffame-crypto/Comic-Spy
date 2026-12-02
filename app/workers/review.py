"""Agent 4 · live review of the final cut: Gemini watches the exact rendered video.

The video bytes (the ones whose checksum the editor will approve) go to Gemini with the storyboard, the
verified claims and the review rubric. Gemini answers each rubric check and lists defects with the beat,
owner and change needed. Any failed check or defect means "revise"; the editor still makes the release
decision afterwards against the same checksum.
"""
from __future__ import annotations

import json

from app.contracts.handoffs import Storyboard

RUBRIC = {
    "narration_matches_script": "The spoken narration says the storyboard lines (small wording slips are fine; "
                                "a changed fact is not).",
    "facts_supported": "Every factual statement matches the verified claims; nothing is added or overstated.",
    "no_copied_material": "No film frames, comic pages, comic lettering, publisher/film logos or cover layouts "
                          "appear; the art is original illustration (a costume may carry its character's emblem).",
    "reconstruction_tag_visible": "The screen, comic and reveal panels show an 'Illustrated reconstruction' tag.",
    "cues_on_target": "Arrows and circles, where present, point at what the narration is talking about.",
    "captions_readable": "Captions are readable, match the narration and don't cover the key detail.",
    "pacing_ok": "Nothing is rushed or cut off; each panel holds long enough to read.",
}
# Added when the job has a briefing or the script agent reported on its rules.
RULES_CHECK = {"rules_followed": "Every rule the script agent marked 'applied' is really visible in the cut, and "
                                 "nothing in the cut breaks a rule in your briefing."}

PROMPT = """You are Agent 4, the editorial reviewer for Comic Spy, a channel of short vertical videos comparing a
superhero film moment with the comic it draws on. Watch the attached video (the exact final cut) and review it.

STORYBOARD (what the video is meant to be):
{storyboard}

VERIFIED CLAIMS (the only facts the video may state):
{claims}

{rules}
RUBRIC: answer each check true or false.
{rubric}

Return JSON only:
{{"checks": {{{check_keys}}},
  "defects": [{{"beat_id": "B01".."B05" or null, "start_seconds": number, "defect": "what is wrong",
               "owner": "script" | "production" | "research", "required_change": "what to change"}}],
  "work_summary": {{"what_i_did": "what you reviewed and decided", "key_decisions": ["each call and why"],
                   "problems_and_fixes": [], "rules": [{{"id": "a rule ID from your briefing",
                   "status": "applied" | "not_relevant", "note": "how you checked it, or why it doesn't apply"}}],
                   "lesson_proposed": "one reusable lesson, or null", "open_issues": []}}}}
List a defect for every failed check. Do not invent problems; if everything is right, return no defects.
Give work_summary.rules one entry for EVERY rule ID in your briefing."""


def storyboard_text(sb: Storyboard, timeline: dict | None = None) -> str:
    lines = [f"Format {sb.format_id.value if sb.format_id else '-'}; film: {sb.screen_release}; comic: {sb.comic_issue}",
             "Title options: " + " | ".join(sb.editorial.title_options)]
    for b in sb.beats:
        when = timeline.get(b.beat_id) if timeline else None
        t = f"{when[0]:.1f}-{when[1]:.1f}s" if when else f"{b.short.start:g}-{b.short.end:g}s (planned)"
        lines.append(f"{b.beat_id} {b.panel_id} {t}: \"{b.voiceover}\"  visual: {b.graphic_instructions or '-'}")
    return "\n".join(lines)


def claims_text(claims: list[dict]) -> str:
    return "\n".join(f"{c['claim_id']} ({c['kind']}): {c['statement']}" for c in claims) or "(none)"


def rubric_for(rules: str | None) -> dict[str, str]:
    from app.workers import packaging

    return {**RUBRIC, **(RULES_CHECK if rules else {}), **packaging.review_check()}


def build_prompt(sb: Storyboard, claims: list[dict], timeline: dict | None = None, rules: str | None = None) -> str:
    """``rules``: the briefing text plus the script agent's rule report, or None."""
    rubric = rubric_for(rules)
    return PROMPT.format(storyboard=storyboard_text(sb, timeline), claims=claims_text(claims),
                         rules=f"{rules}\n" if rules else "",
                         rubric="\n".join(f"- {k}: {v}" for k, v in rubric.items()),
                         check_keys=", ".join(f'"{k}": true|false' for k in rubric))


def rule_report_text(rules: list[dict]) -> str:
    if not rules:
        return "THE SCRIPT AGENT'S RULE REPORT: (none recorded)"
    return "THE SCRIPT AGENT'S RULE REPORT (check the cut against each 'applied' claim):\n" + "\n".join(
        f"- [{r['id']}] {r['status']}: {r['note']}" for r in rules)


def parse_review(data: dict, rubric: dict[str, str] | None = None) -> tuple[dict[str, bool], list[dict], str | None]:
    """(checks, defects, lesson). A check Gemini didn't answer counts as failed."""
    rubric = rubric or RUBRIC
    raw = data.get("checks") or {}
    checks = {k: raw.get(k) is True for k in rubric}
    defects = []
    for d in data.get("defects") or []:
        if not isinstance(d, dict) or not str(d.get("defect", "")).strip():
            continue
        owner = d.get("owner") if d.get("owner") in ("script", "production", "research") else "production"
        beat = d.get("beat_id") if isinstance(d.get("beat_id"), str) and d["beat_id"][:1] == "B" else None
        try:
            start = max(float(d.get("start_seconds") or 0), 0.0)
        except (TypeError, ValueError):
            start = 0.0
        defects.append({"beat_id": beat, "start": start, "defect": str(d["defect"])[:500], "owner": owner,
                        "required_change": str(d.get("required_change") or "fix the defect")[:500]})
    for k, ok in checks.items():
        if not ok and not any(k.replace("_", " ") in x["defect"].lower() for x in defects):
            defects.append({"beat_id": None, "start": 0.0, "defect": f"rubric check failed: {k} ({rubric[k]})",
                            "owner": "script" if k in ("rules_followed", "packaging_delivered") else "production",
                            "required_change": "review and fix before release"})
    summary = data.get("work_summary") if isinstance(data.get("work_summary"), dict) else {}
    lesson = (summary.get("lesson_proposed") or data.get("lesson_note") or "").strip() or None
    return checks, defects, lesson


def to_json(obj) -> str:
    return json.dumps(obj, default=str)
