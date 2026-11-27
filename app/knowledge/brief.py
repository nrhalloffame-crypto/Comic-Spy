"""The briefing an agent gets at the start of a job, and the records that tie it to the job.

build_briefing() searches the knowledge store for the job's stage and episode, using the stored search vector
made during sync (no Vertex key needed here) plus keywords. It records which passages were briefed
(knowledge_uses) and adds what earlier agents on the same Short wrote in their work summaries. If the
search fails, the briefing is empty and says so: the agent works from the playbook it already gets, as the
plan requires.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field

from app.knowledge.report import INSTRUCTIONS
from app.knowledge.store import Hit, query_text, search

log = logging.getLogger("comic_spy.knowledge")

PRECEDENCE = ("Order of authority when rules conflict: the editor's notes on this Short first, then the hard "
              "rules in your instructions, then the playbook and plan rules below, then approved lessons.")


@dataclass
class Briefing:
    stage: str
    rules: list[Hit] = field(default_factory=list)
    context: list[Hit] = field(default_factory=list)
    handoffs: list[dict] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)   # the editor's station notes for this agent and Short
    mode: str = "none"
    error: str | None = None

    @property
    def rule_ids(self) -> list[str]:
        return [h.ref for h in self.rules]

    def text(self, max_body: int = 900) -> str:
        parts = ["COMIC SPY RULES FOR THIS JOB — you must follow these.", PRECEDENCE]
        if self.notes:
            parts.append("THE EDITOR'S NOTES FOR YOU ON THIS SHORT (highest authority; follow every one, and say in "
                         "your summary how you applied each):\n" + "\n".join(f"- {n}" for n in self.notes))
        if self.rules:
            for h in self.rules:
                label = "approved lesson" if h.kind == "lesson" else "house rule"
                parts.append(f"[{h.ref}] ({label}) {h.heading}\n{h.body[:max_body]}")
        else:
            parts.append("(No briefing rules were found for this job; follow the playbook and report rules as [].)")
        if self.context:
            parts.append("PAST WORK FOR REFERENCE (no report needed; learn from it):")
            parts += [f"[{h.ref}] {h.heading}\n{h.body[:max_body // 2]}" for h in self.context]
        if self.handoffs:
            parts.append("HANDOFF FROM EARLIER AGENTS ON THIS SHORT (read before you start):")
            for s in self.handoffs:
                line = f"- {s['stage']} ({s['outcome']}): {s['what_i_did']}"
                if s.get("open_issues"):
                    line += " Open issues: " + "; ".join(s["open_issues"])
                parts.append(line)
        parts.append(INSTRUCTIONS)
        return "\n\n".join(parts)


def _episode(conn, episode_id: int) -> dict:
    row = conn.execute("""SELECT e.episode_code, e.publisher, e.character, e.topic, c.film
                          FROM episodes e LEFT JOIN source_clips c ON c.id = e.source_clip_id
                          WHERE e.id = %s""", (episode_id,)).fetchone()
    return dict(zip(("code", "publisher", "character", "topic", "film"), row))


def handoffs(conn, episode_id: int, limit: int = 8) -> list[dict]:
    rows = conn.execute("""SELECT stage, outcome, what_i_did, open_issues FROM job_summaries
                           WHERE episode_id = %s ORDER BY id DESC LIMIT %s""", (episode_id, limit)).fetchall()
    return [{"stage": s, "outcome": o, "what_i_did": w, "open_issues": i or []} for s, o, w, i in reversed(rows)]


def build_briefing(conn, settings, stage: str, episode_id: int, *, attempt_id=None, extra: str = "") -> Briefing:
    """attempt_id may be a callable (looked up inside the guarded block)."""
    b = Briefing(stage)
    try:
        with conn.transaction():
            ep = _episode(conn, episode_id)
            q = conn.execute("SELECT embedding::text, embed_model FROM knowledge_queries "
                             "WHERE episode_id = %s AND stage = %s", (episode_id, stage)).fetchone()
            hits, b.mode = search(conn, stage, f"{query_text(stage, ep)} {extra}",
                                  query_vec=q[0] if q else None, embed_model=q[1] if q else None,
                                  rules=settings.briefing_rules, context=settings.briefing_context,
                                  exclude_episode=episode_id)
            b.rules = [h for h in hits if h.is_rule]
            b.context = [h for h in hits if not h.is_rule]
            b.handoffs = handoffs(conn, episode_id)
            if callable(attempt_id):
                attempt_id = attempt_id()
            if attempt_id is not None:
                for rank, h in enumerate(hits, 1):
                    conn.execute("""INSERT INTO knowledge_uses (job_attempt_id, ref, is_rule, rank, search)
                                    VALUES (%s, %s, %s, %s, %s) ON CONFLICT DO NOTHING""",
                                 (attempt_id, h.ref, h.is_rule, rank, b.mode))
    except Exception as exc:   # retrieval must never stop production: fall back to the playbook
        log.warning("briefing for %s failed: %r", stage, exc)
        b = Briefing(stage, error=repr(exc)[:300])
    b.notes = editor_notes(conn, stage, episode_id, attempt_id)
    return b


def editor_notes(conn, stage: str, episode_id: int, attempt_id=None) -> list[str]:
    """The editor's station notes (migration 0024) for this stage's agent on this Short, oldest first: the unused
    ones, plus those an earlier attempt of the same job used (a retry keeps the notes it was given). With an
    attempt, unused notes are marked used by it."""
    from app.station.catalog import AGENT_OF_STAGE

    agent = AGENT_OF_STAGE.get(stage)
    if agent is None:
        return []
    try:
        with conn.transaction():
            if callable(attempt_id):
                attempt_id = attempt_id()
            rows = conn.execute(
                """SELECT n.id, n.note, n.used_at IS NULL FROM station_notes n
                   WHERE n.episode_id = %s AND n.agent = %s
                     AND (n.used_at IS NULL OR n.used_by IN (
                          SELECT 'job attempt ' || a.id FROM job_attempts a
                          WHERE a.job_id = (SELECT job_id FROM job_attempts WHERE id = %s)))
                   ORDER BY n.id""", (episode_id, agent, attempt_id)).fetchall()
            fresh = [r[0] for r in rows if r[2]]
            if fresh and attempt_id is not None:
                conn.execute("UPDATE station_notes SET used_by = %s, used_at = now() WHERE id = ANY(%s)",
                             (f"job attempt {attempt_id}", fresh))
    except Exception as exc:   # a missing table (older database) must not stop production
        log.warning("station notes for %s failed: %r", stage, exc)
        return []
    return [r[1] for r in rows]
