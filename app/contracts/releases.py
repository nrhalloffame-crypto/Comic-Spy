"""Release records and seven-day reporting rows (Playbook §5)."""
from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field, model_validator

from .common import Contract, EpisodeCode, FormatId, Sha256

Unavailable = Literal["unavailable"]


class ReleaseMetadata(Contract):
    title: str = Field(max_length=100)
    description: str = ""
    playlist: str
    tags: list[str] = Field(default_factory=list)
    affiliate_destination: str | None = None
    disclosure: str | None = None


class ReleaseRequest(Contract):
    """Everything the isolated publisher needs; it re-verifies each item before uploading."""

    schema_version: Literal["release_request/1"] = "release_request/1"
    episode_code: EpisodeCode
    slate_number: int
    channel_id: str
    approval_id: int
    render_id: int
    render_sha256: Sha256
    format_id: FormatId | None = None
    metadata: ReleaseMetadata
    slot_at: datetime | None = None
    slot_timezone: str | None = None
    tested_change: str = "none"

    @model_validator(mode="after")
    def _slot(self) -> "ReleaseRequest":
        if (self.slot_at is None) != (self.slot_timezone is None):
            raise ValueError("a scheduled slot needs both time and time zone")
        if self.slot_at is not None and self.slot_at.tzinfo is None:
            raise ValueError("slot_at must be timezone-aware")
        return self


class SevenDayRow(Contract):
    episode_code: EpisodeCode
    approved_revision: int
    youtube_video_id: str
    format_id: FormatId | None
    tested_change: str
    public_release_at: datetime
    window_start: datetime
    window_end: datetime
    convention: str
    views: int | Unavailable
    engaged_views: int | Unavailable
    stayed_to_watch_pct: float | Unavailable
    avg_view_duration_s: float | Unavailable
    avg_pct_viewed: float | Unavailable
    subscribers_gained: int | Unavailable

    @model_validator(mode="after")
    def _window(self) -> "SevenDayRow":
        if self.window_start < self.public_release_at:
            raise ValueError("reporting window starts at or after public release")
        if self.window_end <= self.window_start:
            raise ValueError("window end must be after start")
        return self
