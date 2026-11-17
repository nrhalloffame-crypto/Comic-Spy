"""Scheduler: readiness, heartbeat and next-topic selection.

Milestone 1 implements the read side the operator needs now. Job dispatch, lease renewal
and retries are built on these in Milestone 2 (Implementation Guide §3.2-3.4).
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class EligibleTopic:
    queue_position: int
    episode_code: str
    slate_number: int
    publisher: str
    character: str
    topic: str


def next_topics(conn, limit: int = 5) -> list[EligibleTopic]:
    """Next topics in playlist order. Held topics are skipped so slots fill from the backlog."""
    rows = conn.execute(
        """SELECT queue_position, episode_code, slate_number, publisher, character, topic
           FROM eligible_episodes ORDER BY queue_position LIMIT %s""",
        (limit,),
    ).fetchall()
    return [EligibleTopic(*row) for row in rows]


def heartbeat(conn) -> None:
    conn.execute("UPDATE scheduler_state SET heartbeat_at = now() WHERE id = 1")


def set_paused(conn, paused: bool, actor: str) -> None:
    with conn.transaction():
        conn.execute("UPDATE scheduler_state SET paused = %s, changed_by = %s, changed_at = now() WHERE id = 1",
                     (paused, actor))
        conn.execute("INSERT INTO audit_log (actor, action, entity, detail) VALUES (%s, %s, 'scheduler', '{}')",
                     (actor, "scheduler.pause" if paused else "scheduler.resume"))


def readiness(conn) -> dict:
    """Database connectivity, schema version and queue health for `comic-spy health`."""
    version = conn.execute("SELECT max(version) FROM schema_migrations").fetchone()[0]
    state = conn.execute(
        "SELECT scheduling_enabled, automatic_publish_enabled, paused, heartbeat_at FROM scheduler_state"
    ).fetchone()
    counts = dict(conn.execute("SELECT status, count(*) FROM jobs GROUP BY status").fetchall())
    episodes, held = conn.execute(
        """SELECT count(*), count(*) FILTER (WHERE EXISTS (
               SELECT 1 FROM source_holds h WHERE h.episode_id = e.id AND h.resolved_at IS NULL))
           FROM episodes e"""
    ).fetchone()
    return {
        "schema_version": version,
        "scheduling_enabled": state[0],
        "automatic_publish_enabled": state[1],
        "paused": state[2],
        "scheduler_heartbeat": state[3].isoformat() if state[3] else None,
        "episodes": episodes,
        "held_episodes": held,
        "jobs_by_status": counts,
    }
