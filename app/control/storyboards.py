"""Editor commands for storyboards: request a revision with notes.

revise   editor: record notes on the current storyboard revision, cancel unfinished jobs built on it
         (an animatic of the old version is never needed), and queue Agent 2 with that revision as
         input so it rewrites the Short against the notes. The old revision stays in history.
"""
from __future__ import annotations


class StoryboardError(RuntimeError):
    pass


def request_revision(conn, episode_code: str, note: str, actor: str) -> tuple[int, int, list[int]]:
    """Returns (storyboard revision number, script job id, cancelled job ids)."""
    row = conn.execute(
        """SELECT e.id, e.live, r.id, r.revision FROM episodes e
           JOIN document_revisions r ON r.id = e.current_storyboard_revision_id
           WHERE e.episode_code = %s""", (episode_code,)).fetchone()
    if row is None:
        raise StoryboardError(f"{episode_code} has no storyboard to revise")
    episode_id, live, rev_id, revision = row
    if not live:
        raise StoryboardError(f"{episode_code} is a fixture episode")
    busy = conn.execute("SELECT id FROM jobs WHERE episode_id = %s AND stage = 'script' AND status = 'claimed'",
                        (episode_id,)).fetchone()
    if busy:
        raise StoryboardError(f"Agent 2 is writing right now (job {busy[0]}); wait for it to finish")
    conn.execute("INSERT INTO storyboard_notes (episode_id, storyboard_revision_id, note) VALUES (%s, %s, %s)",
                 (episode_id, rev_id, note.strip()))
    cancelled = [r[0] for r in conn.execute(
        """UPDATE jobs SET status = 'cancelled', finished_at = now(), lease_token = NULL, lease_owner = NULL,
                          lease_expires_at = NULL
           WHERE episode_id = %s AND input_revision_id = %s AND stage <> 'script'
             AND status IN ('queued', 'retry_wait', 'blocked', 'exhausted') RETURNING id""",
        (episode_id, rev_id)).fetchall()]
    job = conn.execute("SELECT enqueue_job('script', %s, %s)", (episode_id, rev_id)).fetchone()[0]
    status = conn.execute("SELECT status FROM jobs WHERE id = %s", (job,)).fetchone()[0]
    if status in ("blocked", "exhausted", "cancelled"):   # an earlier revise attempt on this revision
        conn.execute("SELECT retry_job(%s, %s, 1)", (job, actor))
    elif status == "succeeded":
        raise StoryboardError(f"revision {revision} was already revised (job {job}); revise the current one")
    conn.execute("INSERT INTO audit_log (actor, action, entity, entity_id, detail) VALUES "
                 "(session_user, 'storyboard.revise', 'episode', %s, jsonb_build_object('revision', %s::int, "
                 "'job', %s::bigint, 'cancelled', %s::bigint[]))", (episode_code, revision, job, cancelled))
    return revision, job, cancelled
