"""Store a finished job's work summary, and its proposed lesson as a draft for the editor."""
from __future__ import annotations

import json

from app.knowledge.chunking import STAGE_GROUPS, STAGE_TO_GROUP


def lesson_stages(stage: str) -> list[str]:
    """A lesson learned in one stage applies to that agent's whole group (e.g. both editorial reviews)."""
    return list(STAGE_GROUPS.get(STAGE_TO_GROUP.get(stage, ""), (stage,)))


def record_summary(conn, *, attempt_id: int, episode_id: int, stage: str, outcome: str, author: str,
                   summary: dict) -> int:
    """Insert the summary (one per attempt) and, if it proposes a lesson, a draft lesson. Returns the id."""
    sid = conn.execute(
        """INSERT INTO job_summaries (job_attempt_id, episode_id, stage, outcome, author, what_i_did, key_decisions,
                                      problems_fixes, rules, lesson_proposed, open_issues)
           VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb, %s::jsonb, %s::jsonb, %s, %s::jsonb)
           ON CONFLICT (job_attempt_id) DO NOTHING RETURNING id""",
        (attempt_id, episode_id, stage, outcome, author, summary["what_i_did"] or f"{stage} finished",
         json.dumps(summary.get("key_decisions") or []), json.dumps(summary.get("problems_fixes") or []),
         json.dumps(summary.get("rules") or []), summary.get("lesson_proposed"),
         json.dumps(summary.get("open_issues") or []))).fetchone()
    lesson = summary.get("lesson_proposed")
    if lesson and len(lesson.strip()) >= 10:
        evidence = "; ".join((summary.get("problems_fixes") or [])[:3]) or summary["what_i_did"][:300]
        conn.execute("""INSERT INTO lessons (text, stages, evidence, episode_id, job_attempt_id)
                        VALUES (%s, %s, %s, %s, %s) ON CONFLICT DO NOTHING""",
                     (lesson.strip()[:1000], lesson_stages(stage), evidence[:1000], episode_id, attempt_id))
    return sid[0] if sid else 0
