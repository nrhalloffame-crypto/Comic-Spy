"""Agent 5 · Seven-day reporting.

Input: a release. Output: a metric window stored with the video ID, window, source and
metrics; unavailable values are marked, never guessed. Live YouTube Analytics reporting is
scheduled from actual publication in Milestone 4. In fixture mode the window is stored with
source 'fixture' and every metric marked unavailable.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from app.config import Providers
from app.workers.base import Blocked, Context, Done

METRICS = ("views", "engaged_views", "stayed_to_watch_pct", "avg_view_duration_s", "avg_pct_viewed",
           "subscribers_gained")


class ReportingHandler:
    def produce(self, ctx: Context):
        video_id, uploaded = ctx.conn.execute(
            "SELECT youtube_video_id, updated_at FROM releases WHERE id = %s",
            (ctx.claim.input_release_id,)).fetchone()
        if not video_id:
            raise Blocked("publishing", f"release {ctx.claim.input_release_id} has no video ID yet")
        if ctx.settings.providers is not Providers.fixture:
            raise Blocked("operator", "live YouTube Analytics reporting is not wired yet (Milestone 4)")
        start = uploaded.astimezone(timezone.utc) if uploaded else datetime.now(timezone.utc)
        ctx.log("fixture report window", video_id=video_id)
        return {"start": start, "end": start + timedelta(days=7)}

    def register(self, ctx: Context, w: dict) -> Done:
        ctx.conn.execute(
            """INSERT INTO metric_windows (release_id, window_start, window_end, convention, source, metrics, unavailable)
               VALUES (%s, %s, %s, %s, 'fixture', %s::jsonb, %s)
               ON CONFLICT (release_id, window_start, window_end, source) DO NOTHING""",
            (ctx.claim.input_release_id, w["start"], w["end"],
             "FIXTURE: first 7 days after simulated private upload, UTC", json.dumps({}), list(METRICS)))
        return Done(release_id=ctx.claim.input_release_id, next_stages=("memory",))
