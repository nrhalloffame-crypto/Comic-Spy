"""Agent 5 · Publishing (isolated publisher).

Runs as its own process (`comic-spy worker run --stage publish`). It is the only code that
loads YouTube authorization, and it reads it directly from PUBLISHER_CREDENTIALS_FILE at
runtime; app.config.Settings has no YouTube credential fields, so no other worker can see it.

Before any upload it re-verifies: active approval, approval checksum == release checksum ==
render checksum, the stored bytes, and the scheduler state. The upload-session reference is
persisted before media is sent so a lost response can be reconciled instead of re-uploaded.

Fixture mode (local/test) simulates the private upload with a FIXTURE video ID and never
contacts YouTube. Live episodes upload for real (Milestone 4): a resumable, always-private
videos.insert. The session URL is a credential, so it lives in the publisher's own state directory
(PUBLISHER_STATE_DIR); the database records only a reference to it. A retried job asks the session
how much YouTube received and finishes or resumes instead of uploading twice.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

from app.config import Providers
from app.workers.base import Blocked, Context, Done, verify_object

CREDENTIALS_ENV = "PUBLISHER_CREDENTIALS_FILE"
STATE_ENV = "PUBLISHER_STATE_DIR"


def load_publisher_credentials() -> Path:
    """Only the publisher calls this. Returns the path to its OAuth credentials."""
    path = os.environ.get(CREDENTIALS_ENV)
    if not path or not Path(path).is_file():
        raise Blocked("channel_owner", f"publisher credentials not configured ({CREDENTIALS_ENV})")
    return Path(path)


def _session_file(release_id: int) -> Path:
    return Path(os.environ.get(STATE_ENV, "/var/lib/comic-spy-publisher")) / f"release-{release_id}.json"


class PublishHandler:
    def __init__(self, youtube=None):
        self.youtube = youtube  # tests inject a fake; otherwise built from the publisher's credentials

    def produce(self, ctx: Context):
        row = ctx.conn.execute(
            """SELECT rl.id, rl.status, rl.render_sha256, rl.youtube_video_id, ap.render_sha256, ap.invalidated_at,
                      r.sha256, a.object_key, rl.channel_id, rl.metadata_snapshot
               FROM releases rl JOIN approvals ap ON ap.id = rl.approval_id
               JOIN renders r ON r.id = ap.render_id JOIN assets a ON a.id = r.media_asset_id
               WHERE rl.id = %s""", (ctx.claim.input_release_id,)).fetchone()
        (release_id, status, release_sha, video_id, approval_sha, invalidated, render_sha, media_key, channel_id,
         snapshot) = row
        if invalidated is not None:
            raise Blocked("editor", f"approval for release {release_id} was invalidated; re-approve the current cut")
        if not (release_sha == approval_sha == render_sha):
            raise Blocked("editor", f"checksum mismatch across release/approval/render for release {release_id}")
        if video_id:  # already uploaded: reconcile, never upload twice
            ctx.log("reconciled existing upload", video_id=video_id)
            return {"release_id": release_id, "video_id": video_id, "reconciled": True}
        session = _session_file(release_id)
        if status in ("uploading", "ambiguous") and not (ctx.live and session.is_file()):
            raise Blocked("operator", f"release {release_id} has an unreconciled upload session; check YouTube Studio")

        media = verify_object(ctx, media_key, render_sha)
        paused, enabled = ctx.conn.execute(
            "SELECT paused, scheduling_enabled FROM scheduler_state").fetchone()
        ctx.log("pre-upload checks passed", release_id=release_id, scheduling_enabled=enabled, paused=paused)

        if ctx.live:
            return self._upload_live(ctx, release_id, status, channel_id, snapshot, media, render_sha, session)

        # Persist the session reference first, in its own transaction, as a real upload would.
        session_ref = f"fixture-session:release-{release_id}"
        with ctx.conn.transaction():
            ctx.conn.execute("UPDATE releases SET status = 'uploading', upload_session_ref = %s WHERE id = %s",
                             (session_ref, release_id))
        video_id = f"FIXTURE-{render_sha[:11]}"
        ctx.log("simulated private upload", video_id=video_id, session_ref=session_ref)
        return {"release_id": release_id, "video_id": video_id, "reconciled": False}

    def _upload_live(self, ctx: Context, release_id: int, status: str, channel_id: str, snapshot, media: Path,
                     render_sha: str, session: Path) -> dict:
        from app.adapters.http import ProviderError
        from app.adapters.youtube import Credentials, YouTube, video_metadata
        from app.workers.base import TransientError

        yt = self.youtube
        if yt is None:
            try:
                creds = Credentials.load(load_publisher_credentials())
            except ValueError as exc:
                raise Blocked("channel_owner", str(exc)) from None
            if creds.channel_id and creds.channel_id != channel_id:
                raise Blocked("editor", f"release {release_id} is for channel {channel_id}, but the saved YouTube "
                                        f"access is for {creds.channel_id}")
            yt = YouTube(creds)
        size = media.stat().st_size

        def fail(exc: ProviderError, sent: bool):
            if sent:   # bytes may have arrived: the next attempt reconciles through the session
                ctx.conn.execute("UPDATE releases SET status = 'ambiguous' WHERE id = %s", (release_id,))
            if exc.kind == "transient":
                raise TransientError(str(exc)) from None
            owner = "channel_owner" if exc.kind == "auth" else "operator"
            raise Blocked(owner, f"YouTube upload: {exc}") from None

        opened = status in ("uploading", "ambiguous")
        try:
            if opened:   # reconcile: never upload twice
                saved = json.loads(session.read_text())
                if saved.get("sha256") != render_sha:
                    raise Blocked("operator", f"release {release_id}: the saved upload session is for other bytes")
                video_id, received = yt.upload_status(saved["session_url"], size)
                ctx.log("reconciled upload session", received=received, of=size, done=bool(video_id))
                if video_id is None:
                    video_id = yt.send_bytes(saved["session_url"], media, received)
            else:
                session_url = yt.start_upload(video_metadata(snapshot or {}), size)
                session.parent.mkdir(parents=True, exist_ok=True)
                session.write_text(json.dumps({"session_url": session_url, "sha256": render_sha, "size": size}))
                os.chmod(session, 0o600)
                with ctx.conn.transaction():   # recorded before any bytes are sent
                    ctx.conn.execute("UPDATE releases SET status = 'uploading', upload_session_ref = %s WHERE id = %s",
                                     (f"publisher-state:release-{release_id}", release_id))
                opened = True
                ctx.log("upload session opened", bytes=size)
                video_id = yt.send_bytes(session_url, media)
        except ProviderError as exc:
            fail(exc, sent=opened)
        if video_id is None:
            ctx.conn.execute("UPDATE releases SET status = 'ambiguous' WHERE id = %s", (release_id,))
            raise TransientError("YouTube hasn't finished receiving the video; the next attempt resumes it")
        session.unlink(missing_ok=True)
        ctx.log("uploaded private", video_id=video_id)
        return {"release_id": release_id, "video_id": video_id, "reconciled": status in ("uploading", "ambiguous")}

    def register(self, ctx: Context, result: dict) -> Done:
        ctx.conn.execute(
            """UPDATE releases SET status = 'uploaded_private', youtube_video_id = %s WHERE id = %s
               AND (youtube_video_id IS NULL OR youtube_video_id = %s)""",
            (result["video_id"], result["release_id"], result["video_id"]))
        ctx.conn.execute(
            "INSERT INTO audit_log (actor, action, entity, entity_id, detail) VALUES (%s, %s, 'release', %s, %s::jsonb)",
            (ctx.worker_id, "release.upload_private", str(result["release_id"]),
             json.dumps({"video_id": result["video_id"], "fixture": not ctx.live})))
        return Done(release_id=result["release_id"], next_stages=("reporting",))
