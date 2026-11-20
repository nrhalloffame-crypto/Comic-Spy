"""Python access to the PostgreSQL job queue (db/migrations/0003_queue.sql).

Every state change goes through a database function that checks the claim token, so a
worker whose lease was recovered by another worker cannot commit output.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID


class StaleClaim(RuntimeError):
    """The lease is no longer held by this attempt (SQLSTATE CS409)."""


def _is_stale(exc: Exception) -> bool:
    return getattr(exc, "sqlstate", None) == "CS409"


@dataclass(frozen=True)
class Claim:
    job_id: int
    stage: str
    episode_id: int
    episode_code: str
    input_revision_id: int | None
    input_render_id: int | None
    input_release_id: int | None
    attempt_no: int
    claim_token: UUID
    lease_expires_at: datetime


def enqueue(conn, stage: str, episode_id: int, *, revision_id: int | None = None,
            render_id: int | None = None, release_id: int | None = None) -> int:
    return conn.execute("SELECT enqueue_job(%s, %s, %s, %s, %s)",
                        (stage, episode_id, revision_id, render_id, release_id)).fetchone()[0]


def claim(conn, stages: list[str], worker_id: str, worker_version: str, lease_seconds: int) -> Claim | None:
    row = conn.execute("SELECT * FROM claim_job(%s::text[], %s, %s, %s::int)",
                       (stages, worker_id, worker_version, lease_seconds)).fetchone()
    return Claim(*row) if row else None


def heartbeat(conn, c: Claim, lease_seconds: int) -> bool:
    return conn.execute("SELECT heartbeat_job(%s, %s, %s::int)", (c.job_id, c.claim_token, lease_seconds)).fetchone()[0]


def complete(conn, c: Claim, *, revision_id: int | None = None, render_id: int | None = None,
             release_id: int | None = None, next_stages: list[str] = (), output_keys: list[str] = (),
             log: list[dict] = (), provider_calls: int = 0, cost: float = 0.0) -> list[int]:
    """Must run inside the same transaction that registered the outputs."""
    try:
        return conn.execute(
            "SELECT complete_job(%s, %s, %s, %s, %s, %s::text[], %s::jsonb, %s::jsonb, %s::int, %s::numeric)",
            (c.job_id, c.claim_token, revision_id, render_id, release_id, list(next_stages),
             json.dumps(list(output_keys)), json.dumps(list(log), default=str), provider_calls, cost),
        ).fetchone()[0]
    except Exception as exc:
        if _is_stale(exc):
            raise StaleClaim(str(exc)) from None
        raise


def fail(conn, c: Claim, error: str, transient: bool, log: list[dict] = ()) -> str:
    try:
        return conn.execute("SELECT fail_job(%s, %s, %s, %s::boolean, %s::jsonb)",
                            (c.job_id, c.claim_token, error, transient, json.dumps(list(log), default=str))).fetchone()[0]
    except Exception as exc:
        if _is_stale(exc):
            raise StaleClaim(str(exc)) from None
        raise


def block(conn, c: Claim, owner: str, detail: str, log: list[dict] = (), provider_calls: int = 0,
          cost: float = 0.0) -> None:
    try:
        conn.execute("SELECT block_job(%s, %s, %s, %s, %s::jsonb, %s::int, %s::numeric)",
                     (c.job_id, c.claim_token, owner, detail, json.dumps(list(log), default=str),
                      provider_calls, cost))
    except Exception as exc:
        if _is_stale(exc):
            raise StaleClaim(str(exc)) from None
        raise


def retry(conn, job_id: int, actor: str, extra_attempts: int = 1) -> None:
    conn.execute("SELECT retry_job(%s, %s, %s::int)", (job_id, actor, extra_attempts))


def status(conn, episode_code: str | None = None, limit: int = 50) -> list[tuple]:
    sql = """SELECT job_id, episode_code, stage, status, input_key, attempt_count, max_attempts,
                    blocked_owner, coalesce(blocked_detail, failure_reason)
             FROM job_status {where} ORDER BY created_at DESC LIMIT %s"""
    if episode_code:
        return conn.execute(sql.format(where="WHERE episode_code = %s"), (episode_code, limit)).fetchall()
    return conn.execute(sql.format(where=""), (limit,)).fetchall()
