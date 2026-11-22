"""Editor's side of the learning loop: review proposed lessons, read work summaries.

Lessons come from agents' work summaries (one per job at most) or are typed in by an editor. Nothing an
agent proposes reaches another agent until an editor approves it, optionally rewording it or changing which
stages it applies to. Decisions are append-only (lesson_decisions); retiring an approved lesson takes it out
of future briefings. Every lesson is also written to the vault as vault/lessons/L-0007.md for Obsidian.
"""
from __future__ import annotations

import re
from pathlib import Path

from app.knowledge.chunking import STAGE_TO_GROUP

KNOWN_STAGES = sorted(set(STAGE_TO_GROUP) - {"memory"})


class LessonError(RuntimeError):
    pass


def _lesson_id(ref: str) -> int:
    m = re.fullmatch(r"L-?0*(\d+)", ref.strip(), re.IGNORECASE)
    if not m:
        raise LessonError(f"{ref!r} isn't a lesson ID (they look like L-0007)")
    return int(m.group(1))


def _stages(stages) -> list[str] | None:
    if not stages:
        return None
    bad = [s for s in stages if s not in KNOWN_STAGES]
    if bad:
        raise LessonError(f"unknown stage(s) {bad}; use: {', '.join(KNOWN_STAGES)}")
    return list(stages)


COLUMNS = ("id", "ref", "status", "text", "stages", "proposed_text", "evidence", "episode_code", "proposed_by",
           "created_at", "decided_by", "decided_at", "note", "from_stage")


def list_lessons(conn, status: str | None = None) -> list[dict]:
    rows = conn.execute(
        """SELECT l.id, l.ref, l.status, l.text, l.stages, l.proposed_text, l.evidence, e.episode_code,
                  l.proposed_by, l.created_at, l.decided_by, l.decided_at, l.note, j.stage
           FROM current_lessons l LEFT JOIN episodes e ON e.id = l.episode_id
           LEFT JOIN job_attempts a ON a.id = l.job_attempt_id LEFT JOIN jobs j ON j.id = a.job_id
           WHERE %s::text IS NULL OR l.status = %s ORDER BY l.id""", (status, status)).fetchall()
    return [dict(zip(COLUMNS, r)) for r in rows]


def get_lesson(conn, ref: str) -> dict:
    lid = _lesson_id(ref)
    for row in list_lessons(conn):
        if row["id"] == lid:
            return row
    raise LessonError(f"lesson {ref} not found")


def add(conn, text: str, stages, evidence: str | None = None, episode: str | None = None) -> str:
    ep_id = None
    if episode:
        row = conn.execute("SELECT id FROM episodes WHERE episode_code = %s", (episode,)).fetchone()
        if not row:
            raise LessonError(f"episode {episode} not found")
        ep_id = row[0]
    if len(text.strip()) < 10:
        raise LessonError("a lesson needs at least a short sentence")
    lid = conn.execute("INSERT INTO lessons (text, stages, evidence, episode_id) VALUES (%s, %s, %s, %s) RETURNING id",
                       (text.strip(), _stages(stages) or [], evidence, ep_id)).fetchone()[0]
    return f"L-{lid:04d}"


def decide(conn, ref: str, decision: str, *, text: str | None = None, stages=None, note: str | None = None) -> dict:
    """approved (optionally reworded / re-staged), rejected or retired (both need a note)."""
    lesson = get_lesson(conn, ref)
    if decision == "approved":
        final = (text or lesson["proposed_text"] if lesson["status"] != "approved" else text or lesson["text"]).strip()
        conn.execute("""INSERT INTO lesson_decisions (lesson_id, decision, final_text, stages, note)
                        VALUES (%s, 'approved', %s, %s, %s)""",
                     (lesson["id"], final, _stages(stages) or lesson["stages"], note))
    elif decision in ("rejected", "retired"):
        if not note:
            raise LessonError(f"say why with --note when a lesson is {decision}")
        if decision == "retired" and lesson["status"] != "approved":
            raise LessonError(f"{lesson['ref']} is {lesson['status']}; only approved lessons can be retired")
        conn.execute("INSERT INTO lesson_decisions (lesson_id, decision, note) VALUES (%s, %s, %s)",
                     (lesson["id"], decision, note))
    else:
        raise LessonError(f"unknown decision {decision}")
    return get_lesson(conn, ref)


def write_vault(conn, vault: Path) -> int:
    """vault/lessons/L-0007.md for every lesson, with its current status (Obsidian view of the store)."""
    folder = vault / "lessons"
    folder.mkdir(parents=True, exist_ok=True)
    rows = list_lessons(conn)
    for r in rows:
        lines = ["---", f"lesson: {r['ref']}", f"status: {r['status']}",
                 f"stages: [{', '.join(r['stages'] or [])}]", f"episode: {r['episode_code'] or 'none'}",
                 f"proposed_by: {r['proposed_by']}"]
        if r["decided_by"]:
            lines += [f"decided_by: {r['decided_by']}", f"decided_at: {r['decided_at']:%Y-%m-%d}"]
        lines += ["---", f"# {r['ref']}", "", r["text"], ""]
        if r["evidence"]:
            lines += ["## Evidence", r["evidence"], ""]
        if r["proposed_text"] != r["text"]:
            lines += ["## As proposed", r["proposed_text"], ""]
        if r["note"]:
            lines += ["## Editor note", r["note"], ""]
        (folder / f"{r['ref']}.md").write_text("\n".join(lines), encoding="utf-8")
    return len(rows)


def summaries(conn, episode_code: str) -> list[dict]:
    rows = conn.execute(
        """SELECT s.id, s.stage, s.outcome, s.author, s.what_i_did, s.key_decisions, s.problems_fixes, s.rules,
                  s.lesson_proposed, s.open_issues, s.created_at, a.attempt_no
           FROM job_summaries s JOIN episodes e ON e.id = s.episode_id
           JOIN job_attempts a ON a.id = s.job_attempt_id
           WHERE e.episode_code = %s ORDER BY s.id""", (episode_code,)).fetchall()
    keys = ("id", "stage", "outcome", "author", "what_i_did", "key_decisions", "problems_fixes", "rules",
            "lesson_proposed", "open_issues", "created_at", "attempt")
    return [dict(zip(keys, r)) for r in rows]
