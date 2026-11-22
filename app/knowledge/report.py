"""Work summaries and rule reports: every job ends with one (owner's rule, 2026-11-22).

AI agents (research, script, editorial review) write their own `work_summary` as part of their structured
answer. check_summary() rejects a summary with an empty section or a rule report that leaves out a briefed
rule, uses an unknown ID, or gives no reason; the agent gets the problems back and must fix them, and the
job fails if it can't. Stages that are plain code (render, publish, reporting, memory) get a summary
written by code from the job's log, marked author=code.
"""
from __future__ import annotations

from typing import Any

RULE_STATUSES = ("applied", "not_relevant")

SUMMARY_SCHEMA: dict[str, Any] = {
    "type": "object",
    "description": "Your work summary for this job. Every section is required.",
    "properties": {
        "what_i_did": {"type": "string", "description": "Two or three sentences: what you produced."},
        "key_decisions": {"type": "array", "items": {"type": "string"}, "minItems": 1,
                          "description": "Each important choice and why you made it."},
        "problems_and_fixes": {"type": "array", "items": {"type": "string"},
                               "description": "Problems you hit and how you fixed them; [] if none."},
        "rules": {"type": "array", "description": "One entry for EVERY rule ID in your briefing.",
                  "items": {"type": "object", "properties": {
                      "id": {"type": "string"},
                      "status": {"type": "string", "enum": list(RULE_STATUSES)},
                      "note": {"type": "string", "description": "How you applied it, or why it doesn't apply."}},
                      "required": ["id", "status", "note"]}},
        "lesson_proposed": {"type": ["string", "null"],
                            "description": "One reusable lesson a future Short can learn from, or null."},
        "open_issues": {"type": "array", "items": {"type": "string"},
                        "description": "What the next agent or the editor must know or fix; [] if none."},
    },
    "required": ["what_i_did", "key_decisions", "problems_and_fixes", "rules", "lesson_proposed", "open_issues"],
}

INSTRUCTIONS = """WORK SUMMARY (required): when you finish, fill `work_summary`:
- what_i_did, key_decisions (with reasons), problems_and_fixes, open_issues for the next agent or the editor.
- rules: one entry for EVERY rule ID in the briefing, with status "applied" (say how) or "not_relevant" \
(say why). Don't skip a rule and don't invent IDs.
- lesson_proposed: one reusable lesson if this job taught something a future Short should do differently \
(the editor approves it before anyone uses it), else null.
A summary with a missing section or a missing rule is rejected."""


def with_summary(schema: dict[str, Any]) -> dict[str, Any]:
    """The agent's answer schema plus a required work_summary."""
    out = {**schema, "properties": {**schema["properties"], "work_summary": SUMMARY_SCHEMA}}
    out["required"] = [*schema.get("required", []), "work_summary"]
    return out


def _texts(value) -> list[str]:
    return [str(v).strip() for v in value or [] if str(v).strip()] if isinstance(value, list) else []


def check_summary(summary: Any, rule_ids: list[str]) -> list[str]:
    """Problems with an agent's work summary (empty list = acceptable)."""
    if not isinstance(summary, dict):
        return ["work_summary is missing"]
    problems = []
    if not str(summary.get("what_i_did") or "").strip():
        problems.append("work_summary.what_i_did is empty")
    if not _texts(summary.get("key_decisions")):
        problems.append("work_summary.key_decisions is empty: list each important choice and why")
    for key in ("problems_and_fixes", "open_issues"):
        if not isinstance(summary.get(key), list):
            problems.append(f"work_summary.{key} must be a list ([] if none)")
    reported: dict[str, dict] = {}
    for r in summary.get("rules") or []:
        if not isinstance(r, dict):
            continue
        rid = str(r.get("id") or "").strip()
        if rid not in rule_ids:
            problems.append(f"work_summary.rules has {rid or 'an entry with no ID'}, which isn't in your briefing")
            continue
        if r.get("status") not in RULE_STATUSES:
            problems.append(f"rule {rid}: status must be applied or not_relevant")
        if len(str(r.get("note") or "").strip()) < 5:
            problems.append(f"rule {rid}: say how you applied it or why it doesn't apply")
        reported[rid] = r
    missing = [rid for rid in rule_ids if rid not in reported]
    if missing:
        problems.append("work_summary.rules leaves out briefed rules: " + ", ".join(missing))
    lesson = summary.get("lesson_proposed")
    if lesson is not None and not isinstance(lesson, str):
        problems.append("work_summary.lesson_proposed must be text or null")
    return problems


def normalize(summary: dict, rule_ids: list[str]) -> dict:
    """The stored form: lists of strings, rules in briefing order, blank lesson -> None."""
    by_id = {str(r.get("id")).strip(): r for r in summary.get("rules") or [] if isinstance(r, dict)}
    lesson = (summary.get("lesson_proposed") or "").strip() or None
    return {
        "what_i_did": str(summary.get("what_i_did") or "").strip(),
        "key_decisions": _texts(summary.get("key_decisions")),
        "problems_fixes": _texts(summary.get("problems_and_fixes")),
        "rules": [{"id": rid, "status": by_id[rid]["status"], "note": str(by_id[rid]["note"]).strip()}
                  for rid in rule_ids if rid in by_id],
        "lesson_proposed": lesson,
        "open_issues": _texts(summary.get("open_issues")),
    }


def code_summary(stage: str, entries: list[dict], *, outcome: str, detail: str | None = None) -> dict:
    """A factual summary for a code-only stage, built from what the job logged."""
    skip = {"claimed", "completed", "blocked", "transient failure", "failed"}
    steps = [e for e in entries if e.get("msg") not in skip]
    did = "; ".join(_describe(e) for e in steps[:8]) or "ran with nothing to log"
    problems = [f"{e['msg']}: {e.get('error') or e.get('detail') or ''}".strip(": ")
                for e in entries if e.get("msg") in ("transient failure", "draft failed checks")]
    issues = [detail] if detail else []
    return {"what_i_did": f"{stage}: {did}"[:1500],
            "key_decisions": [f"Followed the coded {stage} procedure; no AI judgment involved"],
            "problems_fixes": problems[:10], "rules": [], "lesson_proposed": None, "open_issues": issues,
            "outcome": outcome}


def _describe(e: dict) -> str:
    extras = [f"{k}={v}" for k, v in e.items() if k not in ("at", "msg", "trace") and v not in (None, "", [], {})]
    return e["msg"] + (f" ({', '.join(extras[:4])})" if extras else "")
