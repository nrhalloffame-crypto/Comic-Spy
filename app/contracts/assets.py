"""Asset records, manifests and render checks."""
from __future__ import annotations

from typing import Literal

from pydantic import Field, model_validator

from .common import Contract, EpisodeCode, Sha256

AssetKind = Literal[
    "kristen_reference", "illustration", "thumbnail_art", "narration", "temp_narration",
    "music", "captions", "preview", "render", "evidence_frame", "graphic", "other",
]

ALLOWED_CONTENT_TYPES: dict[str, set[str]] = {
    "image": {"image/png", "image/jpeg", "image/webp"},
    "audio": {"audio/wav", "audio/x-wav", "audio/mpeg", "audio/flac"},
    "video": {"video/mp4"},
    "text": {"text/vtt", "application/x-subrip", "text/markdown", "application/json"},
}


class Provenance(Contract):
    origin: Literal["original_illustration", "kristen_reference", "tts", "recorded_voice",
                    "licensed_music", "generated_graphic", "render", "research_capture", "fixture"]
    created_by: str
    tool: str | None = None
    prompt_or_brief_ref: str | None = None
    license_ref: str | None = None
    source_refs: list[str] = Field(default_factory=list)


class AssetRecord(Contract):
    asset_key: str
    episode_code: EpisodeCode | None = None
    kind: AssetKind
    object_key: str
    sha256: Sha256
    content_type: str
    byte_size: int = Field(ge=0)
    provenance: Provenance

    @model_validator(mode="after")
    def _type_allowed(self) -> "AssetRecord":
        if not any(self.content_type in group for group in ALLOWED_CONTENT_TYPES.values()):
            raise ValueError(f"content type {self.content_type} is not accepted")
        return self


class ManifestEntry(Contract):
    asset_key: str
    sha256: Sha256
    kind: AssetKind
    clearance_ref: str | None
    beats: list[str] = Field(default_factory=list)


class AssetManifest(Contract):
    schema_version: Literal["asset_manifest/1"] = "asset_manifest/1"
    episode_code: EpisodeCode
    storyboard_revision_id: int
    entries: list[ManifestEntry] = Field(min_length=1)

    def uncleared(self) -> list[str]:
        return [e.asset_key for e in self.entries if not e.clearance_ref]


class RenderChecks(Contract):
    """ffprobe and decode results attached to every render record."""

    width: int
    height: int
    duration_seconds: float
    video_codec: str | None
    audio_codec: str | None
    has_video: bool
    has_audio: bool
    decode_ok: bool
    captions_within_timeline: bool | None = None
    errors: list[str] = Field(default_factory=list)

    @property
    def passed(self) -> bool:
        return not self.errors
