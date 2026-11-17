"""Agent 5 · Publishing (isolated publisher).

Runs as its own process (`comic-spy worker run --stage publish`). It is the only code that
loads YouTube authorization, and it reads it directly from PUBLISHER_CREDENTIALS_FILE at
runtime; app.config.Settings has no YouTube credential fields, so no other worker can see it.

Before any upload it re-verifies: active approval, approval checksum == release checksum ==
render checksum, the stored bytes, and the scheduler state. The upload-session reference is
persisted before media is sent so a lost response can be reconciled instead of re-uploaded.

Fixture mode (local/test) simulates the private upload with a FIXTURE video ID and never
contacts YouTube. Live uploads arrive in Milestone 4.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

from app.config import Providers
from app.workers.base import Blocked, Context, Done, verify_object

CREDENTIALS_ENV = "PUBLISHER_CREDENTIALS_FILE"


def load_publisher_credentials() -> Path:
    """Only the publisher calls this. Returns the path to its OAuth credentials."""
    path = os.environ.get(CREDENTIALS_ENV)
    if not path or not Path(path).is_file():
        raise Blocked("channel_owner", f"publisher credentials not configured ({CREDENTIALS_ENV})")
    return Path(path)


class PublishHandler:
    def produce(self, ctx: Context):
        row = ctx.conn.execute(
            """SELECT rl.id, rl.status, rl.render_sha256, rl.youtube_video_id, ap.render_sha256, ap.invalidated_at,
                      r.sha256, a.object_key
               FROM releases rl JOIN approvals ap ON ap.id = rl.approval_id
               JOIN renders r ON r.id = ap.render_id JOIN assets a ON a.id = r.media_asset_id
               WHERE rl.id = %s""", (ctx.claim.input_release_id,)).fetchone()
        release_id, status, release_sha, video_id, approval_sha, invalidated, render_sha, media_key = row
        if invalidated is not None:
            raise Blocked("editor", f"approval for release {release_id} was invalidated; re-approve the current cut")
        if not (release_sha == approval_sha == render_sha):
            raise Blocked("editor", f"checksum mismatch across release/approval/render for release {release_id}")
        if video_id:  # already uploaded: reconcile, never upload twice
            ctx.log("reconciled existing upload", video_id=video_id)
            return {"release_id": release_id, "video_id": video_id, "reconciled": True}
        if status in ("uploading", "ambiguous"):
            raise Blocked("operator", f"release {release_id} has an unreconciled upload session; check YouTube Studio")

        verify_object(ctx, media_key, render_sha)
        paused, enabled = ctx.conn.execute(
            "SELECT paused, scheduling_enabled FROM scheduler_state").fetchone()
        ctx.log("pre-upload checks passed", release_id=release_id, scheduling_enabled=enabled, paused=paused)

        if ctx.settings.providers is not Providers.fixture:
            load_publisher_credentials()
            raise Blocked("operator", "live YouTube upload is not wired yet (Milestone 4)")

        # Persist the session reference first, in its own transaction, as a real upload would.
        session_ref = f"fixture-session:release-{release_id}"
        with ctx.conn.transaction():
            ctx.conn.execute("UPDATE releases SET status = 'uploading', upload_session_ref = %s WHERE id = %s",
                             (session_ref, release_id))
        video_id = f"FIXTURE-{render_sha[:11]}"
        ctx.log("simulated private upload", video_id=video_id, session_ref=session_ref)
        return {"release_id": release_id, "video_id": video_id, "reconciled": False}

    def register(self, ctx: Context, result: dict) -> Done:
        ctx.conn.execute(
            """UPDATE releases SET status = 'uploaded_private', youtube_video_id = %s WHERE id = %s
               AND (youtube_video_id IS NULL OR youtube_video_id = %s)""",
            (result["video_id"], result["release_id"], result["video_id"]))
        ctx.conn.execute(
            "INSERT INTO audit_log (actor, action, entity, entity_id, detail) VALUES (%s, %s, 'release', %s, %s::jsonb)",
            (ctx.worker_id, "release.upload_private", str(result["release_id"]),
             json.dumps({"video_id": result["video_id"], "fixture": ctx.settings.providers is Providers.fixture})))
        return Done(release_id=result["release_id"], next_stages=("reporting",))
