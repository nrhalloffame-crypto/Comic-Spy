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


def tick(conn, max_in_progress: int = 3) -> list[str]:
    """Queue research for the next eligible topics, keeping at most `max_in_progress` episodes active."""
    paused = conn.execute("SELECT paused FROM scheduler_state").fetchone()[0]
    heartbeat(conn)
    if paused:
        return []
    active = conn.execute(
        """SELECT count(DISTINCT episode_id) FROM jobs
           WHERE status IN ('queued', 'claimed', 'retry_wait')""").fetchone()[0]
    room = max(0, max_in_progress - active)
    queued = []
    for code, episode_id in conn.execute(
            """SELECT e.episode_code, e.id FROM eligible_episodes e
               WHERE NOT EXISTS (SELECT 1 FROM jobs j WHERE j.episode_id = e.id)
               ORDER BY e.queue_position LIMIT %s""", (room,)).fetchall():
        conn.execute("SELECT enqueue_job('research', %s)", (episode_id,))
        queued.append(code)
    return queued


def run_loop(connect, once: bool = False, sleep=None) -> None:
    """The scheduler process: heartbeat every interval; queue topics only when auto-assign is on."""
    import time

    sleep = sleep or time.sleep
    while True:
        with connect() as conn:
            auto, interval, max_in_progress = conn.execute(
                "SELECT auto_assign_enabled, heartbeat_interval_seconds, max_in_progress FROM scheduler_state"
            ).fetchone()
            if auto:
                queued = tick(conn, max_in_progress)
                if queued:
                    conn.execute("INSERT INTO audit_log (actor, action, entity, detail) VALUES "
                                 "('scheduler', 'schedule.assign', 'scheduler', jsonb_build_object('queued', %s::text[]))",
                                 (queued,))
            else:
                heartbeat(conn)
        if once:
            return
        sleep(interval)


def set_auto_assign(conn, enabled: bool, max_in_progress: int, actor: str) -> None:
    with conn.transaction():
        conn.execute("""UPDATE scheduler_state SET auto_assign_enabled = %s, max_in_progress = %s,
                        changed_by = %s, changed_at = now() WHERE id = 1""", (enabled, max_in_progress, actor))
        conn.execute("INSERT INTO audit_log (actor, action, entity, detail) VALUES (%s, %s, 'scheduler', "
                     "jsonb_build_object('max_in_progress', %s::int))",
                     (actor, "scheduler.auto_assign_on" if enabled else "scheduler.auto_assign_off", max_in_progress))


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
        """SELECT scheduling_enabled, automatic_publish_enabled, paused, heartbeat_at, auto_assign_enabled,
                  heartbeat_at IS NOT NULL AND now() - heartbeat_at < 3 * make_interval(secs => heartbeat_interval_seconds),
                  current_user
           FROM scheduler_state""").fetchone()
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
        "scheduler_alive": state[5],
        "auto_assign_enabled": state[4],
        "connected_as": state[6],
        "episodes": episodes,
        "held_episodes": held,
        "jobs_by_status": counts,
    }
